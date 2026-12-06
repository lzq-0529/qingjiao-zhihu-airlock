"""Zhihu OAuth 2.0 Authorization Code integration (developer.zhihu.com / Hackathon S3)."""
from __future__ import annotations

import os
import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode

import httpx

AUTHORIZE_ENDPOINT = "https://openapi.zhihu.com/authorize"
TOKEN_ENDPOINT = "https://openapi.zhihu.com/access_token"
USER_PROFILE_ENDPOINT = "https://openapi.zhihu.com/user"


@dataclass(frozen=True)
class ZhihuOAuthConfig:
    app_id: str
    app_key: str
    redirect_uri: str

    @property
    def configured(self) -> bool:
        return bool(self.app_id and self.app_key and self.redirect_uri)

    def authorize_url(self, *, state: str | None = None) -> str:
        params: dict[str, str] = {
            "redirect_uri": self.redirect_uri,
            "app_id": self.app_id,
            "response_type": "code",
        }
        if state:
            params["state"] = state
        return f"{AUTHORIZE_ENDPOINT}?{urlencode(params)}"


def get_oauth_config() -> ZhihuOAuthConfig:
    return ZhihuOAuthConfig(
        app_id=os.environ.get("ZHIHU_OAUTH_APP_ID", "").strip(),
        app_key=os.environ.get("ZHIHU_OAUTH_APP_KEY", "").strip(),
        redirect_uri=os.environ.get("ZHIHU_OAUTH_REDIRECT_URI", "").strip(),
    )


def exchange_authorization_code(
    config: ZhihuOAuthConfig,
    authorization_code: str,
    *,
    timeout: float = 15.0,
) -> dict[str, Any]:
    if not config.configured:
        raise ValueError("Zhihu OAuth app_id / app_key / redirect_uri are not configured")

    form_data = {
        "app_id": config.app_id,
        "app_key": config.app_key,
        "grant_type": "authorization_code",
        "redirect_uri": config.redirect_uri,
        "code": authorization_code,
    }
    with httpx.Client(timeout=timeout) as client:
        resp = client.post(
            TOKEN_ENDPOINT,
            data=form_data,
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
    if resp.status_code >= 400:
        raise RuntimeError(
            f"Zhihu OAuth token exchange failed (HTTP {resp.status_code}): {resp.text[:240]}"
        )
    payload = resp.json()
    box = payload.get("data") or payload.get("Data") or {}
    if not isinstance(box, dict):
        box = {}
    access_token = payload.get("access_token") or box.get("access_token")
    if not access_token:
        msg = payload.get("message") or payload.get("Message") or box.get("message") or str(payload)[:200]
        raise RuntimeError(f"Zhihu OAuth did not return access_token: {msg}")
    expires_in = payload.get("expires_in") or box.get("expires_in") or 3600
    token_type = payload.get("token_type") or box.get("token_type") or "Bearer"
    return {
        "access_token": str(access_token),
        "token_type": str(token_type),
        "expires_in": int(expires_in),
    }


def fetch_zhihu_user_profile(
    access_secret: str,
    oauth_token: str,
    *,
    timeout: float = 12.0,
) -> dict[str, Any] | None:
    if not access_secret or not oauth_token:
        return None
    headers = {
        "Authorization": f"Bearer {access_secret}",
        "X-OAuth-Token": oauth_token,
        "X-Request-Timestamp": str(int(time.time())),
        "Content-Type": "application/json",
    }
    try:
        with httpx.Client(timeout=timeout) as client:
            resp = client.get(USER_PROFILE_ENDPOINT, headers=headers)
        if resp.status_code >= 400:
            return None
        payload = resp.json()
        source = payload.get("data") or payload.get("Data") or payload.get("user")
        if not isinstance(source, dict):
            return None
        return {
            "name": source.get("name") or source.get("Fullname") or source.get("fullname") or None,
            "avatar_url": source.get("avatar_url") or source.get("AvatarUrl") or None,
            "headline": source.get("headline") or source.get("Headline") or None,
            "url": source.get("url") or source.get("Url") or None,
        }
    except Exception:
        return None
