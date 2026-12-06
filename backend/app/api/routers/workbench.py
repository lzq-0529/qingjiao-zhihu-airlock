from __future__ import annotations

import asyncio
import base64
import subprocess
from contextlib import contextmanager
from copy import deepcopy
from pathlib import Path
from typing import Any, Iterator

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.exc import InvalidRequestError
from sqlalchemy.orm import Session

from ...services import document_service as docs
from ...services.pending_document_saves import lock_document, require_saved
from ...services import engine
from ...services import jobs
from ...services.jobs import JobFailed
from ...core import config
from ...core.audit import record
from ...core.db import get_db
from ...core.heavy import heavy_task_gate
from ..deps import scoped_user, user_lexicon_scope
from ...core.guest import is_guest, member_user, register_required
from ...core.job_cancel import ClientCancelled, raise_if_cancelled, reset_cancel_probe, set_cancel_probe
from ...core.job_progress import report_progress
from ...ocr.handwriting import extract_handwriting_by_template, load_handwriting_templates
from ...domain.lexicon import bind_lexicon, get_lexicon, reset_lexicon, token_style_scope
from ...core.orm import Document, User
from ...services.batch import (
    BatchOptions,
    cancel_batch_job,
    get_batch_job,
    run_batch_process,
    start_batch_job,
)

router = APIRouter(tags=["workbench"])


@contextmanager
def _heavy_task_gate(timeout: float = 180.0) -> Iterator[None]:
    with heavy_task_gate(timeout):
        yield


@contextmanager
def _client_cancel(request: Request) -> Iterator[None]:
    """Drop the job when the browser closes, so a timed-out tab cannot keep the CPU."""

    def probe() -> bool:
        try:
            from anyio.from_thread import run

            return bool(run(request.is_disconnected))
        except Exception:
            return False

    token = set_cancel_probe(probe)
    try:
        yield
    except ClientCancelled:
        raise HTTPException(status_code=499, detail="客户端已断开，已停止处理")
    finally:
        reset_cancel_probe(token)


@router.get("/api/parse/status")
def parse_engine_status():
    from ...ocr.parse_settings import parse_status

    return parse_status()


def _map_revision(redaction_map: object) -> int:
    if not isinstance(redaction_map, dict):
        return -1
    try:
        return max(0, int(redaction_map.get("review_revision") or 0))
    except (TypeError, ValueError):
        return 0


def _select_previous_map(server_map: object, client_map: object) -> dict[str, Any]:
    """Prefer persisted review state unless the client has a newer revision."""
    server = server_map if isinstance(server_map, dict) else {}
    client = client_map if isinstance(client_map, dict) else {}
    if not server:
        return client
    if not client:
        return server
    return client if _map_revision(client) > _map_revision(server) else server


def _redact_text_with_map(source: str, redaction_map: dict[str, Any]) -> str:
    from ...domain.redaction_mode import render_text

    mapping = engine.RedactionMap.from_dict(redaction_map)
    return render_text(source, mapping.items, mapping.redaction_mode)


def _apply_type_locks(payload: dict[str, Any], previous: dict[str, Any], workspace: dict[str, Any]) -> None:
    from ...recognition.redactor import DEFAULT_ENTITY_TYPES
    from ...domain.review_state import source_digest

    raw_locked = previous.get("locked_types")
    if raw_locked is not None and not isinstance(raw_locked, (list, tuple, set)):
        raise ValueError("锁定字段类型格式无效")
    if isinstance(raw_locked, (list, tuple, set)) and any(not isinstance(t, str) for t in raw_locked):
        raise ValueError("锁定字段类型格式无效")
    locked = {str(t) for t in (raw_locked or []) if t}
    if not locked:
        return
    source = str(payload.get("text", workspace.get("sourceText", "")) or "")
    if previous.get("source_digest") not in (None, source_digest(source)):
        return
    requested = payload.get("entity_types", DEFAULT_ENTITY_TYPES)
    requested = requested if isinstance(requested, (list, tuple, set)) else DEFAULT_ENTITY_TYPES
    remaining = [entity_type for entity_type in requested if isinstance(entity_type, str) and entity_type not in locked]
    payload["entity_types"] = remaining
    if not remaining:
        payload["enable_raner"] = False


def _open_session() -> Session:
    from ...core import db as db_mod

    if db_mod.SessionLocal is None:
        db_mod.init_db()
    assert db_mod.SessionLocal is not None
    return db_mod.SessionLocal()


def _require_user(db: Session, user_id: str) -> User:
    user = db.get(User, user_id)
    if user is None or user.disabled:
        raise HTTPException(status_code=401, detail="请先登录")
    return user


def _bind_user_memory(db: Session, user_id: str):
    """Load the account lexicon and redaction config, then the caller closes ``db``."""
    from ...domain.redaction_config import bind_user_redaction_config
    from ...domain.user_lexicon import lexicon_for

    config_cm = bind_user_redaction_config(db, user_id)
    config_cm.__enter__()
    lexicon = lexicon_for(db, user_id, write_through=False)
    return lexicon, config_cm


def _release_user_memory(token, config_cm) -> None:
    if token is not None:
        try:
            reset_lexicon(token)
        except ValueError:
            from ..deps import reset_lexicon_soft

            reset_lexicon_soft()
    if config_cm is not None:
        config_cm.__exit__(None, None, None)


async def _await_job(request: Request, db: Session, user: User, kind: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Enqueue and wait. The wait yields, so other requests keep moving."""
    db.commit()
    created = jobs.enqueue(user.id, kind, payload, public=False)
    return jobs.unwrap(await jobs.wait(created["job_id"], user.id, request))


def execute_background_job(user_id: str, kind: str, payload: dict[str, Any]) -> dict[str, Any]:
    from ...formats.office.office_preview_pdf import background_conversions
    with background_conversions():
        return _execute_background_job(user_id, kind, payload)


def _execute_background_job(user_id: str, kind: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Run one job. The caller is a worker thread, never the request thread."""
    if kind == "reproject":
        return _run_reproject_job(user_id, dict(payload or {}))
    if kind in {
        "export-redacted-pdf",
        "export-redacted-docx",
        "export-redacted-xlsx",
        "export-redacted-pptx",
    }:
        return _run_export_job(user_id, kind, dict(payload or {}))
    return _run_recognition_job(user_id, kind, dict(payload or {}))


def _attach_stored_file(db: Session, user: User, kind: str, payload: dict[str, Any]) -> dict[str, Any]:
    if kind in {"redact-pdf", "redact-image", "export-redacted-pdf"}:
        return _with_stored_pdf(db, user, payload)
    if kind in {
        "redact-xlsx",
        "redact-docx",
        "redact-pptx",
        "export-redacted-docx",
        "export-redacted-xlsx",
        "export-redacted-pptx",
    }:
        return _with_stored_original(db, user, payload)
    return payload


def _prepare_recognition(db: Session, user: User, payload: dict[str, Any]) -> dict[str, Any]:
    document_id = str(payload.get("document_id") or "").strip()
    reset_review = bool(payload.get("reset_review"))
    raw_existing_map = payload.get("existing_map")
    if raw_existing_map is not None and not isinstance(raw_existing_map, dict):
        raise ValueError("existing_map 格式无效")
    previous = raw_existing_map if isinstance(raw_existing_map, dict) else {}
    if previous:
        engine.RedactionMap.from_dict(previous)
    workspace: dict[str, Any] = {}
    if document_id:
        doc = docs.owned_document(db, user.id, document_id)
        workspace = docs.to_workbench(doc, with_blobs=False, views=())
        previous = _select_previous_map(docs.stored_redaction_map(doc), previous)
    if reset_review:
        previous = {
            "review_revision": _map_revision(previous) + 1,
            "source_digest": previous.get("source_digest"),
            "source_binary_digest": previous.get("source_binary_digest"),
        }
    capture_snapshot = bool(payload.get("capture_recognition_snapshot"))
    raw_et = payload.get("entity_types")
    if raw_et is not None and not isinstance(raw_et, (list, tuple, set, str)):
        raise ValueError("字段类型列表格式无效")
    if isinstance(raw_et, (list, tuple, set)) and any(not isinstance(x, str) for x in raw_et):
        raise ValueError("字段类型列表格式无效")
    raw_er = payload.get("extra_rule_ids")
    if raw_er is not None and not isinstance(raw_er, (list, tuple, set, str)):
        raise ValueError("扩展规则列表格式无效")
    if isinstance(raw_er, (list, tuple, set)) and any(not isinstance(x, str) for x in raw_er):
        raise ValueError("扩展规则列表格式无效")
    selected_entity_types = [raw_et] if isinstance(raw_et, str) else list(raw_et or [])
    selected_extra_rule_ids = [raw_er] if isinstance(raw_er, str) else list(raw_er or [])
    requested_enable_raner = bool(payload.get("enable_raner", True))
    requested_enable_ocr = bool(payload.get("enable_ocr", True))
    requested_mode = str(payload.get("redaction_mode") or "placeholder")
    config_signature = ""
    if capture_snapshot:
        from ...domain.recognition_snapshot import current_config_signature
        from ...domain.redaction_config import custom_type_codes

        snapshot_types = list(
            dict.fromkeys(
                [
                    *(payload.get("snapshot_entity_types") or selected_entity_types),
                    *custom_type_codes(),
                ]
            )
        )
        payload["entity_types"] = snapshot_types
        payload["snapshot_entity_types"] = snapshot_types
        payload["extra_rule_ids"] = list(
            payload.get("snapshot_extra_rule_ids") or selected_extra_rule_ids
        )
        config_signature = current_config_signature(db, user.id)
    _apply_type_locks(payload, previous, workspace)
    return {
        "previous": previous,
        "source_text": str(workspace.get("sourceText") or ""),
        "capture_snapshot": capture_snapshot,
        "selected_entity_types": selected_entity_types,
        "selected_extra_rule_ids": selected_extra_rule_ids,
        "requested_enable_raner": requested_enable_raner,
        "requested_enable_ocr": requested_enable_ocr,
        "requested_mode": requested_mode,
        "config_signature": config_signature,
        "reset_review": reset_review,
    }


def _migrate_word_table_review(payload: dict, prepared: dict, result: dict) -> None:
    """Migrate only the exact previous text layout of these Word bytes."""
    from ...domain.review_state import source_digest

    previous = prepared["previous"]
    old_digest = previous.get("source_digest")
    if not old_digest or prepared["reset_review"]:
        return
    source = result["source_text"]
    current_digest = source_digest(source)
    if old_digest == current_digest:
        return
    legacy = engine.legacy_docx_review_text(payload)
    if source.startswith(legacy) and source_digest(legacy) == old_digest:
        prepared["previous"] = {**previous, "source_digest": current_digest}
        result["_legacy_word_review_digest"] = old_digest


def _reconcile_recognition(payload: dict[str, Any], prepared: dict[str, Any], result: dict[str, Any], lexicon) -> list:
    reserved: list = []
    if "redaction_map" not in result:
        return reserved
    from ...domain.recognition_snapshot import build_snapshot, project_snapshot
    from ...domain.review_state import reconcile

    previous = prepared["previous"]
    source = str(result.get("source_text", payload.get("text", prepared.get("source_text", ""))) or "")
    detected_map = deepcopy(result["redaction_map"])
    result["redaction_map"] = reconcile(source, detected_map, previous)
    if prepared["capture_snapshot"]:
        snapshot = build_snapshot(
            source_text=source,
            detected_map=detected_map,
            reviewed_map=result["redaction_map"],
            hints=result.get("redaction_hints") or [],
            entity_types=list(payload.get("snapshot_entity_types") or payload.get("entity_types") or []),
            extra_rule_ids=list(payload.get("snapshot_extra_rule_ids") or payload.get("extra_rule_ids") or []),
            enable_raner=prepared["requested_enable_raner"],
            enable_ocr=prepared["requested_enable_ocr"],
            recognizers=result.get("recognizers"),
            pdf_meta=result.get("pdf_meta"),
            config_signature=prepared["config_signature"],
        )
        redacted_text, projected_map, snapshot = project_snapshot(
            snapshot,
            source_text=source,
            current_map=previous,
            entity_types=prepared["selected_entity_types"],
            extra_rule_ids=prepared["selected_extra_rule_ids"],
            redaction_mode=prepared["requested_mode"],
            seal_region_enabled=payload.get("seal_region_enabled"),
            signature_region_enabled=payload.get("signature_region_enabled"),
            qrcode_region_enabled=payload.get("qrcode_region_enabled"),
            logo_region_enabled=payload.get("logo_region_enabled"),
            reset_review=prepared["reset_review"],
        )
        result["redacted_text"] = redacted_text
        result["redaction_map"] = projected_map
        result["_recognition_snapshot"] = snapshot
        result["recognition_snapshot_cached"] = True
    elif "redaction_mode" in payload:
        requested_mode = prepared["requested_mode"]
        result["redaction_map"] = {
            **result["redaction_map"],
            "redaction_mode": "placeholder" if requested_mode == "word_placeholder" else requested_mode,
        }
    redaction_map = engine.RedactionMap.from_dict(result["redaction_map"])
    from ...domain.strategies import configure_output_policy
    from ...domain.redaction_mode import render_text
    tokens_repaired = lexicon.reconcile_item_tokens(redaction_map.items) if lexicon is not None else False
    if tokens_repaired:
        redaction_map.review_revision = max(int(redaction_map.review_revision or 0) + 1, 1)
    configure_output_policy(redaction_map, payload.get("output_policy", redaction_map.output_policy))
    result["redaction_map"] = redaction_map.to_dict()
    result["redacted_text"] = render_text(source, redaction_map.items, redaction_map.redaction_mode)
    reserved = lexicon.check_items(redaction_map.items)
    deferred = bool(result.pop("_export_deferred", False))
    if payload.get("file_base64"):
        kind = docs.file_kind(str(payload.get("filename") or ""))
        exporter = {
            "docx": engine.export_redacted_docx_payload,
            "xlsx": engine.export_redacted_xlsx_payload,
            "pdf": engine.export_redacted_pdf_payload,
            "pptx": lambda item: engine.pptx_payload(item, "export"),
        }.get(kind)
        reviewed_map = result["redaction_map"]
        map_changed = (
            tokens_repaired
            or reviewed_map.get("items") != detected_map.get("items")
            or reviewed_map.get("regions") != detected_map.get("regions")
            or reviewed_map.get("redaction_mode") != detected_map.get("redaction_mode")
        )
        should_export = deferred or (
            map_changed
            and (
                tokens_repaired
                or prepared["capture_snapshot"]
                or previous.get("items")
                or previous.get("exclusions")
            )
        )
        if exporter and should_export:
            export_payload = {k: v for k, v in payload.items() if k != "_defer_export"}
            export_payload.update(
                {
                    "source_text": source,
                    "pdf_meta": result.get("pdf_meta") or payload.get("pdf_meta"),
                    "redaction_map": reviewed_map,
                }
            )
            if kind == "docx" and len(source) > 500_000:
                export_payload["_skip_highlights"] = True
            pre_export_redacted_text = result.get("redacted_text")
            try:
                raise_if_cancelled()
                exported = exporter(export_payload)
                result.update(exported)
                if deferred and not map_changed and pre_export_redacted_text is not None:
                    result["redacted_text"] = pre_export_redacted_text
                if kind == "pdf":
                    exported_map = exported.get("redaction_map")
                    pdf_layout = exported_map.get("pdf_layout") if isinstance(exported_map, dict) else {}
                    reviewed_map = {**reviewed_map, "pdf_layout": pdf_layout or {}}
                    snapshot = result.get("_recognition_snapshot")
                    if isinstance(snapshot, dict) and isinstance(pdf_layout, dict) and pdf_layout:
                        for section in ("candidates", "review"):
                            sec_map = snapshot.get(section)
                            if isinstance(sec_map, dict):
                                existing_layout = sec_map.get("pdf_layout")
                                sec_map["pdf_layout"] = {
                                    **(existing_layout if isinstance(existing_layout, dict) else {}),
                                    **pdf_layout,
                                }
            except ClientCancelled:
                raise
            except Exception as exc:
                if kind != "pdf":
                    raise
                result.update(
                    {
                        "file_base64": "",
                        "redacted_preview_pdf_base64": "",
                        "redacted_preview_pdf_error": str(exc),
                        "pdf_apply": {},
                    }
                )
                reviewed_map = {**reviewed_map, "pdf_layout": {}}
            result["redaction_map"] = reviewed_map
    elif not prepared["capture_snapshot"]:
        result["redacted_text"] = _redact_text_with_map(source, result["redaction_map"])
    return reserved


def _persist_result(user_id: str, payload: dict[str, Any], result: dict[str, Any], lexicon, reserved: list, *, downloading=False) -> dict[str, Any]:
    """Write the finished result. A missing document becomes a job error, not a 500."""
    report_progress("saving", 0, 0, "正在保存脱敏结果…")
    raise_if_cancelled()
    db = _open_session()
    try:
        user = _require_user(db, user_id)
        if lexicon is not None:
            lexicon.db = db
            lexicon.persist_items(reserved)
        raise_if_cancelled()
        if downloading and payload.get("document_id"):
            document_id = str(payload["document_id"])
            lock_document(db, user_id, document_id)
            require_saved(db, user_id, [document_id])
        result = _maybe_persist(db, user, payload, result)
        result.pop("_recognition_snapshot", None)
        if (
            result.get("redacted_preview_pdf_base64")
            and result.get("redacted_preview_pdf_base64") == result.get("file_base64")
        ):
            result.pop("redacted_preview_pdf_base64", None)
        raise_if_cancelled()
        db.commit()
        return result
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def _run_recognition_job(user_id: str, kind: str, payload: dict[str, Any]) -> dict[str, Any]:
    compute = {
        "redact-text": engine.redact_text_payload,
        "redact-xlsx": engine.redact_xlsx_payload,
        "redact-pdf": engine.redact_pdf_payload,
        "redact-image": engine.redact_pdf_payload,
        "redact-docx": engine.redact_docx_payload,
        "redact-pptx": lambda item: engine.pptx_payload(item, "redact"),
    }[kind]
    db = _open_session()
    lexicon = None
    config_cm = None
    try:
        user = _require_user(db, user_id)
        payload = _attach_stored_file(db, user, kind, payload)
        prepared = _prepare_recognition(db, user, payload)
        lexicon, config_cm = _bind_user_memory(db, user_id)
        db.commit()
    finally:
        db.close()
    token = bind_lexicon(lexicon)
    try:
        with token_style_scope(payload.get("placeholder_style")):
            file_kind = docs.file_kind(str(payload.get("filename") or ""))
            defer_export = (
                bool(payload.get("file_base64"))
                and kind in {"redact-docx", "redact-xlsx", "redact-pdf", "redact-pptx"}
                and file_kind == kind.removeprefix("redact-")
                and (
                    prepared["capture_snapshot"]
                    or bool(prepared["previous"].get("items"))
                    or bool(prepared["previous"].get("exclusions"))
                )
            )
            result = compute({**payload, "_defer_export": True} if defer_export else payload)
            report_progress("reconcile", 0, 0, "正在校验并整理脱敏结果…")
            if kind == "redact-docx":
                _migrate_word_table_review(payload, prepared, result)
            reserved = _reconcile_recognition(payload, prepared, result, lexicon)
        return _persist_result(user_id, payload, result, lexicon, reserved)
    finally:
        _release_user_memory(token, config_cm)


def _run_export_job(user_id: str, kind: str, payload: dict[str, Any]) -> dict[str, Any]:
    compute = {
        "export-redacted-pdf": engine.export_redacted_pdf_payload,
        "export-redacted-docx": engine.export_redacted_docx_payload,
        "export-redacted-xlsx": engine.export_redacted_xlsx_payload,
        "export-redacted-pptx": lambda item: engine.pptx_payload(item, "export"),
    }[kind]
    db = _open_session()
    export_lexicon = None
    export_reserved = []
    repaired_map = None
    try:
        user = _require_user(db, user_id)
        if not payload.get("preview") and payload.get("document_id"):
            require_saved(db, user.id, [str(payload["document_id"])])
        payload = _attach_stored_file(db, user, kind, payload)
        raw_map = payload.get("redaction_map")
        if isinstance(raw_map, dict) and raw_map.get("items"):
            from ...domain.user_lexicon import lexicon_for
            export_lexicon = lexicon_for(db, user.id, write_through=False)
            export_mapping = engine.RedactionMap.from_dict(raw_map)
            if export_lexicon.reconcile_item_tokens(export_mapping.items):
                export_mapping.review_revision = max(int(export_mapping.review_revision or 0) + 1, 1)
                repaired_map = export_mapping.to_dict()
                payload = {**payload, "redaction_map": repaired_map}
                export_reserved = export_lexicon.check_items(export_mapping.items)
        db.commit()
    finally:
        db.close()
    result = compute(payload)
    if repaired_map is not None:
        result.setdefault("redaction_map", repaired_map)
    return _persist_result(
        user_id,
        payload,
        result,
        export_lexicon if export_reserved else None,
        export_reserved,
        downloading=not payload.get("preview"),
    )


def _run_reproject_job(user_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    from ...domain.recognition_snapshot import (
        current_config_signature,
        incompatibility_reason,
        project_existing_map,
        project_snapshot,
    )

    document_id = str(payload.get("document_id") or "").strip()
    if not document_id:
        raise HTTPException(status_code=400, detail="缺少文件编号")
    entity_types = _string_list(payload.get("entity_types"), limit=200)
    extra_rule_ids = _string_list(payload.get("extra_rule_ids"), limit=500)
    db = _open_session()
    lexicon = None
    config_cm = None
    try:
        user = _require_user(db, user_id)
        doc = docs.owned_document(db, user.id, document_id)
        workspace = docs.to_workbench(doc, with_blobs=False, views=())
        source = str(workspace.get("sourceText") or doc.source_text or "")
        requested_source = payload.get("source_text")
        if requested_source is not None and str(requested_source) != source:
            raise HTTPException(status_code=409, detail="原文修改尚未完成识别，请重新识别一次。")
        snapshot = docs.stored_recognition_snapshot(doc)
        signature = current_config_signature(db, user.id)
        reason = incompatibility_reason(
            snapshot,
            source_text=source,
            entity_types=entity_types,
            extra_rule_ids=extra_rule_ids,
            enable_raner=bool(payload.get("enable_raner", True)),
            enable_ocr=bool(payload.get("enable_ocr", True)),
            config_signature=signature,
        )
        current_map = docs.stored_redaction_map(doc)
        source_file = workspace.get("sourceFile")
        hints = (snapshot.get("hints") if isinstance(snapshot, dict) else workspace.get("hints")) or []
        lexicon, config_cm = _bind_user_memory(db, user_id)
        db.commit()
    finally:
        db.close()
    token = bind_lexicon(lexicon)
    try:
        with token_style_scope(payload.get("placeholder_style")):
            recognition_source = "snapshot"
            updated_snapshot = None
            if reason and payload.get("allow_existing_map_reduction"):
                if not current_map:
                    raise HTTPException(status_code=409, detail=reason)
                try:
                    redacted_text, redaction_map = project_existing_map(
                        current_map,
                        source_text=source,
                        entity_types=entity_types,
                        extra_rule_ids=extra_rule_ids,
                        redaction_mode=str(payload.get("redaction_mode") or "placeholder"),
                        seal_region_enabled=payload.get("seal_region_enabled"),
                        signature_region_enabled=payload.get("signature_region_enabled"),
                        qrcode_region_enabled=payload.get("qrcode_region_enabled"),
                        logo_region_enabled=payload.get("logo_region_enabled"),
                    )
                except ValueError as error:
                    raise HTTPException(status_code=409, detail=str(error)) from error
                recognition_source = "existing_map"
            else:
                if reason:
                    raise HTTPException(status_code=409, detail=reason)
                assert snapshot is not None
                redacted_text, redaction_map, updated_snapshot = project_snapshot(
                    snapshot,
                    source_text=source,
                    current_map=current_map,
                    entity_types=entity_types,
                    extra_rule_ids=extra_rule_ids,
                    redaction_mode=str(payload.get("redaction_mode") or "placeholder"),
                    seal_region_enabled=payload.get("seal_region_enabled"),
                    signature_region_enabled=payload.get("signature_region_enabled"),
                    qrcode_region_enabled=payload.get("qrcode_region_enabled"),
                    logo_region_enabled=payload.get("logo_region_enabled"),
                    reset_review=bool(payload.get("reset_review")),
                )
            from ...domain.strategies import configure_output_policy
            from ...domain.redaction_mode import render_text
            mapping = engine.RedactionMap.from_dict(redaction_map)
            if lexicon.reconcile_item_tokens(mapping.items):
                mapping.review_revision = max(int(mapping.review_revision or 0) + 1, 1)
            configure_output_policy(mapping, payload.get("output_policy", mapping.output_policy))
            redaction_map = mapping.to_dict()
            redacted_text = render_text(source, mapping.items, mapping.redaction_mode)
            reserved = lexicon.check_items(mapping.items)
        raise_if_cancelled()
        if isinstance(source_file, dict):
            source_file = {**source_file, "redactionMode": str(payload.get("redaction_mode") or "placeholder")}
        workspace_patch = {
            "sourceText": source,
            "redactedText": redacted_text,
            "redactionMap": redaction_map,
            "hints": hints,
            "sourceFile": source_file or {},
        }
        if updated_snapshot is not None:
            workspace_patch["recognitionSnapshot"] = updated_snapshot
        db = _open_session()
        try:
            user = _require_user(db, user_id)
            doc = db.get(Document, document_id)
            if doc is None or doc.user_id != user.id:
                raise JobFailed("文件已删除，无法保存识别结果", code="document_gone", status=404)
            lexicon.db = db
            lexicon.persist_items(reserved)
            raise_if_cancelled()
            docs.apply_workspace(db, doc, workspace_patch)
            raise_if_cancelled()
            db.commit()
            saved_id = doc.id
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()
        return {
            "document_id": saved_id,
            "source_text": source,
            "redacted_text": redacted_text,
            "redaction_map": redaction_map,
            "redaction_hints": hints,
            "recognition_reused": True,
            "recognition_source": recognition_source,
        }
    finally:
        _release_user_memory(token, config_cm)



def _maybe_persist(db: Session, user: User, payload: dict[str, Any], result: dict[str, Any]) -> dict[str, Any]:
    legacy_word_digest = result.pop("_legacy_word_review_digest", None)
    artifact_revision = int((result.get("redaction_map") or {}).get("review_revision") or 0)
    document_id = str(payload.get("document_id") or "").strip()
    if not document_id:
        return result
    doc = db.get(Document, document_id)
    if doc is None or doc.user_id != user.id:
        raise JobFailed("文件已删除，无法保存识别结果", code="document_gone", status=404)
    # Recognition can outlive the document row. A missing row is a job error,
    # not an InvalidRequestError after the client has already gone.
    try:
        db.refresh(doc)
    except (InvalidRequestError, Exception) as exc:
        if isinstance(exc, InvalidRequestError) or type(exc).__name__ in {
            "ObjectDeletedError",
            "DetachedInstanceError",
        }:
            raise JobFailed("文件已删除，无法保存识别结果", code="document_gone", status=404) from exc
        fresh = db.get(Document, document_id)
        if fresh is None or fresh.user_id != user.id:
            raise JobFailed("文件已删除，无法保存识别结果", code="document_gone", status=404) from exc
        raise
    workspace = docs.to_workbench(doc, with_blobs=False, views=())
    if (result.get("source_text") or payload.get("text")) is not None and (result.get("source_text") or payload.get("text")):
        workspace["sourceText"] = result.get("source_text") or payload.get("text")
    if "redacted_text" in result:
        workspace["redactedText"] = result["redacted_text"]
    if result.get("redaction_map"):
        persisted_map = workspace.get("redactionMap")
        incoming_map = result["redaction_map"]
        is_reset_review = bool(payload.get("reset_review"))
        if is_reset_review:
            next_rev = max(_map_revision(persisted_map) + 1, _map_revision(incoming_map), 1)
            incoming_map = {**incoming_map, "review_revision": next_rev}
            result["redaction_map"] = incoming_map
            artifact_map = incoming_map
            artifact_revision = next_rev
            if result.get("rendered_map_revision") is not None:
                result["rendered_map_revision"] = next_rev
        if (
            not is_reset_review
            and legacy_word_digest and persisted_map
            and persisted_map.get("source_digest") == legacy_word_digest
            and _map_revision(persisted_map) > _map_revision(incoming_map)
        ):
            raise JobFailed("识别期间已有新的人工复核，请重新识别以合并最新结果。", code="review_changed", status=409)
        same_source_digest = (
            isinstance(persisted_map, dict)
            and persisted_map.get("source_digest")
            and persisted_map.get("source_digest") == incoming_map.get("source_digest")
        )
        persisted_review_is_newer = (
            not is_reset_review
            and same_source_digest
            and _map_revision(persisted_map) > _map_revision(incoming_map)
        )
        latest_map = (
            persisted_map
            if persisted_review_is_newer
            else incoming_map
        )
        incoming_layout = incoming_map.get("pdf_layout")
        if isinstance(incoming_layout, dict):
            active_ids = {
                str(item.get("id") or "")
                for item in latest_map.get("items") or []
                if isinstance(item, dict)
            }
            latest_map = {
                **latest_map,
                "redaction_mode": incoming_map.get("redaction_mode")
                or latest_map.get("redaction_mode")
                or "placeholder",
                "pdf_layout": {
                    item_id: marks
                    for item_id, marks in incoming_layout.items()
                    if item_id in active_ids
                },
            }
        workspace["redactionMap"] = latest_map
        result["redaction_map"] = latest_map
        if persisted_review_is_newer and "redacted_text" in result:
            source = str(
                result.get("source_text")
                or workspace.get("sourceText")
                or doc.source_text
                or ""
            )
            result["redacted_text"] = _redact_text_with_map(source, latest_map)
            workspace["redactedText"] = result["redacted_text"]
        if persisted_review_is_newer and "redaction_hints" in result:
            result["redaction_hints"] = workspace.get("hints") or []
    if "redaction_hints" in result:
        workspace["hints"] = result["redaction_hints"]
    if isinstance(result.get("_recognition_snapshot"), dict):
        workspace["recognitionSnapshot"] = result["_recognition_snapshot"]
    source_file = workspace.get("sourceFile") or {}
    for key in (*docs.BLOB_KEYS, *docs.VIEW_KEYS):
        if not source_file.get(key):
            source_file.pop(key, None)
    if payload.get("redaction_mode"):
        mode = "placeholder" if str(payload["redaction_mode"]) == "word_placeholder" else str(payload["redaction_mode"])
        source_file["redactionMode"] = mode
        if isinstance(workspace.get("redactionMap"), dict):
            workspace["redactionMap"] = {**workspace["redactionMap"], "redaction_mode": mode}
    for incoming, key in [("highlight_original_base64", "highlightOriginalBase64"), ("highlight_redacted_base64", "highlightRedactedBase64")]:
        if incoming in result: source_file[key] = result[incoming]
    if "highlight_version" in result:
        source_file["highlightVersion"] = result["highlight_version"]
    if "file_base64" in result:
        source_file["redactedBase64"] = result.get("file_base64") or ""
        if result.get("file_base64"):
            source_file["redactedName"] = result.get("filename") or source_file.get("redactedName")
            source_file["renderedMapRevision"] = artifact_revision
    if result.get("workbook"):
        source_file["workbook"] = result["workbook"]
    if result.get("redacted_workbook"):
        source_file["redactedWorkbook"] = result["redacted_workbook"]
    if result.get("preview_html"):
        source_file["previewHtml"] = result["preview_html"]
    if result.get("redacted_preview_html"):
        source_file["redactedPreviewHtml"] = result["redacted_preview_html"]
    if result.get("preview_pdf_base64"):
        source_file["previewPdf"] = result["preview_pdf_base64"]
    if result.get("preview_pdf_error"):
        source_file["previewPdfError"] = result["preview_pdf_error"]
    if "redacted_preview_pdf_base64" in result:
        source_file["redactedPreviewPdf"] = result.get("redacted_preview_pdf_base64") or ""
    if "redacted_preview_pdf_error" in result:
        source_file["redactedPreviewPdfError"] = result.get("redacted_preview_pdf_error") or ""
    if (
        source_file.get("type") in {"pdf", "image"}
        and result.get("file_base64")
        and result.get("rendered_map_revision") is not None
    ):
        source_file["renderedMapRevision"] = max(
            0,
            int(result["rendered_map_revision"]),
        )
    if result.get("pdf_meta"):
        source_file["pdfMeta"] = result["pdf_meta"]
    workspace["sourceFile"] = source_file
    docs.apply_workspace(db, doc, workspace, from_renderer=True)
    result["document_id"] = doc.id
    return result


@router.get("/api/health")
def health():
    return {"ok": True, "product": "szzz-redact-desk"}


@router.get("/api/regex-catalog")
def regex_catalog():
    from ...recognition.rules.any_rules import catalog_payload

    return catalog_payload()


@router.post("/api/reproject-redaction")
async def reproject_redaction(
    payload: dict[str, Any],
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(scoped_user),
):
    return await _await_job(request, db, user, "reproject", payload)


def _string_list(raw: object, *, limit: int) -> list[str]:
    if raw is None:
        return []
    if not isinstance(raw, (list, tuple, set)):
        raise HTTPException(status_code=422, detail="字段列表格式无效")
    values = list(
        dict.fromkeys(str(value).strip() for value in raw if str(value).strip())
    )
    if len(values) > limit:
        raise HTTPException(status_code=422, detail="字段列表过长")
    return values


@router.get("/api/lexicon")
def lexicon_status(db: Session = Depends(get_db), user: User = Depends(scoped_user)):
    with user_lexicon_scope(db, user.id):
        return get_lexicon().status()


@router.post("/api/redact-text")
async def redact_text(
    payload: dict[str, Any],
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(scoped_user),
):
    result = await _await_job(request, db, user, "redact-text", payload)
    record(db, user_id=user.id, action="redact", target_type="document", target_id=str(payload.get("document_id") or ""))
    return result


@router.post("/api/restore-text")
def restore_text(payload: dict[str, Any], db: Session = Depends(get_db), user: User = Depends(scoped_user)):
    with user_lexicon_scope(db, user.id):
        payload = docs.bind_restore_payload(db, user, payload)
        result = engine.restore_text_payload(payload)
        db.commit()
    record(db, user_id=user.id, action="restore", target_type="text", target_id=str(payload.get("document_id") or ""))
    return result


@router.post("/api/read-docx")
def read_docx(payload: dict[str, Any], user: User = Depends(scoped_user)):
    return engine.read_docx_payload(payload)


@router.post("/api/read-xlsx")
def read_xlsx(payload: dict[str, Any], user: User = Depends(scoped_user)):
    return engine.read_xlsx_payload(payload)


@router.post("/api/preview-xlsx-pdf")
def preview_xlsx(payload: dict[str, Any], user: User = Depends(scoped_user)):
    return engine.preview_xlsx_pdf_payload(payload)


def _with_stored_original(db: Session, user: User, payload: dict[str, Any]) -> dict[str, Any]:
    """Read a saved document's original bytes from the server's copy when the browser sends only its id."""
    document_id = str(payload.get("document_id") or "").strip()
    if not document_id:
        return payload
    doc = docs.owned_document(db, user.id, document_id)
    if payload.get("file_base64") and docs.file_kind(doc.name) != "docx":
        return payload
    path = docs.stored_original(doc)
    if path is None or not path.is_file():
        if docs.file_kind(doc.name) == "docx":
            raise HTTPException(409, "Word 原件不可用，请重新导入文件。")
        return payload
    return {
        **payload,
        "filename": doc.name if docs.file_kind(doc.name) == "docx" else payload.get("filename") or doc.name,
        "file_base64": base64.b64encode(path.read_bytes()).decode("ascii"),
    }


@router.post("/api/redact-docx")
async def redact_docx(payload: dict[str, Any], request: Request, db: Session = Depends(get_db), user: User = Depends(scoped_user)):
    return await _await_job(request, db, user, "redact-docx", payload)


@router.post("/api/redact-xlsx")
async def redact_xlsx(payload: dict[str, Any], request: Request, db: Session = Depends(get_db), user: User = Depends(scoped_user)):
    result = await _await_job(request, db, user, "redact-xlsx", payload)
    # The workbench draws cell grids from workbook JSON and does not read this HTML.
    if result.get("document_id"):
        result.pop("preview_html", None)
        result.pop("redacted_preview_html", None)
    return result


def _office_pdf_error() -> HTTPException:
    from ...formats.office import office_preview_pdf as office_preview

    if not office_preview.available():
        return HTTPException(501, detail="此操作需要 PDF 页面。当前缺少 LibreOffice 转换器，请将 Office 文档另存为 PDF 后导入。")
    return HTTPException(422, detail="无法生成此 Office 文档的 PDF 页面，请将文档另存为 PDF 后导入。")


def _with_stored_pdf(db: Session, user: User, payload: dict[str, Any]) -> dict[str, Any]:
    """Read a saved PDF (or image OCR PDF / Office preview PDF) from the server's copy when needed."""
    raw_b64 = str(payload.get("file_base64") or "").strip()
    if raw_b64:
        try:
            prefix = base64.b64decode(raw_b64[:32], validate=False)
        except Exception:
            prefix = b""
        if prefix.startswith(b"%PDF"):
            return payload
    document_id = str(payload.get("document_id") or "").strip()
    doc = docs.owned_document(db, user.id, document_id) if document_id else None
    if doc is not None:
        path = docs.stored_pdf_file(doc)
        if path is not None and path.is_file():
            return {**payload, "file_base64": base64.b64encode(path.read_bytes()).decode("ascii")}
    filename = doc.name if doc is not None else str(payload.get("filename") or "")
    is_office = docs.file_kind(filename) in ("docx", "pptx")
    if raw_b64:
        try:
            raw_bytes = base64.b64decode(raw_b64, validate=False)
        except ValueError:
            return payload
        if raw_bytes.startswith(b"PK") or is_office:
            from ...formats.office import office_preview_pdf as office_preview

            try:
                pdf_bytes = office_preview.preview_pdf(raw_bytes, filename or "document.docx")
            except (RuntimeError, subprocess.TimeoutExpired) as exc:
                raise _office_pdf_error() from exc
            return {**payload, "file_base64": base64.b64encode(pdf_bytes).decode("ascii")}
    if is_office:
        raise _office_pdf_error()
    return payload


@router.post("/api/redact-pdf")
async def redact_pdf(payload: dict[str, Any], request: Request, db: Session = Depends(get_db), user: User = Depends(scoped_user)):
    return await _await_job(request, db, user, "redact-pdf", payload)


@router.post("/api/pdf-text-at-region")
def pdf_text_at_region(
    payload: dict[str, Any],
    db: Session = Depends(get_db),
    user: User = Depends(scoped_user),
):
    """Map a user-drawn PDF box to one or more spans in source_text."""
    import tempfile

    from ...formats.pdf.pdf_region_text import text_ranges_at_region

    document_id = str(payload.get("document_id") or "").strip()
    if document_id:
        docs.owned_document(db, user.id, document_id)
    payload = _with_stored_pdf(db, user, payload)
    raw_source = payload.get("source_text")
    if raw_source is not None and not isinstance(raw_source, str):
        raise ValueError("原文格式无效")
    source_text = str(raw_source or "")
    if not source_text:
        raise ValueError("缺少原文，无法把框选映射到字段")
    pdf_meta = payload.get("pdf_meta")
    if pdf_meta is not None and not isinstance(pdf_meta, dict):
        raise ValueError("pdf_meta 格式无效")
    remote_pages = (pdf_meta or {}).get("remote_ocr_pages") or []
    if not isinstance(remote_pages, (list, tuple)):
        raise ValueError("remote_ocr_pages 格式无效")
    raw_bbox = payload.get("bbox")
    if not isinstance(raw_bbox, (list, tuple)):
        raise ValueError("框选区域无效")
    raw_page = payload.get("page")
    if isinstance(raw_page, bool):
        raise ValueError("页码格式无效")
    try:
        page_num = int(raw_page or 0)
    except (TypeError, ValueError) as exc:
        raise ValueError("页码格式无效") from exc
    raw_b64 = payload.get("file_base64")
    if raw_b64 is not None and not isinstance(raw_b64, str):
        raise ValueError("文件内容格式无效")
    try:
        raw = base64.b64decode(str(raw_b64 or ""), validate=False)
    except Exception as exc:
        raise ValueError("文件编码格式无效") from exc
    with tempfile.TemporaryDirectory() as tmp_dir:
        input_path = None
        if raw:
            if len(raw) > 200 * 1024 * 1024:
                raise ValueError("文件超过 200MB")
            input_path = Path(tmp_dir) / "field-pick.pdf"
            input_path.write_bytes(raw)
        ranges = text_ranges_at_region(
            pdf_path=input_path,
            page=page_num,
            bbox=list(raw_bbox),
            source_text=source_text,
            remote_ocr_pages=list(remote_pages),
            coordinate_space=str(payload.get("coordinate_space") or "normalized"),
            start_point=payload.get("start_point"),
            end_point=payload.get("end_point"),
        )
    return {"ranges": ranges, "count": len(ranges)}


@router.post("/api/detect-pdf-regions")
def detect_pdf_regions(
    payload: dict[str, Any],
    db: Session = Depends(get_db),
    user: User = Depends(scoped_user),
):
    import tempfile

    from ...ocr.region_detection import detect_seal_regions

    document_id = str(payload.get("document_id") or "").strip()
    if document_id:
        docs.owned_document(db, user.id, document_id)
    payload = _with_stored_pdf(db, user, payload)
    raw = engine._decode_file_base64(payload.get("file_base64"))
    if len(raw) > 200 * 1024 * 1024:
        raise ValueError("文件超过 200MB")
    try:
        max_pages = min(200, max(1, int(payload.get("max_pages") or 100)))
    except (TypeError, ValueError) as exc:
        raise ValueError("max_pages 格式无效") from exc
    with _heavy_task_gate(), tempfile.TemporaryDirectory() as tmp_dir:
        input_path = Path(tmp_dir) / "region-source.pdf"
        input_path.write_bytes(raw)
        result = detect_seal_regions(
            input_path,
            max_pages=max_pages,
            include_seals=bool(payload.get("include_seals", True)),
            include_signatures=bool(payload.get("include_signatures", True)),
            include_qrcodes=bool(payload.get("include_qrcodes", True)),
            include_logos=bool(payload.get("include_logos", True)),
        )
    record(
        db,
        user_id=user.id,
        action="detect_seal_regions",
        target_type="document",
        target_id=document_id,
        detail=f"{len(result['regions'])} automatically applied",
    )
    return result


@router.post("/api/match-pdf-region")
def match_pdf_region(
    payload: dict[str, Any],
    db: Session = Depends(get_db),
    user: User = Depends(scoped_user),
):
    import tempfile

    from ...ocr.region_detection import match_similar_regions

    document_id = str(payload.get("document_id") or "").strip()
    if document_id:
        docs.owned_document(db, user.id, document_id)
    payload = _with_stored_pdf(db, user, payload)
    raw = engine._decode_file_base64(payload.get("file_base64"))
    if len(raw) > 200 * 1024 * 1024:
        raise ValueError("文件超过 200MB")
    raw_bbox = payload.get("bbox")
    if raw_bbox is not None and not isinstance(raw_bbox, (list, tuple)):
        raise ValueError("框选区域无效")
    try:
        page_num = int(payload.get("page") or 1)
        max_pages = min(200, max(1, int(payload.get("max_pages") or 100)))
    except (TypeError, ValueError) as exc:
        raise ValueError("页码格式无效") from exc
    with _heavy_task_gate(), tempfile.TemporaryDirectory() as tmp_dir:
        input_path = Path(tmp_dir) / "match-region.pdf"
        input_path.write_bytes(raw)
        result = match_similar_regions(
            input_path,
            page=page_num,
            bbox=list(raw_bbox or []),
            label=str(payload.get("label") or "Logo/图形"),
            max_pages=max_pages,
        )
    return result


def _guard_download(user: User, payload: dict[str, Any]) -> None:
    # Guests may render previews through the export endpoints, but not take files away.
    if is_guest(user) and not payload.get("preview"):
        raise register_required()


@router.post("/api/export-redacted-docx")
async def export_docx(
    payload: dict[str, Any],
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(scoped_user),
):
    _guard_download(user, payload)
    result = await _await_job(request, db, user, "export-redacted-docx", payload)
    if not payload.get("preview"):
        record(db, user_id=user.id, action="export", target_type="document", target_id=str(payload.get("document_id") or ""))
    return result


@router.post("/api/export-redacted-xlsx")
async def export_xlsx(
    payload: dict[str, Any],
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(scoped_user),
):
    _guard_download(user, payload)
    result = await _await_job(request, db, user, "export-redacted-xlsx", payload)
    if not payload.get("preview"):
        record(db, user_id=user.id, action="export", target_type="document", target_id=str(payload.get("document_id") or ""))
    return result


@router.post("/api/export-redacted-docx-from-text")
def export_from_text(payload: dict[str, Any], db: Session = Depends(get_db), user: User = Depends(scoped_user)):
    _guard_download(user, payload)
    result = engine.export_redacted_docx_from_text_payload(payload)
    record(db, user_id=user.id, action="export", target_type="text")
    return result


@router.post("/api/export-redacted-pdf")
async def export_pdf(
    payload: dict[str, Any],
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(scoped_user),
):
    _guard_download(user, payload)
    result = await _await_job(request, db, user, "export-redacted-pdf", payload)
    if payload.get("preview"):
        # Stored above as the preview blob; the browser reads the same PDF from file_base64.
        result.pop("redacted_preview_pdf_base64", None)
    if not payload.get("preview"):
        record(db, user_id=user.id, action="export", target_type="pdf", target_id=str(payload.get("document_id") or ""))
    return result


@router.post("/api/restore-pdf")
def restore_pdf(payload: dict[str, Any], db: Session = Depends(get_db), user: User = Depends(scoped_user)):
    with _heavy_task_gate(), user_lexicon_scope(db, user.id):
        payload = docs.bind_restore_payload(db, user, payload)
        result = engine.restore_pdf_payload(payload)
        db.commit()
    record(db, user_id=user.id, action="restore", target_type="pdf", target_id=str(payload.get("document_id") or ""))
    return result


@router.post("/api/restore-docx")
def restore_docx(payload: dict[str, Any], db: Session = Depends(get_db), user: User = Depends(scoped_user)):
    with user_lexicon_scope(db, user.id):
        payload = docs.bind_restore_payload(db, user, payload)
        result = engine.restore_docx_payload(payload)
        db.commit()
    record(db, user_id=user.id, action="restore", target_type="docx", target_id=str(payload.get("document_id") or ""))
    return result


@router.post("/api/restore-xlsx")
def restore_xlsx(payload: dict[str, Any], db: Session = Depends(get_db), user: User = Depends(scoped_user)):
    with user_lexicon_scope(db, user.id):
        payload = docs.bind_restore_payload(db, user, payload)
        result = engine.restore_xlsx_payload(payload)
        db.commit()
    record(db, user_id=user.id, action="restore", target_type="xlsx", target_id=str(payload.get("document_id") or ""))
    return result


@router.post("/api/lexicon-sync")
def lexicon_sync(payload: dict[str, Any], db: Session = Depends(get_db), user: User = Depends(scoped_user)):
    with user_lexicon_scope(db, user.id):
        result = engine.lexicon_sync_payload(payload)
        db.commit()
        return result


def _owned_batch_input(payload: dict[str, Any], user: User) -> Path:
    raw = str(payload.get("input_dir") or "").strip()
    if not raw:
        raise HTTPException(status_code=400, detail="请提供批量输入文件夹")
    root = (config.batch_root() / user.id).resolve()
    candidate = Path(raw).expanduser().resolve()
    try:
        candidate.relative_to(root)
    except ValueError as exc:
        raise HTTPException(
            status_code=403,
            detail=f"批量文件夹必须位于当前账号目录：{root}",
        ) from exc
    return candidate


@router.post("/api/batch-process")
def batch_process(payload: dict[str, Any], db: Session = Depends(get_db), user: User = Depends(member_user)):
    with user_lexicon_scope(db, user.id):
        result = run_batch_process(_owned_batch_input(payload, user), BatchOptions.from_payload(payload))
        db.commit()
        return result


@router.post("/api/batch-start")
def batch_start(payload: dict[str, Any], user: User = Depends(member_user)):
    return start_batch_job(
        _owned_batch_input(payload, user),
        BatchOptions.from_payload(payload),
        user_id=user.id,
    )


@router.post("/api/batch-status")
def batch_status(payload: dict[str, Any], user: User = Depends(scoped_user)):
    try:
        return get_batch_job(str(payload.get("job_id") or ""), user_id=user.id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="批量任务不存在") from exc


@router.post("/api/batch-cancel")
def batch_cancel(payload: dict[str, Any], user: User = Depends(scoped_user)):
    try:
        return cancel_batch_job(str(payload.get("job_id") or ""), user_id=user.id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="批量任务不存在") from exc


@router.get("/api/handwriting-templates")
def handwriting_templates(user: User = Depends(scoped_user)):
    return {
        "templates": [
            {
                "id": template.template_id,
                "label": template.label,
                "description": template.description,
                "fields": [{"name": field.name, "page": field.page} for field in template.fields],
            }
            for template in load_handwriting_templates().values()
        ]
    }


@router.post("/api/extract-handwriting-template")
def extract_handwriting(payload: dict[str, Any], user: User = Depends(scoped_user)):
    import tempfile

    filename = engine._safe_filename(payload.get("filename"), "input.pdf")
    raw = engine._decode_file_base64(payload.get("file_base64"))
    with tempfile.TemporaryDirectory() as tmp_dir:
        input_path = Path(tmp_dir) / filename
        input_path.write_bytes(raw)
        safe_output_dir = Path(tmp_dir) / "output"
        return extract_handwriting_by_template(
            input_path,
            template_id=str(payload.get("template_id") or "loan_contract_tonghe_2021"),
            output_dir=safe_output_dir,
            model=str(payload.get("model") or "qwen3-vl:8b"),
        )


@router.post("/api/read-pptx")
def read_pptx(payload: dict[str, Any], user: User = Depends(scoped_user)):
    return engine.pptx_payload(payload)

@router.post("/api/redact-pptx")
async def redact_pptx(
    payload: dict[str, Any],
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(scoped_user),
):
    return await _await_job(request, db, user, "redact-pptx", payload)

@router.post("/api/export-redacted-pptx")
async def export_pptx(
    payload: dict[str, Any],
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(scoped_user),
):
    _guard_download(user, payload)
    result = await _await_job(request, db, user, "export-redacted-pptx", payload)
    if not payload.get("preview"):
        record(db, user_id=user.id, action="export", target_type="document", target_id=str(payload.get("document_id") or ""))
    return result

@router.post("/api/restore-pptx")
def restore_pptx(payload: dict[str, Any], db: Session = Depends(get_db), user: User = Depends(scoped_user)):
    with user_lexicon_scope(db,user.id):
        result = engine.pptx_payload(docs.bind_restore_payload(db,user,payload), "restore")
        db.commit()
    record(db, user_id=user.id, action="restore", target_type="pptx", target_id=str(payload.get("document_id") or ""))
    return result


@router.post("/api/office-preview-xlsx")
def office_preview_xlsx(payload: dict[str, Any], user: User = Depends(scoped_user)):
    from ...formats.xlsx.xlsx_preview import normalize_preview
    raw = engine._decode_file_base64(payload.get("file_base64"))
    if len(raw) > 200 * 1024 * 1024: raise ValueError("文件超过 200MB。")
    return {"file_base64": base64.b64encode(normalize_preview(raw)).decode("ascii")}


@router.post("/api/office-preview-pdf")
def office_preview_pdf(payload: dict[str, Any], user: User = Depends(scoped_user)):
    from ...formats.office import office_preview_pdf as preview
    raw = engine._decode_file_base64(payload.get("file_base64"))
    try:
        pdf = preview.preview_pdf(raw, str(payload.get("file_name") or ""))
    except preview.PreviewUnavailable as error:
        raise HTTPException(status_code=501, detail=str(error)) from error
    except RuntimeError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    return {"pdf_base64": base64.b64encode(pdf).decode("ascii")}


@router.post("/api/manual-fields")
def manual_fields(payload: dict[str, Any], db: Session = Depends(get_db), user: User = Depends(scoped_user)):
    from dataclasses import replace
    from ...domain.models import RedactionMap
    from ...domain.span_contract import validate_map
    from ...recognition.redactor import KNOWN_ENTITY_TYPES
    from ...domain.redaction_config import active_custom_types, custom_type_codes, is_blacklisted
    if payload.get("document_id"): docs.owned_document(db,user.id,str(payload["document_id"]))
    raw_text = payload.get("text")
    if raw_text is not None and not isinstance(raw_text, str):
        raise ValueError("文本内容格式无效")
    text = str(raw_text or "")
    raw_items = payload.get("items", [])
    if raw_items is not None and not isinstance(raw_items, (list, tuple)):
        raise ValueError("标注条目列表格式无效")
    candidates = RedactionMap.from_dict({"source_file":"manual","items":raw_items or []}).items
    if len(candidates) > 200: raise ValueError("一次最多标注 200 个字段。")
    with user_lexicon_scope(db,user.id):
        if any(item.entity_type not in KNOWN_ENTITY_TYPES | custom_type_codes() for item in candidates):
            raise ValueError("未知字段类型。")
        validate_map(text,RedactionMap(source_file="manual",items=candidates))
        custom = {item.code: item for item in active_custom_types(only_enabled=False)}
        items = []
        for item in candidates:
            spec = custom.get(item.entity_type)
            source = "blacklist" if item.source == "blacklist" or is_blacklisted(item.original_text) else "manual"
            items.append(
                replace(
                    item,
                    redacted_text=get_lexicon().assign(
                        item.entity_type,
                        item.original_text,
                        label=spec.name if spec else None,
                    ),
                    confirmed=True,
                    source=source,
                    field_name=spec.name if spec else item.field_name,
                    custom_type_id=spec.id if spec else item.custom_type_id,
                ).to_dict()
            )
    db.commit()
    return {"items":items}
