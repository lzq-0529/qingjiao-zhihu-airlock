from __future__ import annotations

from hmac import compare_digest
import re
from threading import Lock
from time import monotonic

from fastapi import APIRouter, Cookie, Depends, HTTPException, Query, Request, Response
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ...core import config
from ...analytics import site_analytics
from ...core.audit import record
from ...core.auth import (
    clear_session_cookie,
    create_session,
    current_user,
    hash_password,
    new_id,
    set_session_cookie,
    user_public,
    verify_password,
)
from ...core.db import get_db
from ...core.guest import (
    check_create_limit,
    create_guest,
    delete_user_data,
    guest_ttl,
    is_guest,
    move_documents,
    purge_expired_guests_throttled,
    session_user,
)
from ...core.orm import AppSetting, Session as SessionRow, User
from ...core.oidc import STATE_COOKIE, authenticate_callback, authorization_url, state_cookie_value

router = APIRouter(prefix="/api/auth", tags=["auth"])
_LOGIN_WINDOW_SECONDS = 10 * 60
_LOGIN_MAX_FAILURES = 10
_login_failures: dict[str, list[float]] = {}
_login_failure_lock = Lock()


class RegisterPayload(BaseModel):
    email: str = Field(default="", max_length=254)
    password: str = Field(min_length=6, max_length=128)
    display_name: str = ""
    marketing_opt_in: bool = False
    # Accounts sign in with their email; a separate username is optional and defaults to it.
    username: str = Field(default="", max_length=64)


class LoginPayload(BaseModel):
    email: str = Field(default="", max_length=254)
    username: str = Field(default="", max_length=254)
    password: str = Field(min_length=1, max_length=128)


_EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)+$")


def normalize_email(value: str) -> str:
    email = str(value or "").strip().lower()
    if not _EMAIL_RE.fullmatch(email) or len(email) > 254 or ".." in email:
        raise HTTPException(status_code=400, detail="请填写有效的邮箱地址")
    return email


def _find_account(db: Session, identifier: str) -> User | None:
    """Members sign in with their email; accounts made before email sign-up keep their username."""
    value = identifier.strip()
    if "@" in value:
        user = db.scalar(select(User).where(User.email == value.lower()))
        if user is not None:
            return user
    return db.scalar(select(User).where(User.username == value))


def _registration_open(db: Session) -> bool:
    row = db.get(AppSetting, "registration_open")
    return (not config.production_mode()) if row is None else row.value != "0"


def _login_key(request: Request, username: str) -> str:
    host = request.client.host if request.client else "unknown"
    return f"{host}:{username.casefold()}"


def _check_login_limit(key: str) -> None:
    cutoff = monotonic() - _LOGIN_WINDOW_SECONDS
    with _login_failure_lock:
        attempts = [stamp for stamp in _login_failures.get(key, []) if stamp >= cutoff]
        _login_failures[key] = attempts
        if len(attempts) >= _LOGIN_MAX_FAILURES:
            raise HTTPException(status_code=429, detail="登录失败次数过多，请稍后再试")


def _record_login_failure(key: str) -> None:
    with _login_failure_lock:
        _login_failures.setdefault(key, []).append(monotonic())


def _clear_login_failures(key: str) -> None:
    with _login_failure_lock:
        _login_failures.pop(key, None)


def _merge_guest(db: Session, guest: User | None, user: User) -> int:
    """Move a guest's trial documents into the account they just signed in to."""
    if not is_guest(guest) or guest.id == user.id:
        return 0
    moved = move_documents(db, guest, user)
    delete_user_data(db, guest)
    record(db, user_id=user.id, action="guest_merge", target_type="guest", target_id=guest.id, detail=str(moved))
    return moved


@router.post("/guest")
def start_guest(
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    token: str | None = Cookie(default=None, alias=config.SESSION_COOKIE),
):
    existing = session_user(db, token)
    if existing is not None:
        return user_public(existing)
    if config.desktop_key():
        # The desktop app has one local user; signing out must not turn it into a limited trial.
        user = _desktop_user(db)
        set_session_cookie(response, create_session(db, user))
        return user_public(user)
    if not _registration_open(db) and not config.hackathon_open_demo():
        raise HTTPException(status_code=403, detail="当前未开放试用，请登录")
    # Rendering crawlers (Googlebot runs the page) would otherwise get a guest account each visit.
    if not config.hackathon_open_demo() and site_analytics.is_bot(str(request.headers.get("user-agent") or "")):
        raise HTTPException(status_code=403, detail="当前未开放试用，请登录")
    purge_expired_guests_throttled(db)
    check_create_limit(request.client.host if request.client else "unknown")
    user = create_guest(db)
    session_token = create_session(db, user, guest_ttl())
    set_session_cookie(response, session_token, guest_ttl())
    record(db, user_id=user.id, action="guest_start", target_type="user", target_id=user.id)
    db.commit()
    return user_public(user)


@router.post("/register")
def register(
    payload: RegisterPayload,
    response: Response,
    db: Session = Depends(get_db),
    token: str | None = Cookie(default=None, alias=config.SESSION_COOKIE),
):
    if not _registration_open(db):
        raise HTTPException(status_code=403, detail="当前未开放注册")
    email = normalize_email(payload.email)
    username = payload.username.strip() or email
    if len(username) < 2:
        raise HTTPException(status_code=400, detail="用户名去除空格后至少两位")
    if username.casefold().startswith("guest-"):
        raise HTTPException(status_code=400, detail="用户名不能以 guest- 开头")
    if db.scalar(select(User).where((User.email == email) | (User.username == email))):
        raise HTTPException(status_code=400, detail="这个邮箱已经注册过，请直接登录")
    if db.scalar(select(User).where(User.username == username)):
        raise HTTPException(status_code=400, detail="用户名已被使用")
    display_name = payload.display_name.strip() or email.split("@", 1)[0]
    guest = session_user(db, token)
    if is_guest(guest):
        # Converting in place keeps every trial document, map and review decision.
        user = guest
        user.username = username
        user.email = email
        user.marketing_opt_in = payload.marketing_opt_in
        user.password_hash = hash_password(payload.password)
        user.display_name = display_name
        user.role = "user"
        for row in db.scalars(select(SessionRow).where(SessionRow.user_id == user.id)):
            db.delete(row)
        db.flush()
        action = "register_from_guest"
    else:
        user = User(
            id=new_id(),
            username=username,
            email=email,
            marketing_opt_in=payload.marketing_opt_in,
            password_hash=hash_password(payload.password),
            display_name=display_name,
            role="user",
        )
        db.add(user)
        db.flush()
        action = "register"
    session_token = create_session(db, user)
    set_session_cookie(response, session_token)
    record(db, user_id=user.id, action=action, target_type="user", target_id=user.id)
    db.commit()
    return user_public(user)


@router.post("/login")
def login(
    payload: LoginPayload,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    token: str | None = Cookie(default=None, alias=config.SESSION_COOKIE),
):
    identifier = (payload.email or payload.username).strip()
    if not identifier:
        raise HTTPException(status_code=400, detail="请填写邮箱")
    key = _login_key(request, identifier)
    _check_login_limit(key)
    user = _find_account(db, identifier)
    if user is None or not verify_password(payload.password, user.password_hash):
        _record_login_failure(key)
        raise HTTPException(status_code=400, detail="邮箱或密码错误")
    if user.disabled:
        raise HTTPException(status_code=403, detail="账号已被禁用")
    _clear_login_failures(key)
    merged = _merge_guest(db, session_user(db, token), user)
    session_token = create_session(db, user)
    set_session_cookie(response, session_token)
    record(db, user_id=user.id, action="login", target_type="user", target_id=user.id)
    db.commit()
    return {**user_public(user), "merged_documents": merged}


@router.get("/sso/login")
def oidc_login(request: Request, next_path: str = Query(default="/redact", alias="next")):
    url, state = authorization_url(request, next_path)
    response = RedirectResponse(url, status_code=302)
    response.set_cookie(
        STATE_COOKIE,
        state_cookie_value(state),
        httponly=True,
        secure=config.cookie_secure(),
        samesite="lax",
        max_age=10 * 60,
        path="/api/auth/sso",
    )
    return response


@router.get("/sso/callback", name="oidc_callback")
def oidc_callback(
    request: Request,
    code: str = "",
    state: str = "",
    error: str = "",
    db: Session = Depends(get_db),
):
    if error:
        raise HTTPException(status_code=400, detail="OA 登录已取消或被拒绝")
    user, next_path = authenticate_callback(
        db,
        request,
        code=code,
        state=state,
        state_cookie=request.cookies.get(STATE_COOKIE, ""),
    )
    response = RedirectResponse(next_path, status_code=302)
    response.delete_cookie(STATE_COOKIE, path="/api/auth/sso")
    _merge_guest(db, session_user(db, request.cookies.get(config.SESSION_COOKIE)), user)
    token = create_session(db, user)
    set_session_cookie(response, token)
    record(db, user_id=user.id, action="login_sso", target_type="user", target_id=user.id)
    return response


def _desktop_user(db: Session) -> User:
    user = db.scalar(select(User).where(User.username == config.admin_username()))
    if user is None or user.disabled:
        raise HTTPException(status_code=403, detail="本机账号不可用")
    return user


@router.get("/desktop")
def desktop_sign_in(key: str = "", db: Session = Depends(get_db)):
    expected = config.desktop_key()
    if not expected or not compare_digest(key.encode("utf-8"), expected.encode("utf-8")):
        raise HTTPException(status_code=404, detail="Not Found")
    user = _desktop_user(db)
    response = RedirectResponse("/redact", status_code=303)
    set_session_cookie(response, create_session(db, user))
    record(db, user_id=user.id, action="login_desktop", target_type="user", target_id=user.id)
    return response


@router.post("/logout")
def logout(
    response: Response,
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
):
    for row in db.scalars(select(SessionRow).where(SessionRow.user_id == user.id)):
        db.delete(row)
    clear_session_cookie(response)
    record(db, user_id=user.id, action="logout", target_type="user", target_id=user.id)
    return {"ok": True}


@router.get("/me")
def me(user: User = Depends(current_user)):
    return user_public(user)
