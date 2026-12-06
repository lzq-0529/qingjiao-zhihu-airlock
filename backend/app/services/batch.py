from __future__ import annotations

from dataclasses import replace
from datetime import datetime
import json
import tempfile
import threading
from pathlib import Path
from typing import Any
from uuid import uuid4

from ..core import config
from ..core.messages_en import localize
from ..formats.docx.docx_export import export_text_to_docx
from ..formats.docx.docx_io import (
    extract_docx_markdown,
    extract_docx_text,
)
from ..formats.xlsx.xlsx_io import (
    extract_xlsx_markdown,
    extract_xlsx_text,
)
from ..formats.pdf.pdf_io import extract_pdf_markdown, extract_pdf_text
from ..domain.lexicon import get_lexicon
from ..domain.models import EntityItem, RedactionMap
from ..domain.redaction_mode import render_text, replacement_for
from ..domain.strategies import configure_output_policy, normalize_output_policy, safe_output_name
from ..recognition.ner.pipeline import ConfiguredNERRecognizer
from ..domain.file_formats import (
    EXCEL_SUFFIXES,
    SUPPORTED_BATCH_SUFFIXES,
    WORD_SUFFIXES,
)
from ..recognition.redactor import (
    detect_entities,
    redact_text,
    redact_text_with_items,
)


BATCH_JOBS: dict[str, dict[str, Any]] = {}
BATCH_JOB_LOCK = threading.Lock()


class BatchOptions:
    def __init__(
        self,
        *,
        redact: bool,
        output_md: bool,
        output_docx: bool,
        enable_ocr: bool,
        enable_raner: bool,
        shared_mapping: bool = False,
        min_chars_per_page: int = 20,
        output_policy: object | None = None,
    ) -> None:
        self.redact = redact
        self.output_md = output_md
        self.output_docx = output_docx
        self.enable_ocr = enable_ocr
        self.enable_raner = enable_raner
        self.shared_mapping = shared_mapping
        self.min_chars_per_page = min_chars_per_page
        self.output_policy = normalize_output_policy(output_policy)

    @classmethod
    def from_payload(cls, payload: dict[str, Any]) -> "BatchOptions":
        return cls(
            redact=bool(payload.get("redact")),
            output_md=bool(payload.get("output_md")),
            output_docx=bool(payload.get("output_docx")),
            enable_ocr=bool(payload.get("enable_ocr")),
            enable_raner=bool(payload.get("enable_raner")),
            shared_mapping=bool(payload.get("shared_mapping")),
            output_policy=payload.get("output_policy"),
            min_chars_per_page=20
            if payload.get("min_chars_per_page") is None or payload.get("min_chars_per_page") == ""
            else int(payload.get("min_chars_per_page")),
        )


def run_batch_process(
    input_dir: Path,
    options: BatchOptions,
    *,
    progress_callback: Any | None = None,
    should_cancel: Any | None = None,
) -> dict[str, Any]:
    if not input_dir.is_dir():
        raise ValueError("输入文件夹不存在或不是文件夹")
    if not options.output_md and not options.output_docx:
        raise ValueError("请至少选择一种输出格式：MD 或 DOCX")
    files = _iter_batch_files(input_dir)
    if not files:
        raise ValueError("文件夹内未找到可处理文件：支持 .pdf、.doc、.docx、.xls、.xlsx、.txt、.md")

    output_dir = _next_batch_output_dir(input_dir)
    output_dir.mkdir(parents=True, exist_ok=False)
    recognizer = ConfiguredNERRecognizer(enable_raner=True) if options.redact and options.enable_raner else None

    rows: list[dict[str, Any]] = []
    if progress_callback:
        progress_callback(
            total=len(files),
            processed=0,
            current="",
            current_index=0,
            output_dir=str(output_dir),
        )

    if options.redact and options.shared_mapping:
        return _run_shared_mapping_batch(
            input_dir=input_dir,
            output_dir=output_dir,
            files=files,
            options=options,
            recognizer=recognizer,
            progress_callback=progress_callback,
            should_cancel=should_cancel,
        )

    cancelled = False
    for index, input_path in enumerate(files, start=1):
        if should_cancel and should_cancel():
            cancelled = True
            break
        if progress_callback:
            progress_callback(current=input_path.name, current_index=index)
        try:
            row = _process_batch_file(input_path, output_dir, options, recognizer)
        except Exception as exc:
            row = {
                "source": input_path.name,
                "status": "failed",
                "error": localize(str(exc)),
                "outputs": [],
                "entities": 0,
                "used_ocr": False,
            }
        rows.append(row)
        if progress_callback:
            progress_callback(processed=len(rows), items=rows)

    report_path = output_dir / "batch_report.md"
    report_path.write_text(_build_batch_report(input_dir, output_dir, options, rows), encoding="utf-8")

    success_count = sum(1 for row in rows if row["status"] == "ok")
    failed_count = len(rows) - success_count
    return {
        "output_dir": str(output_dir),
        "total": len(files),
        "processed": len(rows),
        "success": success_count,
        "failed": failed_count,
        "current_index": 0,
        "cancelled": cancelled,
        "items": rows,
        "report": report_path.name,
    }


def start_batch_job(input_dir: Path, options: BatchOptions, user_id: str | None = None) -> dict[str, Any]:
    job_id = uuid4().hex
    with BATCH_JOB_LOCK:
        BATCH_JOBS[job_id] = {
            "job_id": job_id,
            "user_id": user_id or "",
            "status": "running",
            "cancel_requested": False,
            "input_dir": str(input_dir),
            "output_dir": "",
            "total": 0,
            "processed": 0,
            "success": 0,
            "failed": 0,
            "current": "",
            "current_index": 0,
            "items": [],
            "report": "",
            "error": "",
            "cancelled": False,
        }

    thread = threading.Thread(
        target=_run_batch_job_thread,
        args=(job_id, input_dir, options, user_id),
        daemon=True,
    )
    thread.start()
    return get_batch_job(job_id, user_id=user_id)


def get_batch_job(job_id: str, *, user_id: str | None = None) -> dict[str, Any]:
    with BATCH_JOB_LOCK:
        job = BATCH_JOBS.get(job_id)
        if job is None:
            raise ValueError("批量任务不存在")
        if user_id and job.get("user_id") != user_id:
            raise ValueError("批量任务不存在")
        return dict(job)


def cancel_batch_job(job_id: str, *, user_id: str | None = None) -> dict[str, Any]:
    with BATCH_JOB_LOCK:
        job = BATCH_JOBS.get(job_id)
        if job is None:
            raise ValueError("批量任务不存在")
        if user_id and job.get("user_id") != user_id:
            raise ValueError("批量任务不存在")
        if job["status"] == "running":
            job["cancel_requested"] = True
            job["status"] = "stopping"
        return dict(job)


def _run_batch_job_thread(job_id: str, input_dir: Path, options: BatchOptions, user_id: str | None = None) -> None:
    def update(**patch: Any) -> None:
        with BATCH_JOB_LOCK:
            job = BATCH_JOBS.get(job_id)
            if job is not None:
                job.update(patch)

    def should_cancel() -> bool:
        with BATCH_JOB_LOCK:
            return bool(BATCH_JOBS.get(job_id, {}).get("cancel_requested"))

    try:
        result = _run_batch_process_for_user(
            input_dir,
            options,
            user_id=user_id,
            progress_callback=update,
            should_cancel=should_cancel,
        )
        status = "cancelled" if result.get("cancelled") else "done"
        update(status=status, current="", **result)
    except Exception as exc:
        update(status="failed", error=localize(str(exc)), current="", current_index=0)


def _run_batch_process_for_user(
    input_dir: Path,
    options: BatchOptions,
    *,
    user_id: str | None = None,
    progress_callback: Any | None = None,
    should_cancel: Any | None = None,
) -> dict[str, Any]:
    if not user_id:
        return run_batch_process(
            input_dir,
            options,
            progress_callback=progress_callback,
            should_cancel=should_cancel,
        )
    from ..core.db import SessionLocal, init_db
    from ..api.deps import user_lexicon_scope

    if SessionLocal is None:
        init_db()
    assert SessionLocal is not None
    session = SessionLocal()
    try:
        with user_lexicon_scope(session, user_id):
            result = run_batch_process(
                input_dir,
                options,
                progress_callback=progress_callback,
                should_cancel=should_cancel,
            )
        session.commit()
        return result
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def _iter_batch_files(input_dir: Path) -> list[Path]:
    return sorted(
        (
            path
            for path in input_dir.rglob("*")
            if path.is_file()
            and path.suffix.lower() in SUPPORTED_BATCH_SUFFIXES
            and not any(part.startswith("szzz-redact-output-") for part in path.parts)
        ),
        key=lambda path: str(path.relative_to(input_dir)).lower(),
    )


def _next_batch_output_dir(input_dir: Path) -> Path:
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    candidate = input_dir / f"szzz-redact-output-{stamp}"
    counter = 2
    while candidate.exists():
        candidate = input_dir / f"szzz-redact-output-{stamp}-{counter}"
        counter += 1
    return candidate


def _run_shared_mapping_batch(
    *,
    input_dir: Path,
    output_dir: Path,
    files: list[Path],
    options: BatchOptions,
    recognizer: ConfiguredNERRecognizer | None,
    progress_callback: Any | None,
    should_cancel: Any | None,
) -> dict[str, Any]:
    records: list[dict[str, Any]] = []
    rows: list[dict[str, Any]] = []
    cancelled = False

    for index, input_path in enumerate(files, start=1):
        if should_cancel and should_cancel():
            cancelled = True
            break
        if progress_callback:
            progress_callback(current=localize(f"识别：{input_path.name}"), current_index=index)
        try:
            source_text, meta = _extract_batch_text(input_path, options)
            source_markdown = _extract_batch_markdown(input_path, options, source_text)
            redaction_map = _detect_batch_redaction_map(
                source_text, input_path.name, recognizer
            )
            records.append(
                {
                    "input_path": input_path,
                    "source_text": source_text,
                    "source_markdown": source_markdown,
                    "meta": meta,
                    "items": redaction_map.items,
                }
            )
        except Exception as exc:
            rows.append(
                {
                    "source": input_path.name,
                    "status": "failed",
                    "error": localize(str(exc)),
                    "outputs": [],
                    "entities": 0,
                    "used_ocr": False,
                }
            )
        if progress_callback:
            progress_callback(processed=len(records) + len(rows), items=rows)

    shared_items = _build_shared_mapping_items(records)
    shared_tokens = {
        (item.entity_type, item.original_text): item.redacted_text
        for item in shared_items
    }

    for offset, record in enumerate(records, start=1):
        if should_cancel and should_cancel():
            cancelled = True
            break
        input_path = record["input_path"]
        if progress_callback:
            progress_callback(
                current=localize(f"导出：{input_path.name}"),
                current_index=len(rows) + offset,
            )
        try:
            mapping = RedactionMap(source_file=input_path.name, items=[replace(item, redacted_text=shared_tokens.get((item.entity_type, item.original_text), item.redacted_text)) for item in record["items"]])
            configure_output_policy(mapping, options.output_policy)
            output_text = render_text(record["source_text"], mapping.items, "placeholder")
            md_text = _redact_markdown_with_shared_tokens(
                record.get("source_markdown"), mapping.items, shared_tokens
            )
            row = _write_batch_outputs(
                input_path=input_path,
                output_dir=output_dir,
                options=options,
                output_text=output_text,
                md_text=md_text,
                label="redacted" if config.is_global_region() else "脱敏",
                redaction_map=None,
                meta=record["meta"],
            )
            row["entities"] = len(record["items"])
        except Exception as exc:
            row = {
                "source": input_path.name,
                "status": "failed",
                "error": localize(str(exc)),
                "outputs": [],
                "entities": 0,
                "used_ocr": bool(record.get("meta", {}).get("pages_using_ocr")),
            }
        rows.append(row)
        if progress_callback:
            progress_callback(processed=len(rows), items=rows)

    shared_map = RedactionMap(source_file="batch", items=shared_items)
    configure_output_policy(shared_map, options.output_policy)
    shared_map_path = output_dir / "batch_mapping.json"
    shared_map_path.write_text(
        json.dumps(shared_map.to_dict(), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    report_path = output_dir / "batch_report.md"
    report_path.write_text(_build_batch_report(input_dir, output_dir, options, rows), encoding="utf-8")

    success_count = sum(1 for row in rows if row["status"] == "ok")
    failed_count = len(rows) - success_count
    return {
        "output_dir": str(output_dir),
        "total": len(files),
        "processed": len(rows),
        "success": success_count,
        "failed": failed_count,
        "current_index": 0,
        "cancelled": cancelled,
        "items": rows,
        "report": report_path.name,
        "shared_mapping": shared_map_path.name,
    }


def _detect_batch_redaction_map(
    source_text: str,
    source_file: str,
    recognizer: ConfiguredNERRecognizer | None,
) -> RedactionMap:
    if recognizer is not None:
        items = detect_entities(source_text)
        items.extend(recognizer.detect(source_text))
        _, redaction_map = redact_text_with_items(
            source_text, items, source_file=source_file, pure_model=True
        )
        return redaction_map
    _, redaction_map = redact_text(source_text, source_file=source_file)
    return redaction_map


def _build_shared_mapping_items(records: list[dict[str, Any]]) -> list[EntityItem]:
    first_seen: dict[tuple[str, str], EntityItem] = {}
    for record in records:
        for item in record["items"]:
            key = (item.entity_type, item.original_text)
            current = first_seen.get(key)
            if current is None or item.confidence > current.confidence:
                first_seen[key] = item

    shared_items: list[EntityItem] = []
    lexicon = get_lexicon()
    for item in first_seen.values():
        token_type = (
            "ORGANIZATION"
            if item.entity_type in {"ORGANIZATION", "ORGANIZATION_ABBR"}
            else item.entity_type
        )
        shared_items.append(
            replace(
                item,
                id=f"{item.entity_type}_{len(shared_items) + 1:04d}",
                redacted_text=lexicon.assign(token_type, item.original_text),
                start=0,
                end=len(item.original_text),
            )
        )
    originals_by_token: dict[str, set[str]] = {}
    for item in shared_items:
        originals_by_token.setdefault(item.redacted_text, set()).add(item.original_text)
    if any(len(originals) != 1 for originals in originals_by_token.values()):
        raise RuntimeError("共享批处理占位符发生冲突，已中止导出以避免生成不可还原文件。")
    lexicon.remember_items(shared_items)
    return shared_items


def _replace_with_shared_tokens(
    text: str,
    items: list[EntityItem],
    shared_tokens: dict[tuple[str, str], str],
) -> str:
    mapped = [replace(item, redacted_text=shared_tokens.get((item.entity_type, item.original_text), item.redacted_text)) for item in items]
    return render_text(text, mapped, "placeholder")


def _process_batch_file(
    input_path: Path,
    output_dir: Path,
    options: BatchOptions,
    recognizer: ConfiguredNERRecognizer | None,
) -> dict[str, Any]:
    source_text, meta = _extract_batch_text(input_path, options)
    source_markdown = _extract_batch_markdown(input_path, options, source_text)
    output_text = source_text
    redaction_map: RedactionMap | None = None

    if options.redact:
        if recognizer is not None:
            items = detect_entities(source_text)
            items.extend(recognizer.detect(source_text))
            output_text, redaction_map = redact_text_with_items(
                source_text, items, source_file=input_path.name, pure_model=True
            )
        else:
            output_text, redaction_map = redact_text(source_text, source_file=input_path.name)

    if redaction_map is not None:
        configure_output_policy(redaction_map, options.output_policy)
        output_text = render_text(source_text, redaction_map.items, "placeholder")
    if config.is_global_region():
        label = "redacted" if options.redact else "text"
    else:
        label = "脱敏" if options.redact else "转写"
    return _write_batch_outputs(
        input_path=input_path,
        output_dir=output_dir,
        options=options,
        output_text=output_text,
        md_text=_build_batch_markdown_output(
            options=options,
            source_markdown=source_markdown,
            output_text=output_text,
            redaction_map=redaction_map,
        ),
        label=label,
        redaction_map=redaction_map,
        meta=meta,
    )


def _write_batch_outputs(
    *,
    input_path: Path,
    output_dir: Path,
    options: BatchOptions,
    output_text: str,
    md_text: str | None,
    label: str,
    redaction_map: RedactionMap | None,
    meta: dict[str, Any],
) -> dict[str, Any]:
    outputs: list[str] = []
    suffix = "_redacted.txt" if config.is_global_region() else "_脱敏.txt"
    output_stem = safe_output_name(input_path.name, "placeholder", ".txt", options.output_policy).removesuffix(suffix)
    if options.output_md:
        md_path = _unique_path(output_dir / f"{output_stem}_{label}.md")
        md_path.write_text(md_text if md_text is not None else output_text, encoding="utf-8")
        outputs.append(md_path.name)
    if options.output_docx:
        docx_path = _unique_path(output_dir / f"{output_stem}_{label}.docx")
        export_text_to_docx(output_text, docx_path)
        outputs.append(docx_path.name)
    if redaction_map is not None:
        map_suffix = "_mapping.json" if config.is_global_region() else "_映射.json"
        map_path = _unique_path(output_dir / f"{output_stem}{map_suffix}")
        map_path.write_text(
            json.dumps(redaction_map.to_dict(), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        outputs.append(map_path.name)

    return {
        "source": input_path.name,
        "status": "ok",
        "error": "",
        "outputs": outputs,
        "entities": redaction_map.statistics["total"] if redaction_map else 0,
        "used_ocr": bool(meta.get("pages_using_ocr")),
        "pdf_meta": meta if input_path.suffix.lower() == ".pdf" else None,
    }


def _extract_batch_text(input_path: Path, options: BatchOptions) -> tuple[str, dict[str, Any]]:
    suffix = input_path.suffix.lower()
    if suffix == ".pdf":
        return extract_pdf_text(
            input_path,
            enable_ocr=options.enable_ocr,
            min_chars_per_page=options.min_chars_per_page,
        )
    if suffix in {".doc", ".docx"}:
        if suffix == ".doc":
            with tempfile.TemporaryDirectory() as tmp_dir:
                docx_path = _ensure_docx_input(input_path, Path(tmp_dir))
                return extract_docx_text(docx_path), {}
        return extract_docx_text(input_path), {}
    if suffix in {".xls", ".xlsx"}:
        if suffix == ".xls":
            with tempfile.TemporaryDirectory() as tmp_dir:
                xlsx_path = _ensure_xlsx_input(input_path, Path(tmp_dir))
                return extract_xlsx_text(xlsx_path), {}
        return extract_xlsx_text(input_path), {}
    if suffix in {".txt", ".md"}:
        return input_path.read_text(encoding="utf-8"), {}
    raise ValueError(f"暂不支持的文件类型：{suffix}")


def _extract_batch_markdown(
    input_path: Path, options: BatchOptions, source_text: str
) -> str | None:
    if not options.output_md:
        return None
    suffix = input_path.suffix.lower()
    if suffix in {".doc", ".docx"}:
        if suffix == ".doc":
            with tempfile.TemporaryDirectory() as tmp_dir:
                docx_path = _ensure_docx_input(input_path, Path(tmp_dir))
                return extract_docx_markdown(docx_path)
        return extract_docx_markdown(input_path)
    if suffix in {".xls", ".xlsx"}:
        if suffix == ".xls":
            with tempfile.TemporaryDirectory() as tmp_dir:
                xlsx_path = _ensure_xlsx_input(input_path, Path(tmp_dir))
                return extract_xlsx_markdown(xlsx_path)
        return extract_xlsx_markdown(input_path)
    if suffix == ".pdf":
        return extract_pdf_markdown(
            input_path,
            enable_ocr=options.enable_ocr,
            min_chars_per_page=options.min_chars_per_page,
        )
    if suffix in {".txt", ".md"}:
        return source_text
    return None


def _build_batch_markdown_output(
    *,
    options: BatchOptions,
    source_markdown: str | None,
    output_text: str,
    redaction_map: RedactionMap | None,
) -> str | None:
    if not options.output_md:
        return None
    if source_markdown is None:
        return output_text
    if not options.redact:
        return source_markdown
    if redaction_map is None:
        return output_text
    return _replace_markdown_items(source_markdown, redaction_map.items)


def _redact_markdown_with_shared_tokens(
    source_markdown: str | None,
    items: list[EntityItem],
    shared_tokens: dict[tuple[str, str], str],
) -> str | None:
    if source_markdown is None:
        return None
    return _replace_markdown_items(source_markdown, items, shared_tokens)


def _replace_markdown_items(
    markdown: str,
    items: list[EntityItem],
    shared_tokens: dict[tuple[str, str], str] | None = None,
) -> str:
    replacements: dict[str, str] = {}
    for item in items:
        token = replacement_for(item, "placeholder")
        if shared_tokens is not None:
            token = replacement_for(replace(item, redacted_text=shared_tokens.get((item.entity_type, item.original_text), item.redacted_text)), "placeholder")
        replacements.setdefault(item.original_text, token)

    result = markdown
    for original, token in sorted(
        replacements.items(), key=lambda value: len(value[0]), reverse=True
    ):
        if original:
            result = result.replace(original, token)
    return result


def _unique_path(path: Path) -> Path:
    if not path.exists():
        return path
    counter = 2
    while True:
        candidate = path.with_name(f"{path.stem}-{counter}{path.suffix}")
        if not candidate.exists():
            return candidate
        counter += 1


def _build_batch_report(
    input_dir: Path,
    output_dir: Path,
    options: BatchOptions,
    rows: list[dict[str, Any]],
) -> str:
    generated_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    if config.is_global_region():
        body = "\n".join(
            "| {source} | {status} | {entities} | {ocr} | {outputs} | {error} |".format(
                source=_escape_md_cell(row["source"]),
                status="OK" if row["status"] == "ok" else "Failed",
                entities=row.get("entities", 0),
                ocr="Yes" if row.get("used_ocr") else "No",
                outputs=_escape_md_cell(", ".join(row.get("outputs") or [])),
                error=_escape_md_cell(row.get("error") or ""),
            )
            for row in rows
        )
        return f"""# Batch report

## Summary

- Input folder: {input_dir}
- Output folder: {output_dir}
- Generated: {generated_at}
- Mode: {"Redact and export" if options.redact else "Text only"}
- MD output: {"Yes" if options.output_md else "No"}
- DOCX output: {"Yes" if options.output_docx else "No"}
- PDF OCR fallback: {"Yes" if options.enable_ocr else "No"}
- NER detection: {"Yes" if options.enable_raner else "No"}
- Placeholders: {"Shared across the batch" if options.redact and options.shared_mapping else "Separate for each file"}

## Files

| Original | Status | Redactions | OCR used | Output files | Error |
| --- | --- | ---: | --- | --- | --- |
{body or "| - | - | - | - | - | - |"}
"""
    body = "\n".join(
        "| {source} | {status} | {entities} | {ocr} | {outputs} | {error} |".format(
            source=_escape_md_cell(row["source"]),
            status="成功" if row["status"] == "ok" else "失败",
            entities=row.get("entities", 0),
            ocr="是" if row.get("used_ocr") else "否",
            outputs=_escape_md_cell(", ".join(row.get("outputs") or [])),
            error=_escape_md_cell(row.get("error") or ""),
        )
        for row in rows
    )
    return f"""# 批量处理报告

## 基本信息

- 输入文件夹：{input_dir}
- 输出文件夹：{output_dir}
- 生成时间：{generated_at}
- 处理模式：{"脱敏导出" if options.redact else "只转文字"}
- 输出 MD：{"是" if options.output_md else "否"}
- 输出 DOCX：{"是" if options.output_docx else "否"}
- PDF OCR 兜底：{"是" if options.enable_ocr else "否"}
- RaNER 候选识别：{"是" if options.enable_raner else "否"}
- 字段模式：{"全批次统一字段" if options.redact and options.shared_mapping else "每个文件单独字段"}

## 文件明细

| 源文件 | 状态 | 脱敏项 | 使用 OCR | 输出文件 | 错误 |
| --- | --- | ---: | --- | --- | --- |
{body or "| - | - | - | - | - | - |"}
"""


def _escape_md_cell(value: str) -> str:
    return str(value).replace("|", "\\|").replace("\n", "<br>")


def _ensure_docx_input(input_path: Path, work_dir: Path) -> Path:
    from ..formats.office.office_convert import convert_office
    if input_path.suffix.lower() not in WORD_SUFFIXES:
        raise ValueError("不支持的文字文档格式")
    return convert_office(input_path, work_dir / "converted", "docx")


def _ensure_xlsx_input(input_path: Path, work_dir: Path) -> Path:
    from ..formats.office.office_convert import convert_office
    if input_path.suffix.lower() not in EXCEL_SUFFIXES:
        raise ValueError("不支持的表格格式")
    return convert_office(input_path, work_dir / "converted", "xlsx")
