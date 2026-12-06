from __future__ import annotations

from pathlib import Path


def run(host: str | None = None, port: int | None = None, *, reload: bool | None = None) -> None:
    import os
    import uvicorn

    if host is None:
        host = str(os.environ.get("SZZZ_HOST") or "127.0.0.1").strip() or "127.0.0.1"
    if port is None:
        try:
            port = int(os.environ.get("SZZZ_PORT") or 8765)
        except ValueError:
            port = 8765
    if reload is None:
        reload = str(os.environ.get("SZZZ_RELOAD") or "").strip().lower() in {"1", "true", "yes"}

    print(f"szzz redact desk backend listening on http://{host}:{port}", flush=True)
    # Without a bound, a request stuck on the database keeps the old process alive forever on
    # restart, and systemd never brings up a fresh one.
    graceful_shutdown_seconds = 10
    if reload:
        app_dir = str(Path(__file__).resolve().parent)
        print("backend hot reload on (edit Python files to apply)", flush=True)
        uvicorn.run(
            "app.api.web:create_app",
            factory=True,
            host=host,
            port=port,
            log_level="info",
            reload=True,
            reload_dirs=[app_dir],
            timeout_graceful_shutdown=graceful_shutdown_seconds,
        )
        return

    from .api.web import create_app

    uvicorn.run(
        create_app(),
        host=host,
        port=port,
        log_level="info",
        timeout_graceful_shutdown=graceful_shutdown_seconds,
    )


if __name__ == "__main__":
    run()
