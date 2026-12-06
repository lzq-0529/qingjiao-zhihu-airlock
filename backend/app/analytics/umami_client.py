"""Read-only client for a self-hosted Umami instance."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from . import analytics_settings


class UmamiError(RuntimeError):
    pass


class UmamiClient:
    def __init__(self, base_url: str, token: str = "", username: str = "", password: str = ""):
        self.base_url = base_url.rstrip("/")
        self._token = token
        self._username = username
        self._password = password

    def stats(self, website_id: str, days: int, filters: dict | None = None) -> dict:
        payload = self._get(f"/api/websites/{website_id}/stats", _window(days) | (filters or {}))
        return payload if isinstance(payload, dict) else {}

    def metrics(self, website_id: str, days: int, metric_type: str, filters: dict | None = None) -> list:
        query = _window(days) | {"type": metric_type, "limit": 50} | (filters or {})
        payload = self._get(f"/api/websites/{website_id}/metrics", query)
        if isinstance(payload, list):
            return payload
        if isinstance(payload, dict):
            return payload.get("data") or payload.get("items") or []
        return []

    def _get(self, path: str, query: dict):
        token = self._token or self._login()
        request = Request(
            f"{self.base_url}{path}?{urlencode(query)}",
            headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
        )
        return _read_json(request)

    def _login(self) -> str:
        if not self._username or not self._password:
            raise UmamiError("缺少 Umami 的 API token 或用户名密码")
        request = Request(
            f"{self.base_url}/api/auth/login",
            data=json.dumps({"username": self._username, "password": self._password}).encode(),
            headers={"Content-Type": "application/json", "Accept": "application/json"},
            method="POST",
        )
        payload = _read_json(request)
        token = ""
        if isinstance(payload, dict):
            token = str(payload.get("token") or payload.get("accessToken") or "")
        if not token:
            raise UmamiError("Umami 登录没有返回 token")
        self._token = token
        return token


def client_from_config() -> UmamiClient | None:
    values = analytics_settings.load()
    if not values["umami_url"]:
        return None
    return UmamiClient(
        values["umami_url"],
        token=values["umami_api_token"],
        username=values["umami_username"],
        password=values["umami_password"],
    )


def _window(days: int) -> dict:
    end = datetime.now(timezone.utc)
    start = end - timedelta(days=days)
    return {"startAt": int(start.timestamp() * 1000), "endAt": int(end.timestamp() * 1000)}


def _read_json(request: Request):
    try:
        with urlopen(request, timeout=8) as response:
            raw = response.read().decode("utf-8")
    except HTTPError as exc:
        raise UmamiError(f"Umami 返回 {exc.code}") from exc
    except URLError as exc:
        raise UmamiError("连接不上 Umami") from exc
    if not raw:
        return {}
    return json.loads(raw)
