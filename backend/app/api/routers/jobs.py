"""Async redact jobs. The handler returns before any NER, OCR, or workbook parse."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ...core.db import get_db
from ...core.orm import User
from ...services import jobs
from ..deps import scoped_user

router = APIRouter(prefix="/api/jobs", tags=["jobs"])


class JobCreate(BaseModel):
    kind: str
    document_id: str
    payload: dict[str, Any] = Field(default_factory=dict)
    priority: Literal["normal", "foreground"] = "normal"


class JobStatuses(BaseModel):
    job_ids: list[str] = Field(max_length=1000)


@router.post("", status_code=202)
def create_job(
    body: JobCreate,
    db: Session = Depends(get_db),
    user: User = Depends(scoped_user),
):
    db.commit()
    payload = dict(body.payload)
    payload["document_id"] = str(body.document_id or payload.get("document_id") or "").strip()
    return jobs.enqueue(user.id, body.kind, payload, public=True, priority=body.priority)


@router.get("/active")
def read_active_job(document_id: str | None = None, user: User = Depends(scoped_user)):
    if document_id is None:
        return {"items": jobs.active_jobs(user.id)}
    view = jobs.get_active_job(document_id, user.id)
    return view or {"active": False}


@router.post("/statuses")
def read_statuses(body: JobStatuses, user: User = Depends(scoped_user)):
    return {"items": jobs.get_statuses(body.job_ids, user.id)}


@router.get("/{job_id}")
def read_job(job_id: str, user: User = Depends(scoped_user)):
    view = jobs.get_job(job_id, user.id)
    if view is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    return view


def _control(job_id: str, user: User, action: str):
    view = jobs.control(job_id, user.id, action)
    if view is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    if action == "cancel" and view["status"] == "cancelled":
        return {"job_id": view["job_id"], "status": "cancelled"}
    return view


@router.post("/{job_id}/cancel")
def cancel_job(job_id: str, user: User = Depends(scoped_user)):
    return _control(job_id, user, "cancel")


@router.post("/{job_id}/pause")
def pause_job(job_id: str, user: User = Depends(scoped_user)):
    return _control(job_id, user, "pause")


@router.post("/{job_id}/resume")
def resume_job(job_id: str, user: User = Depends(scoped_user)):
    return _control(job_id, user, "resume")


@router.post("/{job_id}/promote")
def promote_job(job_id: str, user: User = Depends(scoped_user)):
    return _control(job_id, user, "promote")
