from __future__ import annotations

from sqlalchemy.orm import Session

from .auth import new_id
from .orm import AuditLog


def record(
    db: Session,
    *,
    user_id: str | None,
    action: str,
    target_type: str = "",
    target_id: str = "",
    detail: str = "",
) -> None:
    db.add(
        AuditLog(
            id=new_id(),
            user_id=user_id,
            action=action,
            target_type=target_type,
            target_id=target_id,
            detail=detail[:2000],
        )
    )
