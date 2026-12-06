"""FastAPI router exposing Zhihu Hackathon S3 Privacy Airlock, PDF Samples & Pre-publish endpoints."""
from __future__ import annotations

import base64
import copy
from datetime import datetime, timedelta, timezone
import secrets
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Literal
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from ...core.db import get_db
from ...core.orm import Document, User, UserRedactionPreference
from ...domain.field_registry import SELECTABLE_ENTITY_TYPES
from ...domain.lexicon import LocalLexicon, bind_lexicon, reset_lexicon
from ...domain.models import RedactionMap, RegionItem
from ...domain.redaction_mode import FILENAME_SUFFIX, normalize_mode, render_text
from ...formats.pdf.pdf_redact import export_redacted_pdf
from ...formats.xlsx.xlsx_io import extract_xlsx_workbook
from ...ocr.region_detection import detect_seal_regions
from ...recognition.redactor import redact_text_with_items
from ...services import document_service as docs
from ...services import engine
from ...zhihu import (
    HACKATHON_SAMPLES,
    build_safe_zhihu_post,
    exchange_authorization_code,
    fetch_zhihu_user_profile,
    get_oauth_config,
    get_sample,
    get_zhihu_client,
    match_zhihu_pitfalls,
    merge_crossborder_entities,
    run_prepublish_check,
    run_zhida_airlock_audit,
    sample_pdf_path,
)
from ..deps import scoped_user, user_lexicon_scope

router = APIRouter(prefix="/api/zhihu", tags=["zhihu"])

_OAUTH_COOKIE = "zhihu_oauth_sid"
_OAUTH_STATE_COOKIE = "zhihu_oauth_state"
_OAUTH_SESSIONS: dict[str, dict[str, Any]] = {}
_PDF_REGIONS_LOCK = threading.Lock()
_PDF_REGIONS_CACHE: dict[str, list[dict[str, Any]]] = {}
_PRECOMPUTED_LOCK = threading.Lock()
_PRECOMPUTED_BUNDLES: list[dict[str, Any]] | None = None


class AuditPayload(BaseModel):
    focus: str = Field(
        default="审阅这份跨境外贸文档里的付款条款、信用证软条款、数据出境合规（PIPL/GDPR）与违约风险，给出可直接执行的谈判修改建议。",
        max_length=2000,
    )
    model: str = Field(default="zhida-thinking-1p5", max_length=64)
    simulate_tamper: bool = False


class PitfallPayload(BaseModel):
    custom_query: str | None = Field(default=None, max_length=200)
    limit: int = Field(default=6, ge=1, le=12)


class SafePostPayload(BaseModel):
    post_type: Literal["question", "answer", "pin"] = "question"
    extra_question: str = Field(default="", max_length=400)


class PrecheckPayload(BaseModel):
    text: str = Field(default="", max_length=30000)
    style: Literal["natural", "mask", "placeholder"] = "natural"


def _get_oauth_session(request: Request) -> dict[str, Any] | None:
    sid = (request.cookies.get(_OAUTH_COOKIE) or "").strip()
    if not sid:
        return None
    sess = _OAUTH_SESSIONS.get(sid)
    if not sess:
        return None
    expires_at = float(sess.get("expires_at") or 0)
    if expires_at and expires_at <= time.time():
        _OAUTH_SESSIONS.pop(sid, None)
        return None
    return sess


@router.get("/status")
def zhihu_status(request: Request, include_quota: bool = Query(default=False)):
    oauth_cfg = get_oauth_config()
    sess = _get_oauth_session(request)
    return {
        **get_zhihu_client().status(include_quota=include_quota),
        "oauth_configured": oauth_cfg.configured,
        "oauth_redirect_uri": oauth_cfg.redirect_uri,
        "oauth_authorized": bool(sess and sess.get("access_token")),
        "oauth_profile": (sess or {}).get("profile"),
    }


@router.get("/oauth/login")
def zhihu_oauth_login(request: Request):
    oauth_cfg = get_oauth_config()
    if not oauth_cfg.configured:
        raise HTTPException(
            status_code=501,
            detail="知乎 OAuth 尚未配置 app_id/app_key；黑客松演示模式已默认免登录直达完整体验。",
        )
    state = secrets.token_urlsafe(18)
    is_secure = (
        request.url.scheme == "https"
        or (request.headers.get("x-forwarded-proto") or "").lower() == "https"
    )
    resp = RedirectResponse(url=oauth_cfg.authorize_url(state=state))
    resp.set_cookie(
        key=_OAUTH_STATE_COOKIE,
        value=state,
        max_age=600,
        httponly=True,
        samesite="lax",
        secure=is_secure,
        path="/",
    )
    return resp


@router.get("/oauth/callback")
def zhihu_oauth_callback(
    request: Request,
    authorization_code: str | None = Query(default=None),
    code: str | None = Query(default=None),
    state: str | None = Query(default=None),
    error: str | None = Query(default=None),
    error_description: str | None = Query(default=None),
    format: str | None = Query(default=None),
):
    accept_hdr = (request.headers.get("accept") or "").lower()
    wants_json = format == "json" or "application/json" in accept_hdr
    wants_html = (not wants_json) and "text/html" in accept_hdr
    auth_code = (authorization_code or code or "").strip()
    if error or not auth_code:
        reason = (
            error_description
            or ("您已取消知乎账号授权，可直接免登录继续体验全部功能" if error == "access_denied" else None)
            or "缺少知乎 OAuth 授权码（authorization_code / code）"
        )
        if not wants_html:
            raise HTTPException(status_code=422, detail=reason)
        resp_err = RedirectResponse(
            url=f"/chat?zhihu_oauth=error&reason={quote(str(reason))}",
            status_code=302,
        )
        resp_err.delete_cookie(_OAUTH_STATE_COOKIE, path="/")
        return resp_err
    oauth_cfg = get_oauth_config()
    if not oauth_cfg.configured:
        return {"ok": False, "detail": "收到知乎 OAuth 授权码，但服务端未配置 app_id/app_key。"}

    expected_state = (request.cookies.get(_OAUTH_STATE_COOKIE) or "").strip()
    if expected_state and (not state or not secrets.compare_digest(expected_state, state.strip())):
        if wants_json:
            raise HTTPException(status_code=400, detail="知乎 OAuth state 校验不匹配，请重新发起授权。")
        resp_err = RedirectResponse(
            url=f"/chat?zhihu_oauth=error&reason={quote('安全状态校验失败，请重新点击知乎登录')}",
            status_code=302,
        )
        resp_err.delete_cookie(_OAUTH_STATE_COOKIE, path="/")
        return resp_err

    try:
        token_data = exchange_authorization_code(oauth_cfg, auth_code)
    except Exception as exc:
        if wants_json:
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        resp_err = RedirectResponse(
            url=f"/chat?zhihu_oauth=error&reason={quote('知乎 OAuth 授权未通过（非草稿测试账号可直接免登录使用全部功能）')}",
            status_code=302,
        )
        resp_err.delete_cookie(_OAUTH_STATE_COOKIE, path="/")
        return resp_err

    access_token = str(token_data.get("access_token") or "")
    expires_in = int(token_data.get("expires_in") or 3600)
    client = get_zhihu_client()
    profile = fetch_zhihu_user_profile(client.access_secret, access_token) if client.is_live else None

    sid = secrets.token_urlsafe(24)
    _OAUTH_SESSIONS[sid] = {
        "access_token": access_token,
        "expires_at": time.time() + max(expires_in, 60),
        "profile": profile,
    }
    if len(_OAUTH_SESSIONS) > 512:
        now = time.time()
        for old_sid in [k for k, v in _OAUTH_SESSIONS.items() if float(v.get("expires_at") or 0) <= now]:
            _OAUTH_SESSIONS.pop(old_sid, None)

    is_secure = (
        request.url.scheme == "https"
        or (request.headers.get("x-forwarded-proto") or "").lower() == "https"
    )
    if wants_json:
        resp: Response = Response(
            content='{"ok": true, "message": "知乎 OAuth 授权成功。"}',
            media_type="application/json",
        )
    else:
        resp = RedirectResponse(url="/chat?zhihu_oauth=ok", status_code=302)
    resp.delete_cookie(_OAUTH_STATE_COOKIE, path="/")
    resp.set_cookie(
        key=_OAUTH_COOKIE,
        value=sid,
        max_age=min(expires_in, 28800),
        httponly=True,
        samesite="lax",
        secure=is_secure,
        path="/",
    )
    return resp


@router.post("/oauth/logout")
def zhihu_oauth_logout(request: Request, response: Response):
    sid = (request.cookies.get(_OAUTH_COOKIE) or "").strip()
    if sid:
        _OAUTH_SESSIONS.pop(sid, None)
    response.delete_cookie(_OAUTH_COOKIE, path="/")
    return {"ok": True}


@router.post("/precheck")
def precheck_publish_text(payload: PrecheckPayload):
    """Web mirror of the MCP `check_sensitive_info` + `redact_for_publish` tools."""
    return run_prepublish_check(payload.text, style=payload.style)


@router.get("/samples")
def list_samples():
    return {
        "samples": [
            {
                "id": s["id"],
                "kind": s.get("kind", "text"),
                "redaction_mode": normalize_mode(s.get("redaction_mode")),
                "title": s["title"],
                "filename": s["filename"],
                "category": s["category"],
                "description": s["description"],
                "recommended_focus": s["recommended_focus"],
            }
            for s in HACKATHON_SAMPLES
        ]
    }


def _cached_pdf_regions(sample_id: str, pdf_path: Path) -> list[dict[str, Any]]:
    with _PDF_REGIONS_LOCK:
        cached = _PDF_REGIONS_CACHE.get(sample_id)
        if cached is not None:
            return list(cached)
    region_res = detect_seal_regions(
        pdf_path,
        include_seals=True,
        include_signatures=True,
        include_qrcodes=True,
        include_logos=True,
    )
    regions = list(region_res.get("regions", []))
    with _PDF_REGIONS_LOCK:
        _PDF_REGIONS_CACHE[sample_id] = regions
    return list(regions)


_EXCEL_LEDGER_COLUMN_RULES: list[dict[str, Any]] = [
    {"id": "col_order_no", "action": "redact", "header": {"match": "literal", "pattern": "订单编号"}, "entity_type": "OTHER_NUMBER", "header_row": 1},
    {"id": "col_customer", "action": "redact", "header": {"match": "literal", "pattern": "客户全称"}, "entity_type": "ORGANIZATION", "header_row": 1},
    {"id": "col_contact", "action": "redact", "header": {"match": "literal", "pattern": "采购对接人"}, "entity_type": "PERSON", "header_row": 1},
    {"id": "col_phone", "action": "redact", "header": {"match": "literal", "pattern": "联系电话"}, "entity_type": "PHONE", "header_row": 1},
    {"id": "col_email", "action": "redact", "header": {"match": "literal", "pattern": "联系邮箱"}, "entity_type": "EMAIL", "header_row": 1},
    {"id": "col_account", "action": "redact", "header": {"match": "literal", "pattern": "结算账号 / IBAN"}, "entity_type": "BANK_ACCOUNT", "header_row": 1},
    {"id": "col_fob", "action": "redact", "header": {"match": "literal", "pattern": "FOB底价"}, "entity_type": "MONEY", "header_row": 1},
    {"id": "col_total", "action": "redact", "header": {"match": "literal", "pattern": "合同总额"}, "entity_type": "MONEY", "header_row": 1},
]


def _finalize_merged_map(
    source_text: str,
    base_map: RedactionMap,
    *,
    filename: str,
    all_types: list[str],
    redaction_mode: str,
) -> RedactionMap:
    merged_items = merge_crossborder_entities(source_text, list(base_map.items))
    changed = len(merged_items) != len(base_map.items) or any(
        a is not b for a, b in zip(merged_items, base_map.items)
    )
    if changed:
        _, final_map = redact_text_with_items(
            source_text,
            merged_items,
            source_file=filename,
            merge_contract_fields=False,
            entity_types=all_types,
            pure_model=False,
        )
    else:
        final_map = base_map
    final_map.redaction_mode = normalize_mode(redaction_mode)
    final_map.source_binary_digest = base_map.source_binary_digest
    return final_map


def _compute_pdf_sample_bundle(
    sample_id: str,
    filename: str,
    pdf_path: Path,
    *,
    redaction_mode: str = "black_box",
) -> dict[str, Any]:
    """Run QingJiao's full PDF text + cross-border + seal/signature/QR redaction in the active user lexicon."""
    mode = normalize_mode(redaction_mode)
    pdf_bytes = pdf_path.read_bytes()
    file_b64 = base64.b64encode(pdf_bytes).decode("ascii")
    all_types = list(SELECTABLE_ENTITY_TYPES)

    ingested = docs.ingest_bytes(filename, file_b64)
    pdf_res = engine.redact_pdf_payload(
        {
            "filename": filename,
            "file_base64": file_b64,
            "enable_raner": False,
            "enable_ocr": False,
            "entity_types": all_types,
            "redaction_mode": mode,
            "_defer_export": True,
        }
    )
    source_text = str(pdf_res["source_text"])
    base_map = RedactionMap.from_dict(pdf_res["redaction_map"])
    final_map = _finalize_merged_map(
        source_text,
        base_map,
        filename=filename,
        all_types=all_types,
        redaction_mode=mode,
    )

    # Real OpenCV red seal + blue handwritten signature + QR code region detection (cached per PDF)
    regions = _cached_pdf_regions(sample_id, pdf_path)
    final_map.regions = [
        RegionItem(
            id=str(r["id"]),
            page=int(r["page"]),
            bbox=tuple(float(v) for v in r["bbox"]),  # type: ignore[arg-type]
            entity_type=str(r.get("entity_type") or "SEAL"),
            source=str(r.get("source") or "seal-detector"),
            confidence=float(r.get("confidence") or 0.9),
            confirmed=bool(r.get("confirmed", True)),
            redaction_disabled=bool(r.get("redaction_disabled", False)),
            action=str(r.get("action") or "black_box"),
            recognized_text=str(r.get("recognized_text") or ""),
            model_version=r.get("model_version"),
            page_width=r.get("page_width"),
            page_height=r.get("page_height"),
            coordinate_space=str(r.get("coordinate_space") or "normalized"),
        )
        for r in regions
    ]
    redacted_text = render_text(source_text, final_map.items, mode)
    out_suffix = FILENAME_SUFFIX.get(mode, "脱敏")
    out_name = f"{Path(filename).stem}_{out_suffix}.pdf"

    with tempfile.TemporaryDirectory() as tmp_dir:
        out_path = Path(tmp_dir) / out_name
        export_redacted_pdf(
            pdf_path,
            out_path,
            final_map,
            source_text=source_text,
            mode=mode,
        )
        redacted_pdf_b64 = base64.b64encode(out_path.read_bytes()).decode("ascii")

    source_file = dict(ingested.get("sourceFile") or {})
    source_file["redactionMode"] = mode
    source_file["redactedBase64"] = redacted_pdf_b64
    source_file["redactedPdf"] = redacted_pdf_b64
    source_file["redactedName"] = out_name
    source_file["renderedMapRevision"] = final_map.review_revision

    return {
        "pdf_bytes": pdf_bytes,
        "sourceText": source_text,
        "redactedText": redacted_text,
        "redactionMap": final_map.to_dict(),
        "redactionHints": pdf_res.get("redaction_hints", []),
        "sourceFile": source_file,
    }


def _compute_office_sample_bundle(
    sample_id: str,
    kind: str,
    filename: str,
    asset_path: Path,
    *,
    redaction_mode: str = "placeholder",
) -> dict[str, Any]:
    """Run QingJiao's full DOCX / XLSX / PPTX redaction + cross-border supplement & highlight export."""
    mode = normalize_mode(redaction_mode)
    raw_bytes = asset_path.read_bytes()
    file_b64 = base64.b64encode(raw_bytes).decode("ascii")
    all_types = list(SELECTABLE_ENTITY_TYPES)
    ingested = docs.ingest_bytes(filename, file_b64)
    source_file = dict(ingested.get("sourceFile") or {})
    source_file["redactionMode"] = mode

    if kind == "docx":
        detect_res = engine.redact_docx_payload(
            {
                "filename": filename,
                "file_base64": file_b64,
                "enable_raner": False,
                "entity_types": all_types,
                "redaction_mode": mode,
                "_defer_export": True,
            }
        )
        source_text = str(detect_res.get("source_text") or ingested.get("sourceText") or "")
        base_map = RedactionMap.from_dict(detect_res["redaction_map"])
        final_map = _finalize_merged_map(
            source_text, base_map, filename=filename, all_types=all_types, redaction_mode=mode
        )
        res = engine.export_redacted_docx_payload(
            {
                "filename": filename,
                "file_base64": file_b64,
                "redaction_map": final_map.to_dict(),
                "redaction_mode": mode,
            }
        )
        source_file["redactedBase64"] = res.get("file_base64") or ""
        source_file["redactedName"] = res.get("filename") or f"{Path(filename).stem}_{FILENAME_SUFFIX.get(mode, '脱敏')}.docx"
        source_file["highlightOriginalBase64"] = res.get("highlight_original_base64") or ""
        source_file["highlightRedactedBase64"] = res.get("highlight_redacted_base64") or ""
        source_file["highlightVersion"] = res.get("highlight_version")
        hints = detect_res.get("redaction_hints") or []
    elif kind == "xlsx":
        detect_res = engine.redact_xlsx_payload(
            {
                "filename": filename,
                "file_base64": file_b64,
                "enable_raner": False,
                "entity_types": all_types,
                "redaction_mode": mode,
                "column_rules": _EXCEL_LEDGER_COLUMN_RULES if sample_id == "crossborder-excel-ledger" else None,
                "_defer_export": True,
            }
        )
        source_text = str(detect_res.get("source_text") or ingested.get("sourceText") or "")
        base_map = RedactionMap.from_dict(detect_res["redaction_map"])
        final_map = _finalize_merged_map(
            source_text, base_map, filename=filename, all_types=all_types, redaction_mode=mode
        )
        res = engine.export_redacted_xlsx_payload(
            {
                "filename": filename,
                "file_base64": file_b64,
                "redaction_map": final_map.to_dict(),
                "redaction_mode": mode,
            }
        )
        redacted_workbook = None
        if res.get("file_base64"):
            with tempfile.TemporaryDirectory() as tmp_dir:
                tmp_out = Path(tmp_dir) / "redacted.xlsx"
                tmp_out.write_bytes(base64.b64decode(res["file_base64"]))
                redacted_workbook = extract_xlsx_workbook(tmp_out)
        source_file["workbook"] = detect_res.get("workbook") or source_file.get("workbook")
        source_file["redactedWorkbook"] = redacted_workbook or detect_res.get("redacted_workbook")
        source_file["redactedBase64"] = res.get("file_base64") or ""
        source_file["redactedName"] = res.get("filename") or f"{Path(filename).stem}_{FILENAME_SUFFIX.get(mode, '脱敏')}.xlsx"
        source_file["highlightOriginalBase64"] = res.get("highlight_original_base64") or ""
        source_file["highlightRedactedBase64"] = res.get("highlight_redacted_base64") or ""
        source_file["highlightVersion"] = res.get("highlight_version")
        hints = detect_res.get("redaction_hints") or []
    elif kind == "pptx":
        detect_res = engine.pptx_payload(
            {
                "filename": filename,
                "file_base64": file_b64,
                "enable_raner": False,
                "entity_types": all_types,
                "redaction_mode": mode,
                "_defer_export": True,
            },
            action="redact",
        )
        source_text = str(detect_res.get("source_text") or ingested.get("sourceText") or "")
        base_map = RedactionMap.from_dict(detect_res["redaction_map"])
        final_map = _finalize_merged_map(
            source_text, base_map, filename=filename, all_types=all_types, redaction_mode=mode
        )
        res = engine.pptx_payload(
            {
                "filename": filename,
                "file_base64": file_b64,
                "redaction_map": final_map.to_dict(),
                "redaction_mode": mode,
            },
            action="export",
        )
        source_file["redactedBase64"] = res.get("file_base64") or ""
        source_file["redactedName"] = res.get("filename") or f"{Path(filename).stem}_{FILENAME_SUFFIX.get(mode, '脱敏')}.pptx"
        source_file["highlightOriginalBase64"] = res.get("highlight_original_base64") or ""
        source_file["highlightRedactedBase64"] = res.get("highlight_redacted_base64") or ""
        source_file["highlightVersion"] = res.get("highlight_version")
        hints = detect_res.get("redaction_hints") or []
    else:
        raise ValueError(f"Unsupported office sample kind: {kind}")

    return {
        "raw_bytes": raw_bytes,
        "sourceText": source_text,
        "redactedText": str(res.get("redacted_text") or render_text(source_text, final_map.items, mode)),
        "redactionMap": res.get("redaction_map") or final_map.to_dict(),
        "redactionHints": hints,
        "sourceFile": source_file,
    }


def _compute_text_sample_bundle(
    filename: str,
    text: str,
    *,
    redaction_mode: str = "asterisk",
    enable_raner: bool = False,
) -> dict[str, Any]:
    mode = normalize_mode(redaction_mode)
    all_types = list(SELECTABLE_ENTITY_TYPES)
    try:
        redacted = engine.redact_text_payload(
            {
                "text": text,
                "source_file": filename,
                "enable_raner": enable_raner,
                "entity_types": all_types,
                "redaction_mode": mode,
            }
        )
    except Exception:
        redacted = engine.redact_text_payload(
            {
                "text": text,
                "source_file": filename,
                "enable_raner": False,
                "entity_types": all_types,
                "redaction_mode": mode,
            }
        )
    base_map = RedactionMap.from_dict(redacted["redaction_map"])
    final_map = _finalize_merged_map(
        text,
        base_map,
        filename=filename,
        all_types=all_types,
        redaction_mode=mode,
    )
    return {
        "raw_bytes": text.encode("utf-8"),
        "sourceText": text,
        "redactedText": render_text(text, final_map.items, mode),
        "redactionMap": final_map.to_dict(),
        "redactionHints": redacted.get("redaction_hints", []),
        "sourceFile": None,
    }


class _TemplateLexicon(LocalLexicon):
    """Shared in-memory lexicon for precomputing all 5 demo bundles without per-doc clear under SZZZ_LEXICON_ISOLATE=1."""


def _get_precomputed_sample_bundles() -> list[dict[str, Any]]:
    """Compute & cache all 5 static demo samples once inside a clean template lexicon (<50ms per guest)."""
    global _PRECOMPUTED_BUNDLES
    with _PRECOMPUTED_LOCK:
        if _PRECOMPUTED_BUNDLES is not None:
            return _PRECOMPUTED_BUNDLES
        bundles: list[dict[str, Any]] = []
        with tempfile.TemporaryDirectory(prefix="qingjiao-sample-lex-") as tmp_dir:
            tpl_lex = _TemplateLexicon(path=Path(tmp_dir) / "lexicon.json")
            tok = bind_lexicon(tpl_lex)
            try:
                for sample in HACKATHON_SAMPLES:
                    sid = str(sample["id"])
                    filename = str(sample["filename"])
                    kind = str(sample.get("kind") or "text")
                    mode = normalize_mode(sample.get("redaction_mode"))
                    asset_path = sample_pdf_path(sample) if kind in ("pdf", "docx", "xlsx", "pptx") else None
                    if kind == "pdf" and asset_path is not None:
                        bundle = _compute_pdf_sample_bundle(sid, filename, asset_path, redaction_mode=mode)
                        raw_bytes = bundle["pdf_bytes"]
                    elif kind in ("docx", "xlsx", "pptx") and asset_path is not None:
                        bundle = _compute_office_sample_bundle(sid, kind, filename, asset_path, redaction_mode=mode)
                        raw_bytes = bundle["raw_bytes"]
                    else:
                        bundle = _compute_text_sample_bundle(filename, str(sample["text"]), redaction_mode=mode)
                        raw_bytes = bundle["raw_bytes"]
                    bundles.append(
                        {
                            "sample": sample,
                            "kind": kind,
                            "filename": filename,
                            "redaction_mode": mode,
                            "raw_bytes": raw_bytes,
                            "sourceText": bundle["sourceText"],
                            "redactedText": bundle["redactedText"],
                            "redactionMap": bundle["redactionMap"],
                            "redactionHints": bundle["redactionHints"],
                            "sourceFile": bundle.get("sourceFile"),
                        }
                    )
            finally:
                reset_lexicon(tok)
        _PRECOMPUTED_BUNDLES = bundles
        return _PRECOMPUTED_BUNDLES


@router.post("/samples/preload-all")
def preload_all_samples_into_workbench(
    db: Session = Depends(get_db),
    user: User = Depends(scoped_user),
):
    """Idempotently preload all 5 already-redacted demo samples (PDF/Word/Excel/PPT/TXT) on first visit."""
    with user_lexicon_scope(db, user.id) as user_lex:
        existing = (
            db.scalars(
                select(Document)
                .where(Document.user_id == user.id, Document.kind != "restored")
                .order_by(Document.updated_at.desc())
            )
            .all()
        )
        if existing:
            return {
                "preloaded": False,
                "count": len(existing),
                "primary_document_id": existing[0].id,
                "recommended_focus": HACKATHON_SAMPLES[0]["recommended_focus"],
            }

        bundles = _get_precomputed_sample_bundles()
        # Insert in reverse order with monotonically increasing timestamps so PDF (index 0)
        # sits at #1 in updated_at DESC order and opens selected by default!
        base_ts = datetime.now(timezone.utc) - timedelta(seconds=len(bundles) + 2)
        created_docs: list[Document] = []
        for idx, entry in enumerate(reversed(bundles)):
            filename = entry["filename"]
            doc = docs.create_from_upload(db, user, filename, entry["raw_bytes"], kind="source")
            payload: dict[str, Any] = {
                "name": filename,
                "sourceMode": "review",
                "sourceText": entry["sourceText"],
                "redactedText": entry["redactedText"],
                "redactionMap": copy.deepcopy(entry["redactionMap"]),
                "redactionHints": copy.deepcopy(entry["redactionHints"]),
            }
            if entry["sourceFile"] is not None:
                payload["sourceFile"] = copy.deepcopy(entry["sourceFile"])
            docs.apply_workspace(db, doc, payload)
            ts = base_ts + timedelta(seconds=idx + 1)
            doc.created_at = ts
            doc.updated_at = ts
            user_lex.remember_items(RedactionMap.from_dict(entry["redactionMap"]).items)
            created_docs.append(doc)

        db.commit()
        primary = created_docs[-1]
        return {
            "preloaded": True,
            "count": len(created_docs),
            "primary_document_id": primary.id,
            "recommended_focus": HACKATHON_SAMPLES[0]["recommended_focus"],
        }


@router.post("/samples/{sample_id}/load")
def load_sample_into_workbench(
    sample_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(scoped_user),
):
    """Ingest a 100% fictional S3 PDF/Word/Excel/PPT/Text sample through QingJiao's production engine."""
    sample = get_sample(sample_id)
    if sample is None:
        raise HTTPException(status_code=404, detail="未找到对应的演示样稿")

    filename = str(sample["filename"])
    kind = str(sample.get("kind") or "text")
    target_mode = normalize_mode(sample.get("redaction_mode"))
    asset_path = sample_pdf_path(sample) if kind in ("pdf", "docx", "xlsx", "pptx") else None

    with user_lexicon_scope(db, user.id):
        # Reuse existing sample doc for this user if already loaded (prevents accidental duplicates)
        existing_same = db.scalar(
            select(Document)
            .where(Document.user_id == user.id, Document.name == filename, Document.kind != "restored")
            .order_by(Document.updated_at.desc())
        )
        if existing_same is not None and (existing_same.redacted_text or "").strip():
            return {
                "document": docs.to_workbench(existing_same, views=docs.GRID_VIEW_KEYS),
                "sample": {
                    "id": sample["id"],
                    "kind": kind,
                    "redaction_mode": target_mode,
                    "title": sample["title"],
                    "recommended_focus": sample["recommended_focus"],
                },
            }

        # PDF sample with real layout + red seal + handwritten signatures + QR code
        if kind == "pdf" and asset_path is not None:
            bundle = _compute_pdf_sample_bundle(sample_id, filename, asset_path, redaction_mode=target_mode)
            doc = docs.create_from_upload(db, user, filename, bundle["pdf_bytes"], kind="source")
            docs.apply_workspace(
                db,
                doc,
                {
                    "name": filename,
                    "sourceMode": "review",
                    "sourceText": bundle["sourceText"],
                    "redactedText": bundle["redactedText"],
                    "redactionMap": bundle["redactionMap"],
                    "redactionHints": bundle["redactionHints"],
                    "sourceFile": dict(bundle["sourceFile"]),
                },
            )
            db.commit()
            db.refresh(doc)
            return {
                "document": docs.to_workbench(doc, views=docs.GRID_VIEW_KEYS),
                "sample": {
                    "id": sample["id"],
                    "kind": "pdf",
                    "redaction_mode": target_mode,
                    "title": sample["title"],
                    "recommended_focus": sample["recommended_focus"],
                },
            }

        # Word / Excel / PPT real binary Office samples
        if kind in ("docx", "xlsx", "pptx") and asset_path is not None:
            bundle = _compute_office_sample_bundle(
                sample_id, kind, filename, asset_path, redaction_mode=target_mode
            )
            doc = docs.create_from_upload(db, user, filename, bundle["raw_bytes"], kind="source")
            docs.apply_workspace(
                db,
                doc,
                {
                    "name": filename,
                    "sourceMode": "review",
                    "sourceText": bundle["sourceText"],
                    "redactedText": bundle["redactedText"],
                    "redactionMap": bundle["redactionMap"],
                    "redactionHints": bundle["redactionHints"],
                    "sourceFile": dict(bundle["sourceFile"]),
                },
            )
            db.commit()
            db.refresh(doc)
            return {
                "document": docs.to_workbench(doc, views=docs.GRID_VIEW_KEYS),
                "sample": {
                    "id": sample["id"],
                    "kind": kind,
                    "redaction_mode": target_mode,
                    "title": sample["title"],
                    "recommended_focus": sample["recommended_focus"],
                },
            }

        # Text sample with ALL selectable entity types + cross-border ISO rules (default: asterisk)
        text = str(sample["text"])
        doc = docs.create_from_upload(db, user, filename, text.encode("utf-8"), kind="source")
        pref = db.get(UserRedactionPreference, user.id)
        enable_raner = bool(pref.enable_raner) if pref is not None else False
        all_types = list(SELECTABLE_ENTITY_TYPES)
        try:
            redacted = engine.redact_text_payload(
                {
                    "text": text,
                    "source_file": filename,
                    "enable_raner": enable_raner,
                    "entity_types": all_types,
                    "redaction_mode": target_mode,
                }
            )
        except Exception:
            redacted = engine.redact_text_payload(
                {
                    "text": text,
                    "source_file": filename,
                    "enable_raner": False,
                    "entity_types": all_types,
                    "redaction_mode": target_mode,
                }
            )

        base_map = RedactionMap.from_dict(redacted["redaction_map"])
        final_map = _finalize_merged_map(
            text,
            base_map,
            filename=filename,
            all_types=all_types,
            redaction_mode=target_mode,
        )
        redacted_text = render_text(text, final_map.items, target_mode)

        docs.apply_workspace(
            db,
            doc,
            {
                "name": filename,
                "sourceMode": "review",
                "sourceText": text,
                "redactedText": redacted_text,
                "redactionMap": final_map.to_dict(),
                "redactionHints": redacted.get("redaction_hints", []),
            },
        )
        db.commit()
        db.refresh(doc)
        return {
            "document": docs.to_workbench(doc, views=docs.GRID_VIEW_KEYS),
            "sample": {
                "id": sample["id"],
                "kind": "text",
                "redaction_mode": target_mode,
                "title": sample["title"],
                "recommended_focus": sample["recommended_focus"],
            },
        }


@router.get("/documents")
def list_airlock_documents(
    db: Session = Depends(get_db),
    user: User = Depends(scoped_user),
):
    rows = db.scalars(
        select(Document)
        .options(joinedload(Document.redaction_map))
        .where(Document.user_id == user.id, Document.kind != "restored")
        .order_by(Document.updated_at.desc())
    ).unique().all()

    results = []
    for doc in rows:
        total = doc.redaction_map.total if doc.redaction_map else 0
        has_redacted = bool((doc.redacted_text or "").strip())
        results.append(
            {
                "id": doc.id,
                "name": doc.name,
                "kind": doc.kind,
                "status": doc.status,
                "entity_count": total,
                "ready_for_airlock": has_redacted,
                "redacted_preview": (doc.redacted_text or "")[:180],
                "updated_at": doc.updated_at.isoformat() if doc.updated_at else "",
            }
        )
    return {"documents": results}


def _load_owned_doc_with_map(db: Session, user_id: str, document_id: str) -> Document:
    doc = db.scalar(
        select(Document)
        .options(joinedload(Document.redaction_map))
        .where(Document.id == document_id, Document.user_id == user_id)
    )
    if doc is None:
        raise HTTPException(status_code=404, detail="未找到该文档")
    return doc


@router.post("/documents/{document_id}/audit")
def zhihu_audit_document(
    document_id: str,
    payload: AuditPayload,
    db: Session = Depends(get_db),
    user: User = Depends(scoped_user),
):
    doc = _load_owned_doc_with_map(db, user.id, document_id)
    try:
        return run_zhida_airlock_audit(
            doc,
            focus=payload.focus,
            model=payload.model,
            simulate_tamper=payload.simulate_tamper,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/documents/{document_id}/pitfalls")
def zhihu_pitfalls_document(
    document_id: str,
    payload: PitfallPayload,
    db: Session = Depends(get_db),
    user: User = Depends(scoped_user),
):
    doc = _load_owned_doc_with_map(db, user.id, document_id)
    try:
        return match_zhihu_pitfalls(
            doc,
            custom_query=payload.custom_query,
            limit=payload.limit,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/documents/{document_id}/safe-post")
def zhihu_safe_post_document(
    document_id: str,
    payload: SafePostPayload,
    db: Session = Depends(get_db),
    user: User = Depends(scoped_user),
):
    doc = _load_owned_doc_with_map(db, user.id, document_id)
    try:
        return build_safe_zhihu_post(
            doc,
            post_type=payload.post_type,
            extra_question=payload.extra_question,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
