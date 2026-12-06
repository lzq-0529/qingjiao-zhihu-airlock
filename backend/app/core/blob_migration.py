"""One-time move of inlined file bytes out of documents.workspace_json.

Early revisions stored whole files as base64 inside the workspace JSON column,
so every autosave rewrote a multi-megabyte row and every document query dragged
those bytes through SQLAlchemy. The bytes now live under data/files, and so do
Excel preview HTML and cell grids.

Runs once at startup, guarded by an app setting, and refuses to commit unless
every document still serves the exact workspace payload it served before.
"""

from __future__ import annotations

import hashlib
import json
import os

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..services import document_service as docs
from . import storage
from .orm import AppSetting, Document


SETTING_KEY = "blobs_externalized"


def _digest(payload: dict) -> str:
    return hashlib.sha256(
        json.dumps(payload, ensure_ascii=False, sort_keys=True).encode()
    ).hexdigest()


def externalize_stored_blobs(session: Session) -> tuple[int, int, int]:
    """Returns (documents seen, documents changed, bytes removed from the column)."""
    seen = 0
    changed = 0
    removed = 0
    mismatched: list[str] = []

    for document_id in list(session.scalars(select(Document.id))):
        doc = session.get(Document, document_id)
        if doc is None:
            continue
        seen += 1
        raw = doc.workspace_json or "{}"
        workspace = storage.load_json(raw)
        source_file = workspace.get("sourceFile")
        if not isinstance(source_file, dict):
            continue
        if not any(source_file.get(key) for key in (*docs.BLOB_KEYS, *docs.VIEW_KEYS)):
            continue

        expected = _digest(docs.to_workbench(doc))
        # An empty incoming_file means "the client omitted every blob", which
        # keeps bytes already on disk instead of unlinking them.
        docs._externalize_blobs(doc, source_file, {}, {})
        docs._externalize_views(doc, source_file, {})
        workspace["sourceFile"] = source_file
        doc.workspace_json = storage.dump_json(workspace)
        changed += 1
        removed += len(raw) - len(doc.workspace_json)

        if _digest(docs.to_workbench(doc)) != expected:
            mismatched.append(f"{doc.id} {doc.name}")

    if mismatched:
        raise RuntimeError(
            f"{len(mismatched)} 篇文档迁移后内容不一致：" + "、".join(mismatched[:5])
        )
    return seen, changed, removed


def run_once(session: Session) -> None:
    # The standalone script opens the database through init_db(), so it needs a
    # way to stop startup from migrating before --dry-run can report anything.
    if str(os.environ.get("SZZZ_SKIP_BLOB_MIGRATION") or "").strip() == "1":
        return
    flag = session.get(AppSetting, SETTING_KEY)
    if flag is not None and flag.value == "1":
        return
    try:
        seen, changed, removed = externalize_stored_blobs(session)
    except Exception as error:
        session.rollback()
        print(f"文件字节迁移未执行：{error}", flush=True)
        return
    if flag is None:
        session.add(AppSetting(key=SETTING_KEY, value="1"))
    else:
        flag.value = "1"
    session.commit()
    if changed:
        print(
            f"已把 {changed}/{seen} 篇文档的文件字节移出数据库，"
            f"释放 {removed / 1048576:.1f} MB。磁盘空间需运行 VACUUM 回收："
            f"python apps/china/web/backend/scripts/migrate_blobs_to_disk.py",
            flush=True,
        )
