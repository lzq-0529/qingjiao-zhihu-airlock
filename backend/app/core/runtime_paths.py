from __future__ import annotations

import os
from pathlib import Path


def app_root() -> Path:
    configured = str(os.environ.get("SZZZ_APP_ROOT") or "").strip()
    if configured:
        return Path(configured).expanduser().resolve()
    root = Path(__file__).resolve().parents[3]
    # In the repository the package sits at apps/<region>/<app>/backend/app; the desktop bundle keeps backend/app.
    if root.parent.parent.name == "apps":
        return root.parents[2]
    return root


def ui_dir() -> Path | None:
    configured = str(os.environ.get("SZZZ_UI_DIR") or "").strip()
    candidates = []
    if configured:
        candidates.append(Path(configured).expanduser())
    root = app_root()
    candidates.extend((root / "ui", Path(__file__).resolve().parents[3] / "frontend" / "dist"))
    for candidate in candidates:
        path = candidate.resolve()
        if path.is_dir() and (path / "index.html").is_file():
            return path
    return None


def model_cache_dir() -> Path:
    configured = str(os.environ.get("SZZZ_MODEL_CACHE") or "").strip()
    if configured:
        return Path(configured).expanduser().resolve()
    return app_root() / ".model_cache" / "modelscope"


def resolve_ui_file(request_path: str) -> Path | None:
    root = ui_dir()
    if root is None:
        return None
    relative = request_path.split("?", 1)[0].split("#", 1)[0].lstrip("/")
    if not relative or relative.endswith("/"):
        relative = f"{relative}index.html" if relative else "index.html"
    candidate = (root / relative).resolve()
    try:
        candidate.relative_to(root.resolve())
    except ValueError:
        return None
    if candidate.is_dir():
        candidate = candidate / "index.html"
    if candidate.is_file():
        return candidate
    return None
