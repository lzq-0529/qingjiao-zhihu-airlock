from __future__ import annotations

import base64
import hashlib
import tempfile
from pathlib import Path
from typing import Any

from ..formats.docx.docx_export import export_text_to_docx
from ..formats.docx.docx_io import (
    detect_docx_empty_field_hints,
    extract_docx_redaction_text,
    extract_docx_text,
    export_redacted_docx,
    highlight_docx,
    redact_docx,
    restore_docx,
)
from ..domain.highlight_palette import HIGHLIGHT_VERSION
from ..domain.lexicon import get_lexicon
from ..domain.models import RedactionMap
from ..domain.redaction_mode import FILENAME_SUFFIX, normalize_mode, render_text, rendered_items
from ..domain.strategies import configure_output_policy, normalize_output_policy, safe_output_name
from ..formats.office.office_scrub import audit_office_package
from ..core.job_progress import report_progress
from ..formats.pdf.pdf_io import extract_pdf_text
from ..formats.pdf.pdf_redact import export_redacted_pdf, extract_pdf_plain, restore_pdf
from ..recognition.ner.pipeline import ConfiguredNERRecognizer, configured_ner_backend
from ..recognition.rules.any_rules import extra_rules_enabled
from ..recognition.redactor import detect_empty_field_hints, detect_entities, redact_text, redact_text_with_items
from ..domain.restorer import applied_restore_map, require_complete_restoration, restoration_status, restore_text, with_account_lexicon
from .batch import _ensure_docx_input, _ensure_xlsx_input
from ..formats.xlsx.xlsx_io import (
    extract_xlsx_redaction_text,
    extract_xlsx_text,
    extract_xlsx_workbook,
    export_redacted_xlsx,
    read_xlsx_views,
    redact_xlsx_result,
    highlight_xlsx,
    restore_xlsx,
    workbook_to_preview_html,
)


def _safe_filename(raw: object, default: str) -> str:
    if raw is not None and not isinstance(raw, str):
        raise ValueError("文件名格式无效")
    cleaned = str(raw or "").replace("\x00", "").strip()
    if cleaned in {".", ".."} or "/" in cleaned or "\\" in cleaned:
        raise ValueError("文件名格式无效")
    try:
        encoded = cleaned.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise ValueError("文件名包含无效字符") from exc
    # Leave room for generated suffixes on filesystems with a 255-byte name
    # limit. Chinese names reach that boundary before 255 code points.
    if len(encoded) > 220 or any(ord(character) < 32 for character in cleaned):
        raise ValueError("文件名过长或包含控制字符，请缩短名称后重试")
    name = Path(cleaned).name if cleaned else ""
    if not name or name in {".", ".."}:
        return default
    return name


def _decode_file_base64(raw: object) -> bytes:
    if raw is None:
        raise ValueError("文件为空")
    if not isinstance(raw, (str, bytes)):
        raise ValueError("文件内容格式无效")
    if isinstance(raw, str) and not raw.strip():
        raise ValueError("文件为空")
    try:
        data = base64.b64decode(raw, validate=False)
    except Exception as exc:
        raise ValueError("文件编码格式无效") from exc
    if not data:
        raise ValueError("文件为空")
    return data


def profile_of(payload: dict[str, Any]) -> str | None:
    profile = str(payload.get("profile") or "").strip()
    return profile if profile == "contract_review" else None


def entity_types_of(payload: dict[str, Any]):
    if "entity_types" not in payload or payload.get("entity_types") is None:
        from ..domain.field_registry import SELECTABLE_ENTITY_TYPES

        return SELECTABLE_ENTITY_TYPES
    raw = payload.get("entity_types")
    if not isinstance(raw, (list, tuple, set, str)):
        raise ValueError("字段类型列表格式无效")
    if isinstance(raw, (list, tuple, set)) and any(not isinstance(x, str) for x in raw):
        raise ValueError("字段类型列表格式无效")
    return raw


def extra_rule_ids_of(payload: dict[str, Any]):
    raw = payload.get("extra_rule_ids")
    if raw is not None and not isinstance(raw, (list, tuple, set, str)):
        raise ValueError("扩展规则列表格式无效")
    if isinstance(raw, (list, tuple, set)) and any(not isinstance(x, str) for x in raw):
        raise ValueError("扩展规则列表格式无效")
    return raw


def _pdf_render_mode(value: object) -> str:
    return normalize_mode(value)


def _mode_of(payload: dict[str, Any], redaction_map: RedactionMap | None = None) -> str:
    return normalize_mode(payload.get("redaction_mode") or (redaction_map.redaction_mode if redaction_map else None))


def _output_name(filename: str, mode: str, suffix: str, redaction_map: RedactionMap | None = None) -> str:
    return safe_output_name(_safe_filename(filename, 'output' + suffix), mode, suffix, redaction_map.output_policy if redaction_map else None)


def _configure_output(redaction_map: RedactionMap, payload: dict[str, Any]) -> None:
    configure_output_policy(redaction_map, payload.get("output_policy", redaction_map.output_policy))


def _boolean_of(payload: dict[str, Any], key: str) -> bool:
    value = payload.get(key)
    if value is None:
        return False
    if not isinstance(value, bool):
        raise ValueError(f"{key} 必须为布尔值")
    if key == "enable_raner" and value:
        from ..recognition.ner.pipeline import ner_model_available

        if not ner_model_available():
            return False
    return value


def redact_text_payload(payload: dict[str, Any]) -> dict[str, Any]:
    normalize_output_policy(payload.get("output_policy"))
    raw_text = payload.get("text")
    if raw_text is not None and not isinstance(raw_text, str):
        raise ValueError("文本内容格式无效")
    text = raw_text or ""
    source_file = payload.get("source_file")
    if source_file is not None and not isinstance(source_file, str):
        raise ValueError("source_file 格式无效")
    enable_raner = _boolean_of(payload, "enable_raner")
    profile = profile_of(payload)
    entity_types = entity_types_of(payload)
    with extra_rules_enabled(extra_rule_ids_of(payload)):
        result = _redact_text_payload_body(text, source_file, enable_raner, profile, entity_types)
    mode = _mode_of(payload)
    mapping = RedactionMap.from_dict(result["redaction_map"])
    mapping.redaction_mode = mode
    _configure_output(mapping, payload)
    result["redaction_map"] = mapping.to_dict()
    result["restorable"] = mapping.restorable
    result["redacted_text"] = render_text(text, mapping.items, mode)
    return result


def _redact_text_payload_body(text, source_file, enable_raner, profile, entity_types) -> dict[str, Any]:
    model_items = _detect_model_items(text, enable_raner)
    if model_items or enable_raner or _ner_backend() == "gliner":
        items = detect_entities(text, entity_types=entity_types)
        items.extend(model_items)
        redacted_text, redaction_map = redact_text_with_items(
            text, items, source_file=source_file, profile=profile, entity_types=entity_types, pure_model=bool(enable_raner)
        )
    else:
        redacted_text, redaction_map = redact_text(
            text, source_file=source_file, profile=profile, entity_types=entity_types
        )
    return {
        "redacted_text": redacted_text,
        "redaction_map": redaction_map.to_dict(),
        "redaction_hints": [item.to_dict() for item in detect_empty_field_hints(text)],
        "recognizers": {
            "regex": True,
            "raner": enable_raner and _ner_backend() == "raner",
            "gliner": _ner_backend() == "gliner",
            "ernie": enable_raner and _ner_backend() in ("ernie", "ernie-raw"),
            "profile": profile or "default",
        },
    }


def _ner_backend() -> str:
    return configured_ner_backend()


def _detect_model_items(text: str, enable_raner: bool):
    return ConfiguredNERRecognizer(enable_raner=enable_raner).detect(text)


def _require_exact_file_restoration(
    redacted_text: str,
    restored_text: str,
    redaction_map: RedactionMap,
) -> None:
    if restored_text != restore_text(redacted_text, redaction_map):
        raise RuntimeError("文件还原结果未通过逐字校验，已中止输出以避免生成不完整还原稿。")


def _required_restore_map(
    payload: dict[str, Any], source_file: str, *, allow_empty: bool = False
) -> RedactionMap:
    raw_map = payload.get("redaction_map")
    if raw_map is not None and not isinstance(raw_map, dict):
        raise ValueError("脱敏映射表格式无效")
    parsed_doc_map = (
        RedactionMap.from_dict({**raw_map, "source_file": raw_map.get("source_file") or source_file})
        if isinstance(raw_map, dict)
        else None
    )
    if parsed_doc_map is not None and not parsed_doc_map.restorable:
        raise ValueError("当前文件包含遮盖、留空或数值变换等不可逆输出策略，无法按占位符完整还原；请使用原始文件或原生项目。")
    document_map = parsed_doc_map if (parsed_doc_map and parsed_doc_map.items) else None
    redaction_map = with_account_lexicon(document_map, source_file)
    if not redaction_map.items and not allow_empty:
        raise ValueError("当前账号还没有任何脱敏记录，无法还原。")
    return redaction_map


def _resolve_restore_status(
    text: str,
    redaction_map: RedactionMap,
    *,
    allow_partial: bool = False,
) -> dict[str, object]:
    if not allow_partial:
        return require_complete_restoration(text, redaction_map)
    status = restoration_status(text, redaction_map)
    if int(status.get("applied_count") or 0) == 0 and int(status.get("unmatched_count") or 0) > 0:
        raise ValueError(
            f"检测到 {status['unmatched_count']} 个占位符不在当前账号的映射表里；"
            "为避免生成不完整还原稿，本次操作已中止。"
        )
    return status


def restore_text_payload(payload: dict[str, Any]) -> dict[str, Any]:
    allow_partial = bool(payload.get("allow_partial"))
    raw_redacted = payload.get("redacted_text")
    if raw_redacted is not None and not isinstance(raw_redacted, str):
        raise ValueError("待还原文本格式无效")
    redacted_text = raw_redacted or ""
    redaction_map = _required_restore_map(payload, "restore.txt", allow_empty=allow_partial)
    restore_status = _resolve_restore_status(
        redacted_text, redaction_map, allow_partial=allow_partial
    )
    restored_text = restore_text(redacted_text, redaction_map)
    applied_map = applied_restore_map("restore.txt", redacted_text, redaction_map)
    return {
        "restored_text": restored_text,
        "applied": restored_text != redacted_text,
        "redaction_map": applied_map.to_dict(),
        "lexicon": get_lexicon().status(),
        **restore_status,
    }


def redact_pdf_payload(payload: dict[str, Any]) -> dict[str, Any]:
    report_progress("pdf_read", 0, 0, "正在读取 PDF…")
    normalize_output_policy(payload.get("output_policy"))
    filename = _safe_filename(payload.get("filename"), "input.pdf")
    raw_bytes = _decode_file_base64(payload.get("file_base64"))
    enable_raner = _boolean_of(payload, "enable_raner")
    enable_ocr = _boolean_of(payload, "enable_ocr")
    profile = profile_of(payload)
    entity_types = entity_types_of(payload)
    redaction_mode = _pdf_render_mode(payload.get("redaction_mode"))
    try:
        raw_min = payload.get("min_chars_per_page")
        # 0 is a real threshold (accept an empty page). Only a missing value uses the default.
        min_chars = 20 if raw_min is None or raw_min == "" else int(raw_min)
    except (TypeError, ValueError) as exc:
        raise ValueError("min_chars_per_page 格式无效") from exc
    with extra_rules_enabled(extra_rule_ids_of(payload)), tempfile.TemporaryDirectory() as tmp_dir:
        input_path = Path(tmp_dir) / filename
        input_path.write_bytes(raw_bytes)
        source_text, pdf_meta = extract_pdf_text(
            input_path, enable_ocr=enable_ocr, min_chars_per_page=min_chars
        )
        report_progress("pdf_detect", 0, 0, "页面文字提取完成，正在识别敏感信息")
        model_items = _detect_model_items(source_text, enable_raner)
        if enable_raner:
            items = detect_entities(source_text, entity_types=entity_types)
            items.extend(model_items)
            redacted_text, redaction_map = redact_text_with_items(
                source_text, items, source_file=filename, profile=profile, entity_types=entity_types, pure_model=bool(enable_raner)
            )
        else:
            redacted_text, redaction_map = redact_text(
                source_text, source_file=filename, profile=profile, entity_types=entity_types
            )
        redaction_map.source_binary_digest = hashlib.sha256(input_path.read_bytes()).hexdigest()
        redaction_map.redaction_mode = redaction_mode
        _configure_output(redaction_map, payload)
        redacted_text = render_text(source_text, redaction_map.items, redaction_mode)
        used_ocr = bool(pdf_meta.get("pages_using_ocr"))
        defer_export = bool(payload.get("_defer_export"))
        output_path = Path(tmp_dir) / f"{input_path.stem}_redacted.pdf"
        pdf_file = ""
        pdf_error = ""
        pdf_stats: dict[str, Any] = {}
        if not defer_export:
            try:
                pdf_stats = export_redacted_pdf(
                    input_path,
                    output_path,
                    redaction_map,
                    enable_ocr=enable_ocr,
                    pages_using_ocr=pdf_meta.get("pages_using_ocr") or [],
                    remote_ocr_pages=pdf_meta.get("remote_ocr_pages") or [],
                    source_text=source_text,
                    mode=redaction_mode,
                )
                pdf_file = base64.b64encode(output_path.read_bytes()).decode("ascii")
            except Exception as exc:
                pdf_error = str(exc)
        result = {
            "filename": _output_name(filename, redaction_mode, ".pdf", redaction_map),
            "source_text": source_text,
            "redacted_text": redacted_text,
            "file_base64": pdf_file,
            "redacted_preview_pdf_base64": pdf_file,
            "redacted_preview_pdf_error": pdf_error,
            "pdf_apply": pdf_stats,
            "redaction_map": redaction_map.to_dict(),
            "rendered_map_revision": redaction_map.review_revision,
            "redaction_hints": [item.to_dict() for item in detect_empty_field_hints(source_text)],
            "recognizers": {
                "regex": True,
                "raner": enable_raner and _ner_backend() == "raner",
                "gliner": enable_raner and _ner_backend() == "gliner",
                "ernie": enable_raner and _ner_backend() in ("ernie", "ernie-raw"),
                "ocr": used_ocr,
                "ocr_engine": str(pdf_meta.get("engine") or "paddleocr"),
                "profile": profile or "default",
            },
            "pdf_meta": pdf_meta,
            "restorable": redaction_map.restorable,
        }
        if defer_export:
            result["_export_deferred"] = True
        return result


def legacy_docx_review_text(payload: dict[str, Any]) -> str:
    """Rebuild the exact text indexed before table controls were supported."""
    with tempfile.TemporaryDirectory() as directory:
        tmp = Path(directory)
        source = tmp / _safe_filename(payload.get("filename"), "input.docx")
        source.write_bytes(_decode_file_base64(payload.get("file_base64")))
        return extract_docx_redaction_text(_ensure_docx_input(source, tmp), legacy_table_layout=True)


def read_docx_payload(payload: dict[str, Any]) -> dict[str, Any]:
    filename = _safe_filename(payload.get("filename"), "input.docx")
    raw_bytes = _decode_file_base64(payload.get("file_base64"))
    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_path = Path(tmp_dir)
        input_path = tmp_path / filename
        input_path.write_bytes(raw_bytes)
        docx_path = _ensure_docx_input(input_path, tmp_path)
        from ..formats.docx.docx_io import (
            _build_docx_text_layout_from_roots,
            _detect_docx_empty_field_hints,
            _read_redactable_roots,
        )

        roots = _read_redactable_roots(docx_path)
        layout = _build_docx_text_layout_from_roots(
            roots.values(), input_path=docx_path, part_names=roots.keys()
        )
        return {
            "filename": filename,
            "converted_filename": docx_path.name,
            "preview_file_base64": base64.b64encode(docx_path.read_bytes()).decode("ascii"),
            "source_text": layout.text,
            "preview_pdf_base64": "",
            "preview_pdf_error": "",
            "redaction_hints": [item.to_dict() for item in _detect_docx_empty_field_hints(layout)],
        }


def read_xlsx_payload(payload: dict[str, Any]) -> dict[str, Any]:
    filename = _safe_filename(payload.get("filename"), "input.xlsx")
    raw_bytes = _decode_file_base64(payload.get("file_base64"))
    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_path = Path(tmp_dir)
        input_path = tmp_path / filename
        input_path.write_bytes(raw_bytes)
        xlsx_path = _ensure_xlsx_input(input_path, tmp_path)
        source_text, workbook, hints = read_xlsx_views(xlsx_path)
        return {
            "filename": filename,
            "converted_filename": xlsx_path.name,
            "source_text": source_text,
            "workbook": workbook,
            "preview_html": workbook_to_preview_html(workbook),
            "preview_pdf_base64": "",
            "preview_pdf_error": "",
            "preview_file_base64": base64.b64encode(xlsx_path.read_bytes()).decode("ascii"),
            "redaction_hints": [item.to_dict() for item in hints],
        }


def preview_xlsx_pdf_payload(payload: dict[str, Any]) -> dict[str, Any]:
    filename = _safe_filename(payload.get("filename"), "input.xlsx")
    raw_bytes = _decode_file_base64(payload.get("file_base64"))
    raw_map = payload.get("redaction_map")
    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_path = Path(tmp_dir)
        input_path = tmp_path / filename
        input_path.write_bytes(raw_bytes)
        xlsx_path = _ensure_xlsx_input(input_path, tmp_path)
        preview_path = xlsx_path
        if raw_map is not None:
            preview_path = tmp_path / f"{xlsx_path.stem}_preview.xlsx"
            export_redacted_xlsx(xlsx_path, preview_path, RedactionMap.from_dict(raw_map))
        return {
            "filename": filename,
            "file_base64": base64.b64encode(preview_path.read_bytes()).decode("ascii"),
            "preview_pdf_base64": "",
            "preview_pdf_error": "",
        }


def redact_docx_payload(payload: dict[str, Any]) -> dict[str, Any]:
    policy = normalize_output_policy(payload.get("output_policy"))
    filename = _safe_filename(payload.get("filename"), "input.docx")
    raw_bytes = _decode_file_base64(payload.get("file_base64"))
    enable_raner = _boolean_of(payload, "enable_raner")
    profile = profile_of(payload)
    entity_types = entity_types_of(payload)
    with extra_rules_enabled(extra_rule_ids_of(payload)), tempfile.TemporaryDirectory() as tmp_dir:
        tmp_path = Path(tmp_dir)
        input_path = tmp_path / filename
        output_path = tmp_path / f"{input_path.stem}_redacted.docx"
        input_path.write_bytes(raw_bytes)
        docx_path = _ensure_docx_input(input_path, tmp_path)
        defer_export = bool(payload.get("_defer_export"))
        if policy:
            redaction_map, source_text, _redacted_text, hints = redact_docx(
                docx_path,
                output_path,
                source_file=filename,
                enable_raner=enable_raner,
                profile=profile,
                entity_types=entity_types,
                redaction_mode=_mode_of(payload),
                return_details=True,
                write_output=not defer_export,
            )
            _configure_output(redaction_map, payload)
            if defer_export:
                redacted_text = render_text(
                    source_text, redaction_map.items, redaction_map.redaction_mode
                )
            else:
                export_redacted_docx(docx_path, output_path, redaction_map)
                redacted_text = extract_docx_redaction_text(output_path)
        else:
            redaction_map, source_text, redacted_text, hints = redact_docx(
                docx_path,
                output_path,
                source_file=filename,
                enable_raner=enable_raner,
                profile=profile,
                entity_types=entity_types,
                redaction_mode=_mode_of(payload),
                return_details=True,
                write_output=not defer_export,
            )
        # Skip building multi-MB base64 highlight DOCX copies for ultra-large Word files
        # (>500k chars) because LibreOffice cannot convert 1,000+ page PDFs within the
        # preview timeout and the frontend uses the fast virtualized PageDocumentView.
        is_ultra_large_docx = len(source_text) > 500_000
        if defer_export or is_ultra_large_docx:
            hl_orig_b64 = ""
            hl_red_b64 = ""
        else:
            highlight_original = tmp_path / f"{docx_path.stem}_hl_original.docx"
            highlight_redacted = tmp_path / f"{output_path.stem}_hl_redacted.docx"
            highlight_docx(docx_path, highlight_original, redaction_map.items, side="original")
            highlight_docx(
                output_path,
                highlight_redacted,
                rendered_items(redaction_map.items, redaction_map.redaction_mode),
                side="redacted",
            )
            hl_orig_b64 = base64.b64encode(highlight_original.read_bytes()).decode("ascii")
            hl_red_b64 = base64.b64encode(highlight_redacted.read_bytes()).decode("ascii")
        if defer_export:
            export_audit = {}
            file_b64 = ""
        else:
            report_progress("docx_audit", 95, 100, "正在执行脱敏完整性检查")
            export_audit = audit_office_package(output_path, redaction_map)
            file_b64 = base64.b64encode(output_path.read_bytes()).decode("ascii")
        result = {
            "filename": _output_name(filename, redaction_map.redaction_mode, ".docx", redaction_map),
            "restorable": redaction_map.restorable,
            "source_text": source_text,
            "redacted_text": redacted_text,
            "file_base64": file_b64,
            "highlight_original_base64": hl_orig_b64,
            "highlight_redacted_base64": hl_red_b64,
            "highlight_version": HIGHLIGHT_VERSION,
            "preview_pdf_base64": "",
            "preview_pdf_error": "",
            "redacted_preview_pdf_base64": "",
            "redacted_preview_pdf_error": "",
            "redaction_map": redaction_map.to_dict(),
            "export_audit": export_audit,
            "redaction_hints": [item.to_dict() for item in hints],
            "recognizers": {"regex": True, "raner": enable_raner, "profile": profile or "default"},
        }
        if defer_export:
            result["_export_deferred"] = True
        return result


def redact_xlsx_payload(payload: dict[str, Any]) -> dict[str, Any]:
    normalize_output_policy(payload.get("output_policy"))
    filename = _safe_filename(payload.get("filename"), "input.xlsx")
    raw_bytes = _decode_file_base64(payload.get("file_base64"))
    enable_raner = _boolean_of(payload, "enable_raner")
    profile = profile_of(payload)
    entity_types = entity_types_of(payload)
    with extra_rules_enabled(extra_rule_ids_of(payload)), tempfile.TemporaryDirectory() as tmp_dir:
        tmp_path = Path(tmp_dir)
        input_path = tmp_path / filename
        output_path = tmp_path / f"{input_path.stem}_redacted.xlsx"
        input_path.write_bytes(raw_bytes)
        xlsx_path = _ensure_xlsx_input(input_path, tmp_path)
        defer_export = bool(payload.get("_defer_export"))
        redacted = redact_xlsx_result(
            xlsx_path,
            output_path,
            source_file=filename,
            enable_raner=enable_raner,
            profile=profile,
            entity_types=entity_types,
            redaction_mode=_mode_of(payload),
            output_policy=payload.get("output_policy"),
            column_rules=payload.get("column_rules"),
            write_output=not defer_export,
        )
        redaction_map = redacted.redaction_map
        if defer_export:
            highlights = {
                "highlight_original_base64": "",
                "highlight_redacted_base64": "",
                "highlight_version": HIGHLIGHT_VERSION,
            }
            export_audit = {}
            file_b64 = ""
        else:
            report_progress("xlsx_highlights", 93, 100, "正在生成原文与脱敏预览")
            highlights = _office_highlights(xlsx_path, output_path, redaction_map, tmp_path)
            report_progress("xlsx_highlights", 97, 100, "预览生成完成")
            report_progress("xlsx_audit", 98, 100, "正在执行脱敏完整性检查")
            export_audit = audit_office_package(output_path, redaction_map)
            report_progress("xlsx_audit", 99, 100, "完整性检查完成，正在保存结果")
            file_b64 = base64.b64encode(output_path.read_bytes()).decode("ascii")
        result = {
            **highlights,
            "filename": _output_name(filename, redaction_map.redaction_mode, ".xlsx", redaction_map),
            "restorable": redaction_map.restorable,
            "source_text": redacted.source_text,
            "workbook": redacted.workbook,
            "preview_pdf_base64": "",
            "preview_pdf_error": "",
            "preview_file_base64": base64.b64encode(xlsx_path.read_bytes()).decode("ascii"),
            "redacted_text": redacted.redacted_text,
            "redacted_workbook": redacted.redacted_workbook,
            "redacted_preview_pdf_base64": "",
            "redacted_preview_pdf_error": "",
            "file_base64": file_b64,
            "redaction_map": redaction_map.to_dict(),
            "export_audit": export_audit,
            "redaction_hints": [item.to_dict() for item in redacted.hints],
            "recognizers": {"regex": True, "raner": enable_raner, "profile": profile or "default"},
        }
        if defer_export:
            result["_export_deferred"] = True
        return result


def restore_docx_payload(payload: dict[str, Any]) -> dict[str, Any]:
    filename = _safe_filename(payload.get("filename"), "redacted.docx")
    raw_bytes = _decode_file_base64(payload.get("file_base64"))
    allow_partial = bool(payload.get("allow_partial"))
    redaction_map = _required_restore_map(payload, filename, allow_empty=allow_partial)
    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_path = Path(tmp_dir)
        input_path = tmp_path / filename
        output_path = tmp_path / f"{input_path.stem}_restored.docx"
        input_path.write_bytes(raw_bytes)
        verification_input = extract_docx_redaction_text(input_path)
        restore_status = _resolve_restore_status(
            verification_input, redaction_map, allow_partial=allow_partial
        )
        restore_docx(input_path, output_path, redaction_map)
        verification_output = extract_docx_redaction_text(output_path)
        if not allow_partial:
            _require_exact_file_restoration(verification_input, verification_output, redaction_map)
        redacted_text = verification_input.strip()
        restored_text = verification_output.strip()
        applied_map = applied_restore_map(filename, verification_input, redaction_map)
        return {
            **_office_highlights(output_path, input_path, applied_map, tmp_path),
            "filename": output_path.name,
            "redacted_text": redacted_text,
            "restored_text": restored_text,
            "file_base64": base64.b64encode(output_path.read_bytes()).decode("ascii"),
            "applied": verification_output != verification_input,
            "redaction_map": applied_map.to_dict(),
            "source_document_id": str(payload.get("source_document_id") or payload.get("document_id") or ""),
            "lexicon": get_lexicon().status(),
            **restore_status,
        }


def restore_xlsx_payload(payload: dict[str, Any]) -> dict[str, Any]:
    filename = _safe_filename(payload.get("filename"), "redacted.xlsx")
    raw_bytes = _decode_file_base64(payload.get("file_base64"))
    allow_partial = bool(payload.get("allow_partial"))
    redaction_map = _required_restore_map(payload, filename, allow_empty=allow_partial)
    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_path = Path(tmp_dir)
        input_path = tmp_path / filename
        output_path = tmp_path / f"{input_path.stem}_restored.xlsx"
        input_path.write_bytes(raw_bytes)
        redacted_text = extract_xlsx_text(input_path)
        restore_status = _resolve_restore_status(
            redacted_text, redaction_map, allow_partial=allow_partial
        )
        restore_xlsx(input_path, output_path, redaction_map)
        restored_text = extract_xlsx_text(output_path)
        if not allow_partial:
            _require_exact_file_restoration(redacted_text, restored_text, redaction_map)
        applied_map = applied_restore_map(filename, redacted_text, redaction_map)
        return {
            "filename": output_path.name,
            "redacted_text": redacted_text,
            "restored_text": restored_text,
            "workbook": extract_xlsx_workbook(input_path),
            "restored_workbook": extract_xlsx_workbook(output_path),
            "file_base64": base64.b64encode(output_path.read_bytes()).decode("ascii"),
            "applied": restored_text != redacted_text,
            "redaction_map": applied_map.to_dict(),
            "source_document_id": str(payload.get("source_document_id") or payload.get("document_id") or ""),
            "lexicon": get_lexicon().status(),
            **restore_status,
        }


def export_redacted_docx_payload(payload: dict[str, Any]) -> dict[str, Any]:
    filename = _safe_filename(payload.get("filename"), "input.docx")
    raw_bytes = _decode_file_base64(payload.get("file_base64"))
    raw_map = payload.get("redaction_map")
    redaction_map = RedactionMap.from_dict({} if raw_map is None else raw_map)
    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_path = Path(tmp_dir)
        input_path = tmp_path / filename
        output_path = tmp_path / f"{input_path.stem}_redacted.docx"
        input_path.write_bytes(raw_bytes)
        docx_path = _ensure_docx_input(input_path, tmp_path)
        redaction_map.redaction_mode = _mode_of(payload, redaction_map)
        _configure_output(redaction_map, payload)
        redacted_text = export_redacted_docx(docx_path, output_path, redaction_map, return_review_text=True)
        highlights = (
            {
                "highlight_original_base64": "",
                "highlight_redacted_base64": "",
                "highlight_version": HIGHLIGHT_VERSION,
            }
            if payload.get("_skip_highlights")
            else _office_highlights(docx_path, output_path, redaction_map, tmp_path)
        )
        return {
            **highlights,
            "filename": _output_name(filename, redaction_map.redaction_mode, ".docx", redaction_map),
            "redaction_map": redaction_map.to_dict(),
            "restorable": redaction_map.restorable,
            "redacted_text": redacted_text,
            "file_base64": base64.b64encode(output_path.read_bytes()).decode("ascii"),
            "export_audit": audit_office_package(output_path, redaction_map),
        }


def export_redacted_xlsx_payload(payload: dict[str, Any]) -> dict[str, Any]:
    filename = _safe_filename(payload.get("filename"), "input.xlsx")
    raw_bytes = _decode_file_base64(payload.get("file_base64"))
    raw_map = payload.get("redaction_map")
    redaction_map = RedactionMap.from_dict({} if raw_map is None else raw_map)
    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_path = Path(tmp_dir)
        input_path = tmp_path / filename
        output_path = tmp_path / f"{input_path.stem}_redacted.xlsx"
        input_path.write_bytes(raw_bytes)
        xlsx_path = _ensure_xlsx_input(input_path, tmp_path)
        redaction_map.redaction_mode = _mode_of(payload, redaction_map)
        _configure_output(redaction_map, payload)
        export_redacted_xlsx(xlsx_path, output_path, redaction_map)
        return {
            **_office_highlights(xlsx_path, output_path, redaction_map, tmp_path),
            "filename": _output_name(filename, redaction_map.redaction_mode, ".xlsx", redaction_map),
            "redaction_map": redaction_map.to_dict(),
            "restorable": redaction_map.restorable,
            "redacted_text": extract_xlsx_redaction_text(output_path),
            "file_base64": base64.b64encode(output_path.read_bytes()).decode("ascii"),
            "export_audit": audit_office_package(output_path, redaction_map),
        }


def export_redacted_docx_from_text_payload(payload: dict[str, Any]) -> dict[str, Any]:
    filename = _safe_filename(payload.get("filename"), "input.pdf")
    raw_redacted = payload.get("redacted_text")
    if raw_redacted is not None and not isinstance(raw_redacted, str):
        raise ValueError("脱敏文本格式无效")
    redacted_text = str(raw_redacted or "")
    with tempfile.TemporaryDirectory() as tmp_dir:
        output_path = Path(tmp_dir) / f"{Path(filename).stem}_脱敏.docx"
        export_text_to_docx(redacted_text, output_path)
        return {
            "filename": output_path.name,
            "redacted_text": redacted_text,
            "file_base64": base64.b64encode(output_path.read_bytes()).decode("ascii"),
        }


def _pdf_ocr_pages(payload: dict[str, Any]) -> list[int]:
    meta = payload.get("pdf_meta")
    if meta is not None and not isinstance(meta, dict):
        raise ValueError("pdf_meta 格式无效")
    meta = meta or {}
    raw = meta.get("pages_using_ocr") or payload.get("pages_using_ocr") or []
    if not isinstance(raw, (list, tuple, set)):
        raise ValueError("pages_using_ocr 格式无效")
    pages: list[int] = []
    for value in raw:
        try:
            page = int(value)
        except (TypeError, ValueError):
            continue
        if page > 0:
            pages.append(page)
    return pages


def export_redacted_pdf_payload(payload: dict[str, Any]) -> dict[str, Any]:
    filename = _safe_filename(payload.get("filename"), "input.pdf")
    raw_bytes = _decode_file_base64(payload.get("file_base64"))
    raw_map = payload.get("redaction_map")
    redaction_map = RedactionMap.from_dict({} if raw_map is None else raw_map)
    enable_ocr = _boolean_of(payload, "enable_ocr")
    redaction_mode = _pdf_render_mode(
        payload.get("redaction_mode") or redaction_map.redaction_mode
    )
    redaction_map.redaction_mode = redaction_mode
    _configure_output(redaction_map, payload)
    pdf_meta = payload.get("pdf_meta")
    if pdf_meta is not None and not isinstance(pdf_meta, dict):
        raise ValueError("pdf_meta 格式无效")
    with tempfile.TemporaryDirectory() as tmp_dir:
        input_path = Path(tmp_dir) / filename
        output_path = Path(tmp_dir) / f"{input_path.stem}_redacted.pdf"
        input_path.write_bytes(raw_bytes)
        source_text = payload.get("source_text")
        if source_text is not None and not isinstance(source_text, str):
            raise ValueError("source_text 格式无效")
        if source_text is None:
            source_text, _ = extract_pdf_text(input_path, enable_ocr=enable_ocr)
        stats = export_redacted_pdf(
            input_path,
            output_path,
            redaction_map,
            enable_ocr=enable_ocr,
            pages_using_ocr=_pdf_ocr_pages(payload),
            remote_ocr_pages=(pdf_meta or {}).get("remote_ocr_pages") or [],
            source_text=source_text,
            mode=redaction_mode,
        )
        encoded = base64.b64encode(output_path.read_bytes()).decode("ascii")
        return {
            "filename": _output_name(filename, redaction_mode, ".pdf", redaction_map),
            "redacted_text": extract_pdf_plain(output_path),
            "file_base64": encoded,
            "redacted_preview_pdf_base64": encoded,
            "pdf_apply": stats,
            "redaction_map": redaction_map.to_dict(),
            "rendered_map_revision": redaction_map.review_revision,
            "restorable": redaction_map.restorable,
        }


def restore_pdf_payload(payload: dict[str, Any]) -> dict[str, Any]:
    filename = _safe_filename(payload.get("filename"), "redacted.pdf")
    raw_bytes = _decode_file_base64(payload.get("file_base64"))
    allow_partial = bool(payload.get("allow_partial", True))
    redaction_map = _required_restore_map(payload, filename, allow_empty=allow_partial)
    if redaction_map.redaction_mode != "placeholder":
        raise ValueError("涂黑或星号 PDF 是不可逆脱敏稿，不能执行还原")
    orig_pdf_raw = str(payload.get("_original_pdf_path") or "").strip()
    orig_pdf_path = Path(orig_pdf_raw) if orig_pdf_raw else None
    with tempfile.TemporaryDirectory() as tmp_dir:
        input_path = Path(tmp_dir) / filename
        output_path = Path(tmp_dir) / f"{input_path.stem}_restored.pdf"
        input_path.write_bytes(raw_bytes)
        redacted_text = extract_pdf_plain(input_path)
        restore_status = _resolve_restore_status(
            redacted_text, redaction_map, allow_partial=allow_partial
        )
        pdf_restore = restore_pdf(
            input_path, output_path, redaction_map, original_pdf_path=orig_pdf_path,
        )
        pdf_applied_count = int(pdf_restore.get("applied") or 0)
        if not allow_partial and pdf_applied_count < int(restore_status["applied_count"]):
            raise RuntimeError("PDF 还原结果未通过占位符数量校验，已中止输出以避免生成不完整还原稿。")
        restored_text = extract_pdf_plain(output_path)
        applied_map = applied_restore_map(filename, redacted_text, redaction_map)
        raw_restored_layout = pdf_restore.get("restored_layout") or {}
        if isinstance(raw_restored_layout, dict) and raw_restored_layout:
            from ..domain.lexicon import token_aliases

            mapped_layout: dict[str, list[dict[str, Any]]] = {}
            occ_counts: dict[str, int] = {}
            for item in applied_map.items:
                aliases = token_aliases(item.redacted_text)
                canonical = (
                    next((t for t in aliases if t.startswith("{{")), aliases[0])
                    if aliases
                    else item.redacted_text
                )
                idx = occ_counts.get(canonical, 0)
                occ_counts[canonical] = idx + 1
                occ_key = f"{canonical}#{idx}"
                if occ_key in raw_restored_layout:
                    mapped_layout[item.id] = raw_restored_layout[occ_key]
                elif f"{canonical}#0" in raw_restored_layout:
                    mapped_layout[item.id] = raw_restored_layout[f"{canonical}#0"]
            if mapped_layout:
                applied_map.pdf_layout = mapped_layout
        elif redaction_map.pdf_layout:
            applied_map.pdf_layout = dict(redaction_map.pdf_layout)
        return {
            "filename": f"{Path(filename).stem}_还原.pdf".replace("_脱敏_还原", "_还原"),
            "redacted_text": redacted_text,
            "restored_text": restored_text,
            "file_base64": base64.b64encode(output_path.read_bytes()).decode("ascii"),
            "applied": pdf_applied_count > 0 or restored_text != redacted_text,
            "redaction_map": applied_map.to_dict(),
            "source_document_id": str(payload.get("source_document_id") or payload.get("document_id") or ""),
            "lexicon": get_lexicon().status(),
            **restore_status,
        }


def lexicon_sync_payload(payload: dict[str, Any]) -> dict[str, Any]:
    raw_map = payload.get("redaction_map") if "redaction_map" in payload else payload
    redaction_map = RedactionMap.from_dict(raw_map)
    get_lexicon().remember_items(redaction_map.items)
    return get_lexicon().status()


def _office_highlights(source, target, redaction_map, tmp_path):
    suffix = source.suffix.lower()
    if suffix == ".docx" and source.is_file():
        try:
            import zipfile

            with zipfile.ZipFile(source, "r") as zf:
                if sum(info.file_size for info in zf.infolist() if info.filename == "word/document.xml") > 8 * 1024 * 1024:
                    return {
                        "highlight_original_base64": "",
                        "highlight_redacted_base64": "",
                        "highlight_version": HIGHLIGHT_VERSION,
                    }
        except Exception:
            pass
    original = tmp_path / ("highlight_original" + source.suffix)
    redacted = tmp_path / ("highlight_redacted" + source.suffix)
    highlight = highlight_xlsx if suffix == ".xlsx" else highlight_docx
    highlight(source, original, redaction_map.items, side="original")
    highlight(target, redacted, rendered_items(redaction_map.items, redaction_map.redaction_mode), side="redacted")
    return {
        "highlight_original_base64": base64.b64encode(original.read_bytes()).decode("ascii"),
        "highlight_redacted_base64": base64.b64encode(redacted.read_bytes()).decode("ascii"),
        "highlight_version": HIGHLIGHT_VERSION,
    }


def pptx_payload(payload, action="read"):
    policy = normalize_output_policy(payload.get("output_policy"))
    from ..formats.pptx.pptx_io import extract_pptx_text, redact_pptx, export_pptx, restore_pptx, highlight_pptx
    from ..formats.office.office_convert import convert_office
    filename = _safe_filename(payload.get("filename"), "input.pptx")
    raw_bytes = _decode_file_base64(payload.get("file_base64"))
    with extra_rules_enabled(extra_rule_ids_of(payload)), tempfile.TemporaryDirectory() as d:
        tmp=Path(d); source=tmp/filename
        source.write_bytes(raw_bytes)
        source=convert_office(source,tmp/"converted","pptx")
        text=extract_pptx_text(source)
        result={"source_text":text,"converted_filename":source.name}
        if action=="read":
            result["preview_file_base64"] = base64.b64encode(source.read_bytes()).decode()
            return result
        target=tmp/(source.stem+"_"+action+".pptx")
        raw_map = payload.get("redaction_map")
        mapping=(
            _required_restore_map(payload, filename, allow_empty=bool(payload.get("allow_partial")))
            if action=="restore"
            else RedactionMap.from_dict({} if raw_map is None else raw_map)
        )
        restore_status = {}
        defer_export = action == "redact" and bool(payload.get("_defer_export"))
        if action=="redact":
            mapping=redact_pptx(source,target,enable_raner=_boolean_of(payload, "enable_raner"),profile=profile_of(payload),entity_types=entity_types_of(payload),redaction_mode=_mode_of(payload),write_output=not defer_export)
            if policy:
                _configure_output(mapping,payload)
                if not defer_export:
                    export_pptx(source,target,mapping)
            if defer_export:
                result.update(
                    filename=_output_name(filename, mapping.redaction_mode, ".pptx", mapping),
                    file_base64="",
                    redacted_text=render_text(text, mapping.items, mapping.redaction_mode),
                    redaction_map=mapping.to_dict(),
                    restorable=mapping.restorable,
                    export_audit={},
                    highlight_original_base64="",
                    highlight_redacted_base64="",
                    highlight_version=HIGHLIGHT_VERSION,
                    _export_deferred=True,
                )
                return result
        elif action=="restore":
            allow_partial = bool(payload.get("allow_partial"))
            restore_status=_resolve_restore_status(text,mapping,allow_partial=allow_partial)
            restore_pptx(source,target,mapping)
        else:
            mapping.redaction_mode=_mode_of(payload,mapping)
            _configure_output(mapping,payload)
            export_pptx(source,target,mapping)
        output_name = target.name if action=="restore" else _output_name(filename, mapping.redaction_mode, ".pptx", mapping)
        result.update(filename=output_name,file_base64=base64.b64encode(target.read_bytes()).decode(),redacted_text=extract_pptx_text(target),redaction_map=mapping.to_dict())
        if action=="restore":
            if not bool(payload.get("allow_partial")):
                _require_exact_file_restoration(text,result["redacted_text"],mapping)
            applied_map=applied_restore_map(filename,text,mapping)
            for side,path in [("original",target),("redacted",source)]:
                shown=applied_map.items if side=="original" else rendered_items(applied_map.items,applied_map.redaction_mode)
                out=tmp/(side+"_hl.pptx");highlight_pptx(path,out,shown,side=side)
                result["highlight_"+side+"_base64"]=base64.b64encode(out.read_bytes()).decode()
            result["highlight_version"]=HIGHLIGHT_VERSION
            result.update(restored_text=result['redacted_text'],redacted_text=text,applied=result["redacted_text"]!=text,redaction_map=applied_map.to_dict(),source_document_id=str(payload.get("source_document_id") or payload.get("document_id") or ""),**restore_status)
        else:
            result["restorable"]=mapping.restorable
            result["export_audit"]=audit_office_package(target,mapping)
            for side,path in [("original",source),("redacted",target)]:
                shown=mapping.items if side=="original" else rendered_items(mapping.items,mapping.redaction_mode)
                out=tmp/(side+"_hl.pptx");highlight_pptx(path,out,shown,side=side)
                result["highlight_"+side+"_base64"]=base64.b64encode(out.read_bytes()).decode()
            result["highlight_version"]=HIGHLIGHT_VERSION
        return result
