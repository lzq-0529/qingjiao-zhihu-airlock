"""FastAPI router exposing Zhihu Hackathon S3 Privacy Airlock endpoints."""
from __future__ import annotations

import re
import secrets
import time
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from ...core.db import get_db
from ...core.orm import Document, User, UserRedactionPreference
from ...domain.models import EntityItem, RedactionMap
from ...domain.redaction_mode import render_text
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
    run_zhida_airlock_audit,
)
from ..deps import scoped_user

router = APIRouter(prefix="/api/zhihu", tags=["zhihu"])

# Public ISO cross-border format supplement so bilingual OEM / RFQ samples always redact IBAN/SWIFT/USD/PO/VAT
_IBAN_RE = re.compile(r"(?<![A-Z0-9])([A-Z]{2}\d{2}(?:[ ]?[A-Z0-9]{4}){2,7}(?:[ ]?[A-Z0-9]{1,4})?)(?![A-Z0-9])")
_SWIFT_RE = re.compile(r"(?i)(?:SWIFT(?:\s*/\s*BIC)?|BIC)\s*(?:Code|码|代码)?\s*[:：#]?\s*([A-Z]{4}[A-Z]{2}[A-Z0-9]{2}(?:[A-Z0-9]{3})?)\b")
_USD_PRICE_RE = re.compile(
    r"(?<![A-Za-z0-9])(?:(?:USD|EUR|GBP|HKD|US\$|€|£)\s*\d{1,3}(?:,\d{3})*(?:\.\d{1,2})?(?:\s*/\s*(?:unit|pcs?|set|kg))?)(?![A-Za-z0-9])"
)
_TRADE_NO_RE = re.compile(r"(?<![A-Za-z0-9])(?:PO|BL|B/L|INV|AWB)-[A-Z0-9]{2,14}(?:-[A-Z0-9]{2,12})?(?![A-Za-z0-9])")
_EU_VAT_RE = re.compile(r"(?i)VAT\s*(?:No\.?|ID)?\s*[:：#]?\s*([A-Z]{2}\d{8,12})\b")
_EN_CORP_RE = re.compile(r"\b([A-Z][A-Za-z0-9&.-]*(?:\s+[A-Z][A-Za-z0-9&.-]*){0,5}\s+(?:GmbH|LLC|Inc\.?|Ltd\.?|Co\.,?\s*Ltd\.?|Corp\.?))\b")
_EN_NAME_CTX_RE = re.compile(r"(?i)(?:From|To|Dear|采购总监|Director|由)\s*[:：]?\s*([A-Z][a-z]{1,20}\s+[A-Z][a-z]{1,20})\b")
_INTL_PHONE_RE = re.compile(r"(?<!\w)\+(?:86|852|1|44|49|33|31|65|81|82)(?:[\s-]?\d{1,4})(?:[\s-]?\d{2,5}){2,4}(?!\d)")

_IBAN_LENS = {"DE": 22, "GB": 22, "FR": 27, "NL": 18, "ES": 24, "IT": 27, "BE": 16, "AT": 20, "CH": 21}


def _valid_iban(raw: str) -> bool:
    compact = raw.replace(" ", "").upper()
    expected = _IBAN_LENS.get(compact[:2])
    if not expected or len(compact) != expected:
        return False
    rearranged = compact[4:] + compact[:4]
    expanded = "".join(str(ord(ch) - 55) if ch.isalpha() else ch for ch in rearranged)
    try:
        return int(expanded) % 97 == 1
    except ValueError:
        return False


def _supplement_crossborder_entities(text: str, existing_items: list[EntityItem]) -> list[EntityItem]:
    """Augment China/Global engine detection with ISO cross-border trade fields (IBAN/SWIFT/USD/PO/VAT/EN corp)."""
    extra: list[EntityItem] = []

    def _add(start: int, end: int, entity_type: str, rule_id: str) -> None:
        if any(start < e.end and e.start < end for e in existing_items) or any(
            start < e.end and e.start < end for e in extra
        ):
            return
        snippet = text[start:end]
        if not snippet.strip():
            return
        extra.append(
            EntityItem(
                id=f"{entity_type}_XB_{len(extra) + 1:04d}",
                original_text=snippet,
                redacted_text="",
                entity_type=entity_type,
                source="crossborder-iso",
                confidence=0.98,
                start=start,
                end=end,
                rule_id=rule_id,
            )
        )

    for m in _IBAN_RE.finditer(text):
        val = m.group(1).strip()
        if _valid_iban(val):
            _add(m.start(1), m.start(1) + len(val), "BANK_ACCOUNT", "iso13616_iban")
    for m in _SWIFT_RE.finditer(text):
        _add(m.start(1), m.end(1), "BANK_ACCOUNT", "iso9362_swift")
    for m in _USD_PRICE_RE.finditer(text):
        val = m.group(0).strip()
        _add(m.start(), m.start() + len(val), "MONEY", "crossborder_price")
    for m in _TRADE_NO_RE.finditer(text):
        _add(m.start(), m.end(), "OTHER_NUMBER", "crossborder_trade_no")
    for m in _EU_VAT_RE.finditer(text):
        _add(m.start(1), m.end(1), "TAX_ID", "eu_vat")
    for m in _EN_CORP_RE.finditer(text):
        val = m.group(1).strip()
        _add(m.start(1), m.start(1) + len(val), "ORGANIZATION", "crossborder_en_org")
    for m in _EN_NAME_CTX_RE.finditer(text):
        val = m.group(1).strip()
        if val.lower() not in {"long beach", "quality chargeback", "california prop", "payment term"}:
            _add(m.start(1), m.start(1) + len(val), "PERSON", "crossborder_en_person")
    for m in _INTL_PHONE_RE.finditer(text):
        val = m.group(0).strip()
        if 9 <= sum(ch.isdigit() for ch in val) <= 15:
            _add(m.start(), m.start() + len(val), "PHONE", "e164_phone")
    return extra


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


_OAUTH_COOKIE = "zhihu_oauth_sid"
_OAUTH_SESSIONS: dict[str, dict[str, Any]] = {}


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
def zhihu_oauth_login():
    oauth_cfg = get_oauth_config()
    if not oauth_cfg.configured:
        raise HTTPException(
            status_code=501,
            detail="知乎 OAuth 尚未配置 app_id/app_key；黑客松演示模式已默认免登录直达完整体验。",
        )
    state = secrets.token_urlsafe(18)
    return RedirectResponse(url=oauth_cfg.authorize_url(state=state))


@router.get("/oauth/callback")
def zhihu_oauth_callback(
    request: Request,
    authorization_code: str | None = Query(default=None),
    code: str | None = Query(default=None),
    format: str | None = Query(default=None),
):
    auth_code = (authorization_code or code or "").strip()
    if not auth_code:
        raise HTTPException(status_code=422, detail="缺少知乎 OAuth 授权码（authorization_code / code）")
    oauth_cfg = get_oauth_config()
    if not oauth_cfg.configured:
        return {"ok": False, "detail": "收到知乎 OAuth 授权码，但服务端未配置 app_id/app_key。"}
    try:
        token_data = exchange_authorization_code(oauth_cfg, auth_code)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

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

    is_secure = request.url.scheme == "https" or (request.headers.get("x-forwarded-proto") or "").lower() == "https"
    wants_json = format == "json" or "application/json" in (request.headers.get("accept") or "").lower()
    if wants_json:
        resp: Response = Response(
            content='{"ok": true, "message": "知乎 OAuth 授权成功。"}',
            media_type="application/json",
        )
    else:
        resp = RedirectResponse(url="/zhihu-audit?zhihu_oauth=ok", status_code=302)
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


@router.get("/samples")
def list_samples():
    return {
        "samples": [
            {
                "id": s["id"],
                "title": s["title"],
                "filename": s["filename"],
                "category": s["category"],
                "description": s["description"],
                "recommended_focus": s["recommended_focus"],
            }
            for s in HACKATHON_SAMPLES
        ]
    }


@router.post("/samples/{sample_id}/load")
def load_sample_into_workbench(
    sample_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(scoped_user),
):
    """Ingest a 100% fictional S3 Cross-Border sample through Qingjiao's production engine."""
    sample = get_sample(sample_id)
    if sample is None:
        raise HTTPException(status_code=404, detail="未找到对应的黑客松样稿")

    text = sample["text"]
    filename = sample["filename"]
    doc = docs.create_from_upload(db, user, filename, text.encode("utf-8"), kind="source")

    pref = db.get(UserRedactionPreference, user.id)
    enable_raner = bool(pref.enable_raner) if pref is not None else False
    sample_entity_types = [
        "PERSON", "ORGANIZATION", "ORGANIZATION_SHORT", "ADDRESS", "PHONE", "EMAIL",
        "ID_CARD", "BANK_ACCOUNT", "CASE_NUMBER", "USCC", "LAWYER_LICENSE",
        "OTHER_NUMBER", "TAX_ID", "MONEY", "IP",
    ]
    try:
        redacted = engine.redact_text_payload(
            {
                "text": text,
                "source_file": filename,
                "enable_raner": enable_raner,
                "entity_types": sample_entity_types,
                "mode": "placeholder",
            }
        )
    except Exception:
        # Fallback cleanly to deterministic rule engine if local NER weights aren't downloaded yet
        redacted = engine.redact_text_payload(
            {
                "text": text,
                "source_file": filename,
                "enable_raner": False,
                "entity_types": sample_entity_types,
                "mode": "placeholder",
            }
        )

    base_map = RedactionMap.from_dict(redacted["redaction_map"])
    extra_items = _supplement_crossborder_entities(text, list(base_map.items))
    if extra_items:
        merged_items = sorted([*base_map.items, *extra_items], key=lambda item: (item.start, -(item.end - item.start)))
        redacted_text, final_map = redact_text_with_items(
            text,
            merged_items,
            source_file=filename,
            entity_types=sample_entity_types,
            pure_model=False,
        )
        final_map.redaction_mode = "placeholder"
        redacted["redacted_text"] = render_text(text, final_map.items, "placeholder")
        redacted["redaction_map"] = final_map.to_dict()

    docs.apply_workspace(
        db,
        doc,
        {
            "name": filename,
            "sourceText": text,
            "redactedText": redacted["redacted_text"],
            "redactionMap": redacted["redaction_map"],
            "redactionHints": redacted.get("redaction_hints", []),
        },
    )
    db.commit()
    db.refresh(doc)
    return {
        "document": docs.to_workbench(doc, views=docs.GRID_VIEW_KEYS),
        "sample": {
            "id": sample["id"],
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
