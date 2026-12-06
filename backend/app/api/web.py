from __future__ import annotations

import logging
from collections.abc import Sequence
from pathlib import Path

from fastapi import APIRouter, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool
from starlette.middleware.gzip import DEFAULT_EXCLUDED_CONTENT_TYPES

from ..analytics import analytics_settings, ip_reputation
from ..core import config
from ..core.messages_en import to_english
from ..ocr import parse_settings
from ..core.db import init_db
from ..core.orm import AppSetting
from ..core.preview_scheduling import DocumentReadActivity
from .routers.admin import router as admin_router
from .routers.auth import router as auth_router
from .routers.chat import router as chat_router
from .routers.documents import router as documents_router
from .routers.jobs import router as jobs_router
from .routers.redaction_config import router as redaction_config_router
from .routers.workbench import router as workbench_router
from .routers.zhihu import router as zhihu_router
from ..zhihu.client import get_zhihu_client
from ..zhihu.mcp_server import mcp_router
from ..core.runtime_paths import resolve_ui_file, ui_dir

logger = logging.getLogger(__name__)


class CachedStaticFiles(StaticFiles):
    """StaticFiles answers If-None-Match with 304; a bare FileResponse cannot."""

    def __init__(self, *args, cache_control: str, **kwargs):
        super().__init__(*args, **kwargs)
        self.cache_control = cache_control

    def file_response(self, *args, **kwargs):
        response = super().file_response(*args, **kwargs)
        # OS MIME databases vary; module workers must never be served as downloads.
        if Path(getattr(response, "path", "")).suffix.lower() == ".mjs":
            response.headers["content-type"] = "application/javascript"
        response.headers["cache-control"] = self.cache_control
        return response


def _token_is_guest(token: str) -> bool:
    from ..core.db import SessionLocal
    from ..core.guest import is_guest, session_user

    if SessionLocal is None:
        return False
    with SessionLocal() as session:
        return is_guest(session_user(session, token))


def _purge_expired_guests() -> None:
    from ..core.db import SessionLocal
    from ..core.guest import purge_expired_guests

    if SessionLocal is None:
        return
    try:
        with SessionLocal() as session:
            removed = purge_expired_guests(session)
            session.commit()
        if removed:
            logger.info("Removed %d expired guest account(s)", removed)
    except Exception:
        logger.exception("Could not purge expired guest accounts")


def create_app(extra_routers: Sequence[APIRouter] = ()) -> FastAPI:
    """The API and UI server. ``extra_routers`` (the desktop app's license API) are mounted
    before the UI catch-all route."""
    config.validate_startup()
    init_db()
    desktop = config.desktop_edition()
    if not desktop:
        _purge_expired_guests()
        from ..services.chat_agent import ensure_default_settings

        ensure_default_settings()
        ip_reputation.warm_in_background()
    global_region = config.is_global_region()
    err_msg = to_english if global_region else (lambda s: s)
    app = FastAPI(title="QingJiao Redact" if global_region else "青椒智能脱敏", docs_url=None, redoc_url=None)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=config.cors_origins(),
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    # The Office preview runtime is tens of megabytes of wasm and JS that
    # compress about four to one.
    app.add_middleware(
        GZipMiddleware,
        minimum_size=1024,
        compresslevel=5,
        # PDFs are already compressed, and gzip would hide Content-Length from PDF.js range reads.
        exclude_content_types=(*DEFAULT_EXCLUDED_CONTENT_TYPES, "application/pdf"),
    )

    @app.middleware("http")
    async def retire_quick_tunnels(request: Request, call_next):
        # Old *.trycloudflare.com links keep working by landing on the real domain.
        host = (request.headers.get("host") or "").split(":")[0].lower()
        origin = config.public_origin()
        if origin and host.endswith(".trycloudflare.com"):
            query = f"?{request.url.query}" if request.url.query else ""
            status = 301 if request.method in {"GET", "HEAD"} else 308
            return RedirectResponse(f"{origin}{request.url.path}{query}", status_code=status)
        return await call_next(request)

    @app.middleware("http")
    async def keep_out_of_search(request: Request, call_next):
        # The workbench is an app behind a login, not content: the marketing site is what
        # search engines should show. Crawling stays allowed so engines see this and drop
        # pages they already indexed (a robots.txt block would hide the header from them).
        response = await call_next(request)
        response.headers.setdefault("X-Robots-Tag", "noindex, nofollow")
        return response

    @app.exception_handler(HTTPException)
    async def http_error(_request: Request, exc: HTTPException):
        detail = exc.detail if isinstance(exc.detail, str) else str(exc.detail)
        return JSONResponse({"error": err_msg(detail)}, status_code=exc.status_code, headers=getattr(exc, "headers", None))

    @app.middleware("http")
    async def guests_use_local_ocr(request: Request, call_next):
        token = request.cookies.get(config.SESSION_COOKIE)
        if not token or request.method != "POST" or not request.url.path.startswith("/api/"):
            return await call_next(request)
        if not await run_in_threadpool(_token_is_guest, token):
            return await call_next(request)
        scope = parse_settings.local_ocr_only.set(True)
        try:
            return await call_next(request)
        finally:
            parse_settings.local_ocr_only.reset(scope)

    @app.exception_handler(ValueError)
    async def value_error(_request: Request, exc: ValueError):
        return JSONResponse({"error": err_msg(str(exc))}, status_code=400)

    @app.exception_handler(RuntimeError)
    async def runtime_error(_request: Request, exc: RuntimeError):
        return JSONResponse({"error": err_msg(str(exc))}, status_code=400)

    @app.exception_handler(Exception)
    async def unhandled(_request: Request, exc: Exception):
        logger.exception("Unhandled API error: %s", type(exc).__name__)
        return JSONResponse({"error": err_msg("服务器处理失败，请稍后重试")}, status_code=500)

    @app.get("/api/health")
    def health():
        return {
            "status": "ok",
            "edition": "zhihu-hackathon-s3",
            "region": config.region(),
            "hackathon_open_demo": config.hackathon_open_demo(),
            "zhihu": get_zhihu_client().status(),
        }

    @app.get("/api/auth/config")
    def auth_config():
        from ..core.db import SessionLocal
        from ..core.oidc import public_config

        assert SessionLocal is not None
        from ..core.guest import guest_max_documents, guest_max_upload_bytes, guest_ttl

        if desktop:
            return {
                "edition": "desktop",
                "registration_open": False,
                "sso": {"enabled": False},
                "visibility": None,
                "guest_trial": {"enabled": False},
            }
        with SessionLocal() as session:
            row = session.get(AppSetting, "registration_open")
            registration_open = not config.production_mode() if row is None else row.value != "0"
            open_demo = config.hackathon_open_demo()
            return {
                "edition": "web",
                "region": config.region(),
                "hackathon_open_demo": open_demo,
                "zhihu": get_zhihu_client().status(),
                "registration_open": registration_open,
                "sso": public_config(),
                "visibility": None,
                "guest_trial": {
                    "enabled": registration_open or open_demo,
                    "open_demo": open_demo,
                    "ttl_hours": int(guest_ttl().total_seconds() // 3600),
                    "max_documents": guest_max_documents(),
                    "max_upload_mb": guest_max_upload_bytes() // (1024 * 1024),
                },
            }

    app.include_router(auth_router)
    app.include_router(documents_router)
    app.include_router(workbench_router)
    app.include_router(jobs_router)
    app.include_router(admin_router)
    app.include_router(redaction_config_router)
    app.include_router(zhihu_router)
    app.include_router(mcp_router)
    if not desktop:
        app.include_router(chat_router)
    for router in extra_routers:
        app.include_router(router)

    static_root = ui_dir()
    if static_root is not None:
        assets = static_root / "assets"
        if assets.is_dir():
            app.mount(
                "/assets",
                CachedStaticFiles(
                    directory=assets,
                    # Vite puts a content hash in every filename here.
                    cache_control="public, max-age=31536000, immutable",
                ),
                name="assets",
            )

        @app.get("/onlyoffice-preview/fonts/{font_id}")
        def office_font(font_id: str):
            import os
            from ..formats.office.office_fonts import resolve_font
            path = resolve_font(font_id, str(static_root / "onlyoffice-preview/sdkjs/common/AllFonts.js"), os.environ.get("SZZZ_OFFICE_FONT_DIR", ""))
            if path is None: raise HTTPException(status_code=404, detail="Office font unavailable; configure SZZZ_OFFICE_FONT_DIR")
            return FileResponse(path, media_type="application/octet-stream", headers={"Cache-Control":"private, max-age=86400"})

        office_preview = static_root / "onlyoffice-preview"
        if office_preview.is_dir():
            app.mount(
                "/onlyoffice-preview",
                CachedStaticFiles(
                    directory=office_preview,
                    # These paths carry no version, so keep the window short
                    # enough that re-vendoring the SDK heals itself.
                    cache_control="public, max-age=3600",
                ),
                name="onlyoffice-preview",
            )

        @app.api_route("/{full_path:path}", methods=["GET", "HEAD"])
        def spa(full_path: str, request: Request):
            if full_path.startswith("api/"):
                raise HTTPException(status_code=404, detail="Not found")
            ui_file = resolve_ui_file("/" + full_path)
            if ui_file is None and (full_path.startswith("onlyoffice-preview/") or Path(full_path).suffix):
                raise HTTPException(status_code=404, detail="Static asset not found")
            if ui_file is None:
                ui_file = resolve_ui_file("/")
            if ui_file is None:
                raise HTTPException(status_code=404, detail="未找到界面文件")
            # The shell names the hashed bundles, so it must never go stale.
            return FileResponse(ui_file, headers={"Cache-Control": "no-cache"})

    app.add_middleware(DocumentReadActivity)
    return app
