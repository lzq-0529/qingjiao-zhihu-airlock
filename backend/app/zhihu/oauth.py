"""Zhihu OAuth 2.0 Authorization Code integration (developer.zhihu.com)."""
from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode

import httpx

AUTHORIZE_ENDPOINT = "https://openapi.zhihu.com/authorize"
TOKEN_ENDPOINT = "https://openapi.zhihu.com/access_token"


@dataclass(frozen=True)
class ZhihuOAuthConfig:
    app_id: str
    app_key: str
    redirect_uri: str

    @property
    def configured(self) -> bool:
        return bool(self.app_id and self.app_key and self.redirect_uri)

    def authorize_url(self) -> str:
        params = urlencode(
            {
                "redirect_uri": self.redirect_uri,
                "app_id": self.app_id,
                "response_type": "code",
            }
        )
        return f"{AUTHORIZE_ENDPOINT}?{params}"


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
    return resp.json()
