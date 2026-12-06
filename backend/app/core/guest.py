"""Try-before-you-register: anonymous guest accounts.

A visitor who opens the workbench without an account gets a throwaway ``guest``
user, so every per-user code path keeps working unchanged. Guests can upload,
recognise, review and preview; taking a result away (exports, archives, chat)
needs an account. Registering converts the guest in place; logging in to an
existing account moves the guest's documents there. Guests that never convert
are deleted with their files after ``guest_ttl()``.
"""

from __future__ import annotations

import os
import secrets
import shutil
from datetime import datetime, timedelta, timezone
from threading import Lock
from time import monotonic

from fastapi import Depends, HTTPException
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from . import config
from .auth import as_utc, current_user, hash_token, new_id
from .orm import (
    AuditLog,
    BlacklistEntry,
    ChatThread,
    CustomEntityCategoryRow,
    CustomEntityTypeRow,
    Document,
    LexiconEntry,
    OnlineUploadUsage,
    PendingDocumentSave,
    Session as SessionRow,
    User,
    UserRedactionPreference,
    WhitelistEntry,
)

GUEST_ROLE = "guest"
REGISTER_REQUIRED_HEADER = "X-Szzz-Register-Required"
DESKTOP_REQUIRED_HEADER = "X-Szzz-Desktop-Required"
_REGISTER_REQUIRED_MESSAGE = "注册或登录后才能使用这个功能，试用期间处理的文件会一并保留"

_CREATE_WINDOW_SECONDS = 60 * 60
_CREATE_MAX_PER_WINDOW = 30
_created_by_host: dict[str, list[float]] = {}
_create_lock = Lock()

_PURGE_INTERVAL_SECONDS = 10 * 60
_last_purge = 0.0
_purge_lock = Lock()


def _env_int(name: str, default: int) -> int:
    try:
        return max(1, int(os.environ.get(name) or default))
    except ValueError:
        return default


def guest_ttl() -> timedelta:
    return timedelta(hours=_env_int("SZZZ_GUEST_TTL_HOURS", 24))


def guest_max_documents() -> int:
    default = 12 if config.hackathon_open_demo() else 3
    return _env_int("SZZZ_GUEST_MAX_DOCUMENTS", default)


def member_max_documents() -> int:
    default = 20 if config.hackathon_open_demo() else 3
    return _env_int("SZZZ_MEMBER_MAX_DOCUMENTS", default)


def guest_max_upload_bytes() -> int:
    return _env_int("SZZZ_GUEST_MAX_UPLOAD_MB", 20) * 1024 * 1024


def is_guest(user: User | None) -> bool:
    return bool(user is not None and user.role == GUEST_ROLE)


def register_required() -> HTTPException:
    return HTTPException(
        status_code=403,
        detail=_REGISTER_REQUIRED_MESSAGE,
        headers={REGISTER_REQUIRED_HEADER: "1"},
    )


def member_user(user: User = Depends(current_user)) -> User:
    """Like current_user, but guests are asked to register first unless open hackathon demo mode is enabled."""
    if is_guest(user) and not config.hackathon_open_demo():
        raise register_required()
    return user


def session_user(db: Session, token: str | None) -> User | None:
    if not token:
        return None
    row = db.scalar(select(SessionRow).where(SessionRow.token_hash == hash_token(token)))
    if row is None or as_utc(row.expires_at) < datetime.now(timezone.utc):
        return None
    user = db.get(User, row.user_id)
    if user is None or user.disabled:
        return None
    return user


def check_create_limit(host: str) -> None:
    cutoff = monotonic() - _CREATE_WINDOW_SECONDS
    with _create_lock:
        stamps = [stamp for stamp in _created_by_host.get(host, []) if stamp >= cutoff]
        if len(stamps) >= _CREATE_MAX_PER_WINDOW:
            _created_by_host[host] = stamps
            raise HTTPException(status_code=429, detail="试用次数过多，请稍后再试或直接注册")
        stamps.append(monotonic())
        _created_by_host[host] = stamps


def create_guest(db: Session) -> User:
    user = User(
        id=new_id(),
        username=f"guest-{secrets.token_hex(8)}",
        # Not a pbkdf2 hash, so no password ever matches it.
        password_hash="!guest",
        display_name="Guest" if config.is_global_region() else "访客",
        role=GUEST_ROLE,
    )
    db.add(user)
    db.flush()
    return user


def enforce_upload_limits(
    db: Session,
    user: User,
    size: int,
    *,
    parent_id: str | None = None,
    kind: str = "source",
) -> dict[str, int] | None:
    if is_guest(user):
        limit = guest_max_upload_bytes()
        if size > limit:
            raise HTTPException(
                status_code=400,
                detail=f"试用期间单个文件不能超过 {limit // (1024 * 1024)}MB，注册后可上传更大的文件",
                headers={REGISTER_REQUIRED_HEADER: "1"},
            )
    if getattr(user, "role", "") == "admin" or config.desktop_edition():
        return
    # Only a restored output attached to an owned source is derived work. Other
    # kinds, or a supplied parent_id on a source upload, cannot bypass the quota.
    if parent_id and kind == "restored":
        return
    from .upload_quota import reserve_upload

    max_docs = guest_max_documents() if is_guest(user) else member_max_documents()
    used = reserve_upload(db, user.id, max_docs)
    if used is None:
        raise HTTPException(
            status_code=403,
            detail=f"在线体验版每个账号累计可上传或新建 {max_docs} 份文件，删除文件不会恢复额度。继续上传请下载「青椒智能脱敏」客户端；已有文件仍可查看和处理。",
            headers={DESKTOP_REQUIRED_HEADER: "1", "X-Szzz-Upload-Limit": str(max_docs)},
        )
    return {"used": used, "limit": max_docs, "remaining": max(0, max_docs - used)}


def move_documents(db: Session, source: User, target: User) -> int:
    """Hand every document, lexicon entry, dictionary entry, custom type and preference of ``source`` to ``target``."""
    from .upload_quota import merge_usage

    merge_usage(db, source.id, target.id)
    rows = db.scalars(select(Document).where(Document.user_id == source.id)).all()
    files_root = config.files_dir()
    source_prefix = f"{source.id}/"
    for doc in rows:
        old_dir = files_root / source.id / doc.id
        if old_dir.is_dir():
            new_dir = files_root / target.id / doc.id
            new_dir.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(old_dir), str(new_dir))
        if doc.storage_path and doc.storage_path.replace("\\", "/").startswith(source_prefix):
            doc.storage_path = f"{target.id}/{doc.storage_path.replace(chr(92), '/')[len(source_prefix):]}"
        doc.user_id = target.id
    db.flush()
    db.execute(update(PendingDocumentSave).where(PendingDocumentSave.user_id == source.id)
               .values(user_id=target.id))
    target_tokens = set(db.scalars(select(LexiconEntry.redacted_text).where(LexiconEntry.user_id == target.id)).all())
    for lex_row in db.scalars(select(LexiconEntry).where(LexiconEntry.user_id == source.id)).all():
        if lex_row.redacted_text not in target_tokens:
            lex_row.user_id = target.id
            target_tokens.add(lex_row.redacted_text)

    # Migrate non-conflicting WhitelistEntry and BlacklistEntry rows
    target_wl_keys = {
        (row.normalized_value, row.entity_type)
        for row in db.scalars(select(WhitelistEntry).where(WhitelistEntry.user_id == target.id)).all()
    }
    for wl_row in db.scalars(select(WhitelistEntry).where(WhitelistEntry.user_id == source.id)).all():
        key = (wl_row.normalized_value, wl_row.entity_type)
        if key not in target_wl_keys:
            wl_row.user_id = target.id
            target_wl_keys.add(key)

    target_bl_keys = {
        (row.normalized_value, row.entity_type)
        for row in db.scalars(select(BlacklistEntry).where(BlacklistEntry.user_id == target.id)).all()
    }
    for bl_row in db.scalars(select(BlacklistEntry).where(BlacklistEntry.user_id == source.id)).all():
        key = (bl_row.normalized_value, bl_row.entity_type)
        if key not in target_bl_keys:
            bl_row.user_id = target.id
            target_bl_keys.add(key)

    # Migrate CustomEntityCategoryRow and CustomEntityTypeRow
    target_cat_by_name = {
        row.name: row.id
        for row in db.scalars(select(CustomEntityCategoryRow).where(CustomEntityCategoryRow.user_id == target.id)).all()
    }
    cat_id_map: dict[str, str] = {}
    for cat_row in db.scalars(select(CustomEntityCategoryRow).where(CustomEntityCategoryRow.user_id == source.id)).all():
        if cat_row.name in target_cat_by_name:
            cat_id_map[cat_row.id] = target_cat_by_name[cat_row.name]
        else:
            cat_row.user_id = target.id
            target_cat_by_name[cat_row.name] = cat_row.id
            cat_id_map[cat_row.id] = cat_row.id

    target_type_names = set(
        db.scalars(select(CustomEntityTypeRow.name).where(CustomEntityTypeRow.user_id == target.id)).all()
    )
    target_type_codes = set(
        db.scalars(select(CustomEntityTypeRow.code).where(CustomEntityTypeRow.user_id == target.id)).all()
    )
    for ct_row in db.scalars(select(CustomEntityTypeRow).where(CustomEntityTypeRow.user_id == source.id)).all():
        if ct_row.name not in target_type_names and ct_row.code not in target_type_codes:
            if ct_row.category_id and ct_row.category_id in cat_id_map:
                ct_row.category_id = cat_id_map[ct_row.category_id]
            ct_row.user_id = target.id
            target_type_names.add(ct_row.name)
            target_type_codes.add(ct_row.code)

    # Migrate UserRedactionPreference if target does not yet have one
    source_pref = db.get(UserRedactionPreference, source.id)
    target_pref = db.get(UserRedactionPreference, target.id)
    if source_pref is not None and target_pref is None:
        db.add(
            UserRedactionPreference(
                user_id=target.id,
                default_entity_types_json=source_pref.default_entity_types_json,
                default_extra_rule_ids_json=source_pref.default_extra_rule_ids_json,
                enable_raner=source_pref.enable_raner,
                enable_ocr=source_pref.enable_ocr,
                seal_region_enabled=source_pref.seal_region_enabled,
                signature_region_enabled=source_pref.signature_region_enabled,
                qrcode_region_enabled=source_pref.qrcode_region_enabled,
                logo_region_enabled=source_pref.logo_region_enabled,
            )
        )
        db.delete(source_pref)

    db.flush()
    return len(rows)


def delete_user_data(db: Session, user: User) -> None:
    """Remove a user and everything keyed by them. Only used for guests."""
    from ..services.document_service import delete_document

    for thread in db.scalars(select(ChatThread).where(ChatThread.user_id == user.id)).all():
        db.delete(thread)
    db.flush()
    top_level = db.scalars(
        select(Document.id).where(Document.user_id == user.id, Document.parent_id.is_(None))
    ).all()
    for document_id in top_level:
        delete_document(db, user.id, document_id)
    db.flush()
    # Anything left is a child whose parent sits outside this user; nothing else points at it.
    for doc in db.scalars(select(Document).where(Document.user_id == user.id)).all():
        db.delete(doc)
    for model in (
        PendingDocumentSave,
        OnlineUploadUsage,
        LexiconEntry,
        WhitelistEntry,
        BlacklistEntry,
        UserRedactionPreference,
        CustomEntityTypeRow,
        CustomEntityCategoryRow,
        SessionRow,
    ):
        for row in db.scalars(select(model).where(model.user_id == user.id)).all():
            db.delete(row)
    db.flush()
    db.execute(update(AuditLog).where(AuditLog.user_id == user.id).values(user_id=None))
    shutil.rmtree(config.files_dir() / user.id, ignore_errors=True)
    db.delete(user)
    db.flush()


def purge_expired_guests(db: Session, *, now: datetime | None = None) -> int:
    cutoff = (now or datetime.now(timezone.utc)) - guest_ttl()
    expired = [
        user
        for user in db.scalars(select(User).where(User.role == GUEST_ROLE)).all()
        if user.created_at is None or as_utc(user.created_at) < cutoff
    ]
    for user in expired:
        delete_user_data(db, user)
    return len(expired)


def purge_expired_guests_throttled(db: Session) -> None:
    global _last_purge
    with _purge_lock:
        if monotonic() - _last_purge < _PURGE_INTERVAL_SECONDS and _last_purge:
            return
        _last_purge = monotonic()
    purge_expired_guests(db)
