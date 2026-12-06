from __future__ import annotations

import os
from pathlib import Path

from .runtime_paths import app_root


SESSION_COOKIE = "szzz_session"
SESSION_DAYS = 14


def data_dir() -> Path:
    configured = str(os.environ.get("SZZZ_DATA_DIR") or "").strip()
    if configured:
        return Path(configured).expanduser().resolve()
    return app_root() / "data"


def database_url() -> str:
    configured = str(os.environ.get("SZZZ_DATABASE_URL") or "").strip()
    if configured:
        return configured
    path = data_dir() / "workbench.sqlite3"
    return f"sqlite:///{path}"


def files_dir() -> Path:
    return data_dir() / "files"


def batch_root() -> Path:
    configured = str(os.environ.get("SZZZ_BATCH_ROOT") or "").strip()
    if configured:
        return Path(configured).expanduser().resolve()
    return (data_dir() / "batch").resolve()


def cors_origins() -> list[str]:
    raw = str(os.environ.get("SZZZ_CORS_ORIGINS") or "").strip()
    if raw:
        return [item.strip() for item in raw.split(",") if item.strip()]
    return [
        "http://127.0.0.1:5173",
        "http://localhost:5173",
        "http://127.0.0.1:8765",
        "http://localhost:8765",
    ]


def admin_username() -> str:
    return str(os.environ.get("SZZZ_ADMIN_USERNAME") or "admin").strip() or "admin"


def admin_password() -> str:
    return str(os.environ.get("SZZZ_ADMIN_PASSWORD") or "admin12345")


def secret_key() -> str:
    return str(os.environ.get("SZZZ_SECRET_KEY") or "szzz-redact-desk-dev-secret")


def desktop_key() -> str:
    """Set by the desktop launcher; the window opens /api/auth/desktop with it to sign in as admin."""
    return str(os.environ.get("SZZZ_DESKTOP_KEY") or "").strip()


def desktop_edition() -> bool:
    """The licensed desktop app: redaction and settings only, no chat, analytics or accounts."""
    return str(os.environ.get("SZZZ_EDITION") or "").strip().lower() == "desktop" or bool(desktop_key())


def console_url() -> str:
    """The operations console (apps/console) on this machine; its public endpoints are forwarded."""
    return str(os.environ.get("SZZZ_CONSOLE_URL") or "http://127.0.0.1:8780").strip().rstrip("/")


def oidc_issuer() -> str:
    return str(os.environ.get("SZZZ_OIDC_ISSUER") or "").strip().rstrip("/")


def oidc_client_id() -> str:
    return str(os.environ.get("SZZZ_OIDC_CLIENT_ID") or "").strip()


def oidc_client_secret() -> str:
    return str(os.environ.get("SZZZ_OIDC_CLIENT_SECRET") or "").strip()


def oidc_redirect_uri() -> str:
    return str(os.environ.get("SZZZ_OIDC_REDIRECT_URI") or "").strip()


def region() -> str:
    """Active product region pack: ``cn`` (default) or ``global`` (overseas English/intl)."""
    raw = str(os.environ.get("SZZZ_REGION") or "cn").strip().lower()
    if raw in {"global", "intl", "en", "overseas"}:
        return "global"
    return "cn"


def is_global_region() -> bool:
    return region() == "global"


def oidc_display_name() -> str:
    default = "Sign in with SSO" if is_global_region() else "律所 OA 登录"
    return str(os.environ.get("SZZZ_OIDC_DISPLAY_NAME") or default).strip()


def oidc_enabled() -> bool:
    return bool(oidc_issuer() and oidc_client_id())


def production_mode() -> bool:
    return str(os.environ.get("SZZZ_ENV") or "").strip().lower() in {
        "prod",
        "production",
    }


def hackathon_open_demo() -> bool:
    """In Zhihu Hackathon S3 open demo mode, visitors can try redaction, export, and Zhihu Airlock without login walls."""
    raw = str(os.environ.get("SZZZ_HACKATHON_OPEN_DEMO", "1")).strip().lower()
    return raw not in {"0", "false", "no", "off"}


def public_origin() -> str:
    # Set SZZZ_PUBLIC_ORIGIN to an empty string to stop redirecting quick-tunnel hosts.
    default = "https://hackathon.qingjiaolab.com"
    return str(os.environ.get("SZZZ_PUBLIC_ORIGIN", default)).strip().rstrip("/")


def geo_checks_dir() -> Path:
    configured = str(os.environ.get("SZZZ_GEO_CHECKS_DIR") or "").strip()
    if configured:
        return Path(configured).expanduser().resolve()
    return app_root() / "analytics" / "geo" / "checks"


def cookie_secure() -> bool:
    raw = str(os.environ.get("SZZZ_COOKIE_SECURE") or "").strip().lower()
    if raw:
        return raw in {"1", "true", "yes", "on"}
    return production_mode()


def validate_startup() -> None:
    if not production_mode():
        return
    problems = []
    if secret_key() == "szzz-redact-desk-dev-secret" or len(secret_key()) < 32:
        problems.append("SZZZ_SECRET_KEY 必须设置为至少 32 位随机值")
    if admin_password() == "admin12345" or len(admin_password()) < 12:
        problems.append("SZZZ_ADMIN_PASSWORD 必须设置为至少 12 位且不能使用默认值")
    if not cookie_secure():
        problems.append("生产环境必须启用 Secure Cookie")
    if oidc_issuer() and not oidc_client_id():
        problems.append("配置 SZZZ_OIDC_ISSUER 后必须同时设置 SZZZ_OIDC_CLIENT_ID")
    if problems:
        raise RuntimeError("生产配置不安全：" + "；".join(problems))
