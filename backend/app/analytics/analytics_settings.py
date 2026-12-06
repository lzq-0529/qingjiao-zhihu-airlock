"""Where the 运营分析 page reads Umami and the search-engine APIs from.

Stored in data/analytics.json and edited from the page, so restarting the
server with a different environment does not lose it. An SZZZ_UMAMI_*
environment variable, when set, wins over the stored value.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from ..core.config import data_dir, is_global_region


FIELDS = {
    "umami_url": "SZZZ_UMAMI_URL",
    "umami_script_url": "SZZZ_UMAMI_SCRIPT_URL",
    "umami_username": "SZZZ_UMAMI_USERNAME",
    "site_website_id": "SZZZ_UMAMI_SITE_WEBSITE_ID",
    "site_cn_website_id": "SZZZ_UMAMI_SITE_CN_WEBSITE_ID",
    "app_website_id": "SZZZ_UMAMI_APP_WEBSITE_ID",
    "bing_site_url": "SZZZ_BING_SITE_URL",
    "gsc_property": "SZZZ_GSC_PROPERTY",
}
DEFAULTS = {
    "bing_site_url": "https://global.qingjiaolab.com/" if is_global_region() else "https://qingjiaolab.com/",
    "gsc_property": "sc-domain:qingjiaolab.com",
}
SECRETS = {
    "umami_password": "SZZZ_UMAMI_PASSWORD",
    "umami_api_token": "SZZZ_UMAMI_API_TOKEN",
    "bing_api_key": "SZZZ_BING_API_KEY",
    "google_service_account": "SZZZ_GSC_SERVICE_ACCOUNT",
}


def settings_path() -> Path:
    configured = str(os.environ.get("SZZZ_ANALYTICS_CONFIG") or "").strip()
    if configured:
        return Path(configured)
    return data_dir() / "analytics.json"


def load() -> dict[str, str]:
    stored = _read()
    values = {}
    for key, env in {**FIELDS, **SECRETS}.items():
        raw = os.environ.get(env)
        value = raw if raw is not None and raw.strip() else stored.get(key)
        values[key] = str(value or DEFAULTS.get(key, "")).strip()
    values["umami_url"] = values["umami_url"].rstrip("/")
    if not values["umami_script_url"] and values["umami_url"]:
        values["umami_script_url"] = f"{values['umami_url']}/script.js"
    return values


def save(payload: dict[str, Any]) -> dict[str, str]:
    stored = _read()
    for key in FIELDS:
        if key in payload and payload[key] is not None:
            stored[key] = str(payload[key]).strip()
    for key in SECRETS:
        if key not in payload or payload[key] is None:
            continue
        value = str(payload[key]).strip()
        if value:
            stored[key] = value
        else:
            stored.pop(key, None)
    account = str(stored.get("google_service_account") or "")
    if account:
        try:
            parsed = json.loads(account)
        except json.JSONDecodeError as exc:
            raise ValueError("Google 服务账号密钥要粘贴完整的 JSON 文件内容") from exc
        if not parsed.get("client_email") or not parsed.get("private_key"):
            raise ValueError("Google 服务账号密钥里缺少 client_email 或 private_key")
    url = str(stored.get("umami_url") or "")
    if url and urlparse(url).scheme not in {"http", "https"}:
        raise ValueError("Umami 地址要以 http:// 或 https:// 开头")
    _write(stored)
    return load()


def status() -> dict[str, Any]:
    values = load()
    stored = _read()
    return {
        **{key: values[key] for key in FIELDS},
        "umami_password_set": bool(values["umami_password"]),
        "umami_api_token_set": bool(values["umami_api_token"]),
        "bing_api_key_set": bool(values["bing_api_key"]),
        "google_service_account_set": bool(values["google_service_account"]),
        "google_service_account_email": _service_account_email(values["google_service_account"]),
        "connected": bool(values["umami_url"] and (values["umami_api_token"] or (values["umami_username"] and values["umami_password"]))),
        "env_locked": sorted(key for key, env in {**FIELDS, **SECRETS}.items() if str(os.environ.get(env) or "").strip()),
        "stored": bool(stored),
    }


def public_tracker() -> dict[str, Any]:
    values = load()
    if not values["umami_script_url"] or not values["app_website_id"]:
        return {"enabled": False}
    return {"enabled": True, "script_url": values["umami_script_url"], "website_id": values["app_website_id"]}


def _read() -> dict[str, Any]:
    path = settings_path()
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def _write(data: dict[str, Any]) -> None:
    path = settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    try:
        path.chmod(0o600)
    except OSError:
        pass


def _service_account_email(raw: str) -> str:
    try:
        return str(json.loads(raw).get("client_email") or "") if raw else ""
    except (json.JSONDecodeError, AttributeError):
        return ""
