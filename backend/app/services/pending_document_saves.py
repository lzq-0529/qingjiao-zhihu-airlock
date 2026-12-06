"""Coordinate pending reviews and downloads using the same per-document database lock."""
from fastapi import HTTPException
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from ..core.orm import Document, PendingDocumentSave


def lock_document(db: Session, user_id: str, document_id: str) -> None:
    # Both the archive's final check and journal mutations serialize on this document.
    # An UPDATE takes a writer lock on SQLite too; preserve its last-edit timestamp.
    locked = db.execute(update(Document).where(Document.id == document_id, Document.user_id == user_id)
                        .values(updated_at=Document.updated_at).execution_options(synchronize_session=False))
    if not locked.rowcount:
        raise HTTPException(404, "文件不存在")


def require_saved(db: Session, user_id: str, ids: list[str]) -> None:
    for offset in range(0, len(ids), 400):
        pending = db.scalar(select(PendingDocumentSave.document_id).where(
            PendingDocumentSave.user_id == user_id, PendingDocumentSave.workspace_json.is_not(None),
            PendingDocumentSave.document_id.in_(ids[offset:offset + 400])
        ).limit(1))
        if pending:
            raise HTTPException(409, "文件尚未保存，请在工作台处理待保存的修订后再下载。")
