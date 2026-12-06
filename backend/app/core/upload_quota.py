"""Durable trial accounting; reservations commit or roll back with the upload."""

from sqlalchemy import or_, select, update
from sqlalchemy.orm import Session

from .db import insert_ignoring_duplicates
from .orm import AuditLog, Document, OnlineUploadUsage, User


def initialize_legacy_usage(db: Session) -> None:
    """Reconcile legacy editable inputs before accepting requests."""
    for user_id in db.scalars(select(User.id)).all():
        ensure_usage(db, user_id)
    db.commit()


def ensure_usage(db: Session, user_id: str) -> None:
    usage = db.get(OnlineUploadUsage, user_id)
    independent_input = Document.parent_id.is_(None) & Document.kind.in_(("source", "restored"))
    # Retained upload logs include deleted files. Exclude known derived documents;
    # old logs for deleted documents do not record their kind, so count those uploads.
    logged_ids = select(AuditLog.target_id).outerjoin(
        Document, Document.id == AuditLog.target_id
    ).where(
        AuditLog.user_id == user_id,
        AuditLog.action == "upload",
        AuditLog.target_type == "document",
        AuditLog.target_id != "",
        or_(Document.id.is_(None), independent_input),
    )
    existing_ids = select(Document.id).where(
        Document.user_id == user_id, independent_input
    )
    used = len(db.scalars(logged_ids.union(existing_ids)).all())
    if usage is None:
        insert_ignoring_duplicates(db, OnlineUploadUsage, [{"user_id": user_id, "used": used}])
    else:
        # Older editable documents bypassed reservations. Reconcile retained
        # inputs and upload history, without ever refunding deleted documents.
        db.execute(update(OnlineUploadUsage).where(
            OnlineUploadUsage.user_id == user_id, OnlineUploadUsage.used < used
        ).values(used=used).execution_options(synchronize_session=False))


def reserve_upload(db: Session, user_id: str, limit: int) -> int | None:
    ensure_usage(db, user_id)
    changed = db.execute(
        update(OnlineUploadUsage)
        .where(OnlineUploadUsage.user_id == user_id, OnlineUploadUsage.used < limit)
        .values(used=OnlineUploadUsage.used + 1)
        .execution_options(synchronize_session=False)
    )
    if changed.rowcount != 1:
        return None
    return db.scalar(select(OnlineUploadUsage.used).where(OnlineUploadUsage.user_id == user_id))


def merge_usage(db: Session, source_id: str, target_id: str) -> None:
    # Initialise before moving documents, otherwise the same guest upload is counted twice.
    ensure_usage(db, source_id)
    ensure_usage(db, target_id)
    used = db.scalar(select(OnlineUploadUsage.used).where(OnlineUploadUsage.user_id == source_id))
    db.execute(
        update(OnlineUploadUsage)
        .where(OnlineUploadUsage.user_id == target_id)
        .values(used=OnlineUploadUsage.used + used)
        .execution_options(synchronize_session=False)
    )
