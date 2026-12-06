from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
import secrets
import time
from threading import Lock
from typing import Any
from urllib.parse import urlencode

import httpx
from fastapi import HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import config
from .auth import hash_password, new_id
from .orm import User

_discovery_cache: dict[str, dict[str, Any]] = {}
_discovery_lock = Lock()
_USERNAME_SAFE = re.compile(r"[^\w.\-\u3400-\u9fff]+", re.UNICODE)
STATE_COOKIE = "szzz_oidc_state"


def public_config() -> dict[str, Any]:
    return {
        "enabled": config.oidc_enabled(),
        "display_name": config.oidc_display_name(),
        "login_path": "/api/auth/sso/login",
    }


def authorization_url(request: Request, next_path: str = "/redact") -> tuple[str, str]:
    if not config.oidc_enabled():
        raise HTTPException(status_code=404, detail="OA 单点登录未配置")
    metadata = _discovery()
    endpoint = str(metadata.get("authorization_endpoint") or "")
    if not endpoint:
        raise HTTPException(status_code=502, detail="OA 身份服务缺少授权端点")
    redirect_uri = _redirect_uri(request)
    state = _sign_state(next_path)
    query = urlencode(
        {
            "client_id": config.oidc_client_id(),
            "response_type": "code",
            "scope": "openid profile email",
            "redirect_uri": redirect_uri,
            "state": state,
        }
    )
    return f"{endpoint}{'&' if '?' in endpoint else '?'}{query}", state


def authenticate_callback(
    db: Session,
    request: Request,
    *,
    code: str,
    state: str,
    state_cookie: str,
) -> tuple[User, str]:
    if not code:
        raise HTTPException(status_code=400, detail="OA 登录未返回授权码")
    if not state_cookie or not hmac.compare_digest(state_cookie, _state_cookie_value(state)):
        raise HTTPException(status_code=400, detail="OA 登录状态与当前浏览器不匹配")
    next_path = _verify_state(state)
    metadata = _discovery()
    token_endpoint = str(metadata.get("token_endpoint") or "")
    userinfo_endpoint = str(metadata.get("userinfo_endpoint") or "")
    if not token_endpoint or not userinfo_endpoint:
        raise HTTPException(status_code=502, detail="OA 身份服务配置不完整")
    data = {
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": _redirect_uri(request),
        "client_id": config.oidc_client_id(),
    }
    secret = config.oidc_client_secret()
    auth = None
    methods = set(metadata.get("token_endpoint_auth_methods_supported") or [])
    if secret and "client_secret_post" in methods and "client_secret_basic" not in methods:
        data["client_secret"] = secret
    elif secret:
        auth = (config.oidc_client_id(), secret)
    try:
        token_response = httpx.post(
            token_endpoint,
            data=data,
            auth=auth,
            timeout=15,
        )
        token_response.raise_for_status()
        token_payload = token_response.json()
        access_token = str(token_payload.get("access_token") or "")
        if not access_token:
            raise ValueError("missing access_token")
        user_response = httpx.get(
            userinfo_endpoint,
            headers={"Authorization": f"Bearer {access_token}"},
            timeout=15,
        )
        user_response.raise_for_status()
        claims = user_response.json()
    except (httpx.HTTPError, ValueError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=502, detail="OA 身份校验失败") from exc
    subject = str(claims.get("sub") or "").strip()
    if not subject:
        raise HTTPException(status_code=502, detail="OA 身份信息缺少用户标识")
    issuer = config.oidc_issuer()
    user = db.scalar(
        select(User).where(User.sso_issuer == issuer, User.sso_subject == subject)
    )
    if user is None:
        user = User(
            id=new_id(),
            username=_available_username(db, claims, subject),
            password_hash=hash_password(secrets.token_urlsafe(32)),
            display_name=_display_name(claims, subject),
            role="user",
            sso_issuer=issuer,
            sso_subject=subject,
        )
        db.add(user)
        db.flush()
    elif claims.get("name"):
        user.display_name = str(claims["name"]).strip()[:80] or user.display_name
    if user.disabled:
        raise HTTPException(status_code=403, detail="账号已被禁用")
    return user, next_path


def _discovery() -> dict[str, Any]:
    issuer = config.oidc_issuer()
    with _discovery_lock:
        cached = _discovery_cache.get(issuer)
    if cached:
        return cached
    try:
        response = httpx.get(
            f"{issuer}/.well-known/openid-configuration",
            timeout=10,
        )
        response.raise_for_status()
        metadata = response.json()
    except (httpx.HTTPError, ValueError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=502, detail="无法连接 OA 身份服务") from exc
    discovered_issuer = str(metadata.get("issuer") or "").rstrip("/")
    if discovered_issuer and discovered_issuer != issuer:
        raise HTTPException(status_code=502, detail="OA 身份服务签发方不匹配")
    with _discovery_lock:
        _discovery_cache[issuer] = metadata
    return metadata


def _redirect_uri(request: Request) -> str:
    return config.oidc_redirect_uri() or str(request.url_for("oidc_callback"))


def _sign_state(next_path: str) -> str:
    safe_next = next_path if next_path.startswith("/") and not next_path.startswith("//") else "/redact"
    payload = {
        "nonce": secrets.token_urlsafe(16),
        "iat": int(time.time()),
        "next": safe_next,
    }
    encoded = _b64(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    signature = _b64(
        hmac.new(config.secret_key().encode("utf-8"), encoded.encode("ascii"), hashlib.sha256).digest()
    )
    return f"{encoded}.{signature}"


def _verify_state(state: str) -> str:
    try:
        encoded, supplied = state.split(".", 1)
        expected = _b64(
            hmac.new(
                config.secret_key().encode("utf-8"),
                encoded.encode("ascii"),
                hashlib.sha256,
            ).digest()
        )
        if not hmac.compare_digest(supplied, expected):
            raise ValueError("signature")
        payload = json.loads(_unb64(encoded).decode("utf-8"))
        issued_at = int(payload.get("iat") or 0)
        if abs(int(time.time()) - issued_at) > 10 * 60:
            raise ValueError("expired")
        next_path = str(payload.get("next") or "/redact")
        if not next_path.startswith("/") or next_path.startswith("//"):
            raise ValueError("next")
        return next_path
    except (ValueError, TypeError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=400, detail="OA 登录状态已失效，请重新登录") from exc


def state_cookie_value(state: str) -> str:
    return _state_cookie_value(state)


def _state_cookie_value(state: str) -> str:
    return hashlib.sha256(state.encode("utf-8")).hexdigest()


def _available_username(db: Session, claims: dict[str, Any], subject: str) -> str:
    raw = str(
        claims.get("preferred_username")
        or claims.get("email")
        or claims.get("mobile")
        or subject
    ).strip()
    if "@" in raw:
        raw = raw.split("@", 1)[0]
    base = _USERNAME_SAFE.sub("_", raw).strip("._-")[:48]
    if len(base) < 2:
        base = hashlib.sha256(subject.encode("utf-8")).hexdigest()[:12]
    base = f"oa_{base}"[:58]
    candidate = base
    suffix = 1
    while db.scalar(select(User.id).where(User.username == candidate)):
        suffix += 1
        candidate = f"{base[:56]}_{suffix}"
    return candidate


def _display_name(claims: dict[str, Any], subject: str) -> str:
    value = str(
        claims.get("name")
        or claims.get("nickname")
        or claims.get("preferred_username")
        or subject
    ).strip()
    return value[:80] or ("SSO user" if config.is_global_region() else "OA 用户")


def _b64(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).decode("ascii").rstrip("=")


def _unb64(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))
