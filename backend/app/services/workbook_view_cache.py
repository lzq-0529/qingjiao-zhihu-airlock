"""Disk-backed sheet projections. Warm reads never decode the whole workbook.

Each entry carries the source file's version, so concurrent workers cannot serve
a sheet from another revision. Cache files are disposable and stay with the doc.
"""
from __future__ import annotations

import json
import os
import threading
import uuid
from pathlib import Path

_LOCKS = [threading.Lock() for _ in range(32)]


def _version(path: Path) -> list[int]:
    stat = path.stat()
    return [1, stat.st_mtime_ns, stat.st_size]


def _cache_path(path: Path, sheet: int | None) -> Path:
    suffix = "catalog" if sheet is None else f"sheet-{sheet}"
    return path.with_name(f"cache-{path.stem}-{suffix}.json")


def _read(path: Path, version: list[int]):
    try:
        entry = json.loads(path.read_bytes())
        if entry.get("version") == version:
            return entry["value"]
    except (OSError, ValueError, KeyError, AttributeError):
        pass
    return None


def _write(path: Path, version: list[int], value: dict) -> None:
    temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        temporary.write_text(json.dumps({"version": version, "value": value}, ensure_ascii=False,
                                        separators=(",", ":")), encoding="utf-8")
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def read_workbook_view(path: Path, sheet: int | None, project):
    if sheet is not None and (isinstance(sheet, bool) or not isinstance(sheet, int) or sheet < 0):
        raise ValueError("工作表序号超出范围")
    cache_path = _cache_path(path, sheet)
    version = _version(path)
    cached = _read(cache_path, version)
    if cached is not None and _version(path) == version:
        return cached
    # A bounded lock table avoids retaining one lock per historical document.
    with _LOCKS[hash(str(path)) % len(_LOCKS)]:
        for _ in range(2):
            version = _version(path)
            cached = _read(cache_path, version)
            if cached is not None and _version(path) == version:
                return cached
            value = json.loads(path.read_bytes())
            if _version(path) != version:
                continue
            result = project(value, sheet)  # validates the requested index
            if not isinstance(value, dict) or value.get("partial") or not isinstance(value.get("sheets"), list):
                return result
            catalog = project(value, None)
            try:
                # Split once, including unopened sheets. Subsequent switches read
                # only the selected sheet, across requests and server restarts.
                for index, item in enumerate(value["sheets"]):
                    if not isinstance(item, dict):
                        continue
                    spec = catalog["ranges"][index]
                    one = {**catalog, "activeSheet": index, "sheetIndex": index,
                           "sheets": [{**item, "start": spec["start"], "end": spec["end"]}]}
                    _write(_cache_path(path, index), version, one)
                _write(_cache_path(path, None), version, catalog)
            except OSError:
                # A full disk/read-only cache must not prevent a valid preview.
                pass
            if _version(path) == version:
                return result
        # The source is changing repeatedly; read one atomic source revision.
        return project(json.loads(path.read_bytes()), sheet)
