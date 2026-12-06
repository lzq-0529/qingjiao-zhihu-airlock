from __future__ import annotations

import json
import os
import shutil
from pathlib import Path
from tempfile import NamedTemporaryFile

from . import config


def user_dir(user_id: str) -> Path:
    path = config.files_dir() / user_id
    path.mkdir(parents=True, exist_ok=True)
    return path


def document_dir(user_id: str, document_id: str) -> Path:
    path = user_dir(user_id) / document_id
    path.mkdir(parents=True, exist_ok=True)
    return path


def write_path(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    stage = NamedTemporaryFile(dir=path.parent, delete=False)
    temporary = Path(stage.name)
    try:
        with stage:
            stage.write(data)
            stage.flush()
            os.fsync(stage.fileno())
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def write_bytes(user_id: str, document_id: str, name: str, data: bytes) -> str:
    path = document_dir(user_id, document_id) / name
    path.write_bytes(data)
    return str(path.relative_to(config.files_dir()))


def read_bytes(relative: str) -> bytes:
    path = (config.files_dir() / relative).resolve()
    root = config.files_dir().resolve()
    path.relative_to(root)
    if not path.is_file():
        raise FileNotFoundError(relative)
    return path.read_bytes()


def document_file(user_id: str, document_id: str, name: str) -> Path:
    """Path inside a document directory, without creating the directory."""
    return config.files_dir() / user_id / document_id / name


def resolve_file(relative: str) -> Path:
    path = (config.files_dir() / relative).resolve()
    path.relative_to(config.files_dir().resolve())
    return path


def remove_document_dir(user_id: str, document_id: str) -> None:
    path = config.files_dir() / user_id / document_id
    if path.is_dir():
        shutil.rmtree(path, ignore_errors=True)


def dump_json(value: dict) -> str:
    return json.dumps(value, ensure_ascii=False)


def load_json(raw: str | None) -> dict:
    if not raw:
        return {}
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}
