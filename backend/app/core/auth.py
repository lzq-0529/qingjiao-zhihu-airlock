from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from fastapi import Cookie, Depends, HTTPException, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import config
from .db import get_db
from .orm import Session as SessionRow
from .orm import User


def new_id() -> str:
    return str(uuid4())


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("ascii"), 390000)
    return f"pbkdf2${salt}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, salt, digest = stored.split("$", 2)
    except ValueError:
        return False
    if scheme != "pbkdf2":
        return False
    check = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("ascii"), 390000)
    return hmac.compare_digest(check.hex(), digest)


def hash_token(token: str) -> str:
    return hashlib.sha256(f"{config.secret_key()}:{token}".encode("utf-8")).hexdigest()


def as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


def create_session(db: Session, user: User, lifetime: timedelta | None = None) -> str:
    token = secrets.token_urlsafe(32)
    db.add(
        SessionRow(
            id=new_id(),
            user_id=user.id,
            token_hash=hash_token(token),
            expires_at=datetime.now(timezone.utc) + (lifetime or timedelta(days=config.SESSION_DAYS)),
        )
    )
    db.flush()
    return token


def set_session_cookie(response: Response, token: str, lifetime: timedelta | None = None) -> None:
    response.set_cookie(
        key=config.SESSION_COOKIE,
        value=token,
        httponly=True,
        samesite="lax",
        secure=config.cookie_secure(),
        max_age=int((lifetime or timedelta(days=config.SESSION_DAYS)).total_seconds()),
        path="/",
    )


def clear_session_cookie(response: Response) -> None:
    response.delete_cookie(config.SESSION_COOKIE, path="/")


def user_public(user: User) -> dict:
    return {
        "id": user.id,
        "username": user.username,
        "email": user.email or "",
        "display_name": user.display_name or user.username,
        "role": user.role,
    }


def current_user(
    db: Session = Depends(get_db),
    token: str | None = Cookie(default=None, alias=config.SESSION_COOKIE),
) -> User:
    if not token:
        raise HTTPException(status_code=401, detail="请先登录")
    row = db.scalar(select(SessionRow).where(SessionRow.token_hash == hash_token(token)))
    if row is None or as_utc(row.expires_at) < datetime.now(timezone.utc):
        raise HTTPException(status_code=401, detail="登录已过期，请重新登录")
    user = db.get(User, row.user_id)
    if user is None or user.disabled:
        raise HTTPException(status_code=401, detail="账号不可用")
    return user


def current_admin(user: User = Depends(current_user)) -> User:
    if user.role != "admin":
        raise HTTPException(status_code=403, detail="需要管理员权限")
    return user
