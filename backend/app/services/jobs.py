"""Background redact jobs.

POST /api/jobs returns as soon as the job is queued. NER, OCR, and workbook
parsing run on a worker thread that owns the heavy semaphore. The request
session is not held across that work.
"""

from __future__ import annotations

import asyncio
from contextlib import contextmanager
from contextvars import copy_context
import logging
import sys
import threading
import time
from typing import Any
from uuid import uuid4

from fastapi import HTTPException, Request

from ..core.heavy import default_heavy_concurrency, heavy_semaphore, light_semaphore, reclaim_memory
from ..core.job_cancel import ClientCancelled, raise_if_cancelled, reset_cancel_probe, set_cancel_probe
from ..core.job_progress import reset_progress_sink, set_progress_sink

logger = logging.getLogger(__name__)

PUBLIC_KINDS = frozenset(
    {
        "redact-xlsx",
        "redact-pdf",
        "redact-docx",
        "redact-pptx",
        "redact-text",
        "redact-image",
        "export-redacted-pdf",
        "reproject",
    }
)
# Sync export routes share the worker but are not part of the public job contract.
INTERNAL_KINDS = frozenset(
    {
        "export-redacted-docx",
        "export-redacted-xlsx",
        "export-redacted-pptx",
    }
)
KINDS = PUBLIC_KINDS | INTERNAL_KINDS
HEAVY_KINDS = KINDS - {"reproject"}
TERMINAL = frozenset({"done", "failed", "cancelled"})

_LOCK = threading.Lock()
_RECLAIM_LOCK = threading.Lock()
_last_reclaim = 0.0
_JOBS: dict[str, dict[str, Any]] = {}


# Admission bounds include paused jobs. A queued entry owns its payload, not a thread.
_MAX_ACTIVE = 1024
_MAX_PAYLOAD_BYTES = 512 * 1024 * 1024
_MAX_FINISHED_BYTES = 128 * 1024 * 1024
_finished_bytes = 0
_active_count = 0
_payload_bytes = 0
_ACTIVE_DOCUMENTS: dict[tuple[str, str], str] = {}
_SOURCE_CHANGES: set[tuple[str, str]] = set()
_FINISHED: dict[str, None] = {}
_DELIVERED: dict[str, None] = {}


class _Lane:
    def __init__(self, name: str, capacity: int, normal_limit: int):
        self.name = name
        self.capacity = capacity
        self.normal_limit = normal_limit
        self.normal: dict[str, None] = {}
        self.foreground: dict[str, None] = {}
        self.workers = 0
        self.running = 0
        self.normal_running = 0
        self.foreground_streak = 0

    def eligible_count(self) -> int:
        normal = min(len(self.normal), self.normal_limit - self.normal_running)
        return min(self.capacity - self.running, len(self.foreground) + normal)

    def take(self) -> dict[str, Any]:
        # FIFO in each class. After three foreground starts, serve a waiting batch job.
        normal_ready = bool(self.normal) and self.normal_running < self.normal_limit
        if self.foreground and (not normal_ready or self.foreground_streak < 3):
            queue = self.foreground
            self.foreground_streak = min(3, self.foreground_streak + 1)
        else:
            queue = self.normal
            self.foreground_streak = 0
            self.normal_running += 1
        job_id = next(iter(queue))
        del queue[job_id]
        self.running += 1
        return _JOBS[job_id]


_heavy_capacity = default_heavy_concurrency()
_HEAVY_LANE = _Lane("heavy", _heavy_capacity, max(1, _heavy_capacity - 1))
_LIGHT_LANE = _Lane("light", 2, 2)


def _lane(job: dict[str, Any]) -> _Lane:
    return _HEAVY_LANE if job["kind"] in HEAVY_KINDS else _LIGHT_LANE


def _schedule_locked(job: dict[str, Any]) -> None:
    lane = _lane(job)
    queue = lane.foreground if job["priority"] == "foreground" else lane.normal
    queue[job["job_id"]] = None
    _wake_locked(lane)


def _wake_locked(lane: _Lane) -> None:
    target = lane.running + lane.eligible_count()
    while lane.workers < target:
        lane.workers += 1
        try:
            threading.Thread(target=_worker, args=(lane,), name=f"szzz-jobs-{lane.name}", daemon=True).start()
        except (RuntimeError, OSError):
            lane.workers -= 1
            logger.exception("Unable to start a %s job worker", lane.name)
            if not lane.workers:
                # No worker can pick these up. Release ownership so a retry after
                # resource pressure subsides can submit the same document again.
                for queue in (lane.normal, lane.foreground):
                    while queue:
                        job_id, _ = queue.popitem()
                        job = _JOBS[job_id]
                        job["status"] = "failed"
                        job["error"] = {"message": "服务器处理失败，请稍后重试", "code": "unavailable"}
                        job["error_status"] = 503
                        _finish_locked(job)
            return


def _retained_bytes(value: Any) -> int:
    # Request payloads are JSON trees. Count their actual Python representation
    # without serializing or copying large strings (e.g. legacy file_b64 calls).
    size = sys.getsizeof(value)
    if isinstance(value, dict):
        size += sum(sys.getsizeof(k) + _retained_bytes(v) for k, v in value.items())
    elif isinstance(value, (list, tuple)):
        size += sum(_retained_bytes(item) for item in value)
    return size


class JobFailed(Exception):
    """A finished job that must not be written as a recognition failure."""

    def __init__(self, message: str, *, code: str = "failed", status: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.status = status


from ..core.messages_en import localize as _localize


def _progress(phase: str, current: int, total: int, message: str) -> dict[str, Any]:
    return {
        "phase": phase,
        "current": int(current),
        "total": int(total),
        "message": message,
    }


def public_view(job: dict[str, Any]) -> dict[str, Any]:
    status = str(job.get("status") or "queued")
    raw_error = job.get("error") if status == "failed" else None
    error = None
    if isinstance(raw_error, dict) and raw_error.get("message"):
        error = {
            "code": str(raw_error.get("code") or "failed"),
            "message": _localize(str(raw_error.get("message") or "")),
            "status": int(job.get("error_status") or 400),
        }
    progress = dict(job.get("progress") or _progress("queued", 0, 0, "排队中"))
    progress["message"] = _localize(str(progress.get("message") or ""))
    return {
        "job_id": job["job_id"],
        "kind": job["kind"],
        "document_id": job["document_id"],
        "priority": job["priority"],
        "status": status,
        "progress": progress,
        "result": job.get("result") if status == "done" else None,
        "error": error,
    }


def _owned(job_id: str, user_id: str) -> dict[str, Any] | None:
    job = _JOBS.get(job_id)
    if job is None or job.get("user_id") != user_id:
        return None
    return job


def get_job(job_id: str, user_id: str) -> dict[str, Any] | None:
    with _LOCK:
        job = _owned(job_id, user_id)
        if job is None:
            return None
        if job["status"] in TERMINAL:
            _DELIVERED[job_id] = None
            _prune_finished_locked()
        return public_view(job)


def _summary(job: dict[str, Any]) -> dict[str, Any]:
    view = public_view(job)
    del view["result"]
    return view


def get_statuses(job_ids: list[str], user_id: str) -> list[dict[str, Any]]:
    with _LOCK:
        return [_summary(job) for key in dict.fromkeys(job_ids) if (job := _owned(key, user_id))]


def active_jobs(user_id: str) -> list[dict[str, Any]]:
    with _LOCK:
        return [_summary(_JOBS[key]) for (owner, _), key in _ACTIVE_DOCUMENTS.items() if owner == user_id]


def get_active_job(document_id: str, user_id: str) -> dict[str, Any] | None:
    with _LOCK:
        key = _ACTIVE_DOCUMENTS.get((user_id, document_id.strip()))
        return public_view(_JOBS[key]) if key else None


@contextmanager
def reserve_document_source_change(document_id: str, user_id: str):
    """Reserve this source without holding the scheduler lock during file/DB I/O."""
    key = (user_id, document_id)
    with _LOCK:
        if key in _ACTIVE_DOCUMENTS or key in _SOURCE_CHANGES:
            raise HTTPException(409, detail="该文件仍在处理中，请等待或取消任务后重新导入")
        _SOURCE_CHANGES.add(key)
    try:
        yield
    finally:
        with _LOCK:
            _SOURCE_CHANGES.remove(key)


def enqueue(
    user_id: str, kind: str, payload: dict[str, Any] | None, *,
    public: bool = False, priority: str = "normal",
) -> dict[str, Any]:
    global _active_count, _payload_bytes
    if priority not in {"normal", "foreground"}:
        raise HTTPException(400, detail="任务优先级无效")
    if kind not in (PUBLIC_KINDS if public else KINDS):
        raise HTTPException(status_code=400, detail="不支持的任务类型")
    body = dict(payload or {})
    document_id = str(body.get("document_id") or "").strip()
    if public and not document_id:
        raise HTTPException(status_code=400, detail="缺少文件编号")
    if document_id:
        from ..core import db as database
        from . import document_service as docs

        if database.SessionLocal is None:
            database.init_db()
        assert database.SessionLocal is not None
        with database.SessionLocal() as db:
            docs.owned_document(db, user_id, document_id)
            db.commit()
    retained = _retained_bytes(body)
    key = (user_id, document_id)
    with _LOCK:
        if key in _SOURCE_CHANGES:
            raise HTTPException(409, detail="该文件正在重新导入")
        existing = _ACTIVE_DOCUMENTS.get(key)
        if existing:
            active = _JOBS[existing]
            if active["kind"] != kind:
                raise HTTPException(status_code=409, detail="该文件已有进行中的任务")
            if priority == "foreground":
                _promote_locked(active)
            return {"job_id": existing, "status": active["status"], "reused": True}
        if retained > _MAX_PAYLOAD_BYTES:
            raise HTTPException(413, detail="任务数据过大，请分批处理")
        if _active_count >= _MAX_ACTIVE or _payload_bytes + retained > _MAX_PAYLOAD_BYTES:
            raise HTTPException(429, detail="任务队列已满，请稍后重试", headers={"Retry-After": "1"})
        job_id = uuid4().hex
        job: dict[str, Any] = {
            "job_id": job_id,
            "user_id": user_id,
            "document_id": document_id,
            "kind": kind,
            "status": "queued",
            "progress": _progress("queued", 0, 0, "排队中"),
            "result": None,
            "error": None,
            "error_status": 400,
            "payload": body,
            "cancel": threading.Event(),
            "run_gen": 0,
            "active_attempts": 0,
            "pending_reschedule": False,
            "_finished": False,
            "priority": priority,
            "retained": retained,
            "context": copy_context(),
        }
        _JOBS[job_id] = job
        if document_id:
            _ACTIVE_DOCUMENTS[key] = job_id
        _active_count += 1
        _payload_bytes += retained
        _schedule_locked(job)
    return {"job_id": job_id, "status": "queued", "reused": False}


def _set_status(job: dict[str, Any], status: str, message: str) -> None:
    job["status"] = status
    job["progress"] = _progress(status, job["progress"]["current"], job["progress"]["total"], message)


def _finish_locked(job: dict[str, Any]) -> None:
    global _active_count, _payload_bytes, _finished_bytes
    if job.get("_finished"):
        return
    job["_finished"] = True
    job["pending_reschedule"] = False
    _active_count -= 1
    _payload_bytes -= job.pop("retained", 0)
    job.pop("context", None)
    job.pop("payload", None)
    job_id = job["job_id"]
    key = (job["user_id"], job["document_id"])
    if _ACTIVE_DOCUMENTS.get(key) == job_id:
        _ACTIVE_DOCUMENTS.pop(key, None)
    _FINISHED[job_id] = None
    _finished_bytes += job.get("result_size", 0)
    _prune_finished_locked()


def _prune_finished_locked() -> None:
    # Prefer results a client has already fetched. Retain small, unread results
    # across a burst until its status poll, with the original 200-record limit
    # for large unread results. A single large result can always be retrieved.
    global _finished_bytes
    while len(_FINISHED) > 1:
        large = _finished_bytes > _MAX_FINISHED_BYTES
        if len(_FINISHED) <= 200 and not large:
            break
        if _DELIVERED:
            victim = next(iter(_DELIVERED))
        elif len(_FINISHED) > (200 if large else _MAX_ACTIVE):
            victim = next(iter(_FINISHED))
        else:
            break
        _DELIVERED.pop(victim, None)
        del _FINISHED[victim]
        _finished_bytes -= _JOBS.pop(victim).get("result_size", 0)


def _promote_locked(job: dict[str, Any]) -> None:
    if job["status"] in {"queued", "paused"} and job["priority"] != "foreground":
        job["priority"] = "foreground"
        if job["status"] == "queued":
            _lane(job).normal.pop(job["job_id"], None)
            if not job.get("pending_reschedule"):
                _schedule_locked(job)


def control(job_id: str, user_id: str, action: str) -> dict[str, Any] | None:
    with _LOCK:
        job = _owned(job_id, user_id)
        if job is None:
            return None
        status = job["status"]
        if action == "promote":
            _promote_locked(job)
        elif action == "resume" and status == "paused":
            job["cancel"].clear()
            job["status"] = "queued"
            job["progress"] = _progress("queued", 0, 0, "排队中")
            if job.get("active_attempts", 0) > 0:
                job["pending_reschedule"] = True
            else:
                job["pending_reschedule"] = False
                _schedule_locked(job)
        elif action in {"pause", "cancel"} and status not in TERMINAL:
            lane = _lane(job)
            lane.normal.pop(job_id, None)
            lane.foreground.pop(job_id, None)
            job["pending_reschedule"] = False
            if action == "pause":
                if status == "running":
                    job["run_gen"] += 1
                    job["cancel"].set()
                    job["cancel"] = threading.Event()
                _set_status(job, "paused", "已暂停")
            else:
                job["run_gen"] += 1
                job["cancel"].set()
                job["result"] = None
                job["error"] = None
                _set_status(job, "cancelled", "已停止")
                _finish_locked(job)
        return public_view(job)


def cancel(job_id: str, user_id: str) -> dict[str, Any] | None:
    return control(job_id, user_id, "cancel")


def _snapshot(job_id: str, user_id: str) -> dict[str, Any] | None:
    with _LOCK:
        job = _owned(job_id, user_id)
        if job is None:
            return None
        if job["status"] in TERMINAL:
            _DELIVERED[job_id] = None
            _prune_finished_locked()
        return {
            "job_id": job["job_id"],
            "status": job["status"],
            "result": job.get("result"),
            "error": job.get("error"),
            "error_status": job.get("error_status") or 400,
            "progress": dict(job.get("progress") or {}),
        }


async def wait(job_id: str, user_id: str, request: Request | None = None) -> dict[str, Any]:
    """Poll until the worker finishes without blocking the event loop."""
    while True:
        if request is not None:
            try:
                if await request.is_disconnected():
                    cancel(job_id, user_id)
            except Exception:
                pass
        snap = _snapshot(job_id, user_id)
        if snap is None:
            raise HTTPException(status_code=404, detail="任务不存在")
        if snap["status"] in TERMINAL:
            return snap
        await asyncio.sleep(0.05)


def unwrap(snap: dict[str, Any]) -> dict[str, Any]:
    """Turn a finished job into the sync route's old response body."""
    if snap["status"] == "done":
        result = snap.get("result")
        return result if isinstance(result, dict) else {}
    if snap["status"] == "cancelled":
        raise HTTPException(status_code=499, detail="客户端已断开，已停止处理")
    error = snap.get("error") if isinstance(snap.get("error"), dict) else {}
    message = str(error.get("message") or "服务器处理失败，请稍后重试")
    status = int(snap.get("error_status") or 400)
    raise HTTPException(status_code=status, detail=message)


def _mark_progress(job_id: str, attempt_gen: int, phase: str, current: int, total: int, message: str) -> None:
    with _LOCK:
        job = _JOBS.get(job_id)
        if job is not None and job["status"] == "running" and job.get("run_gen") == attempt_gen:
            job["progress"] = _progress(phase, current, total, message)


def _execute(
    job: dict[str, Any],
    attempt_gen: int,
    attempt_cancel: threading.Event,
    attempt_payload: dict[str, Any],
) -> dict[str, Any]:
    from ..api.routers.workbench import execute_background_job

    token = set_cancel_probe(attempt_cancel.is_set)
    progress_token = set_progress_sink(
        lambda phase, current, total, message: _mark_progress(job["job_id"], attempt_gen, phase, current, total, message)
    )
    try:
        raise_if_cancelled()
        return execute_background_job(job["user_id"], job["kind"], attempt_payload)
    finally:
        reset_progress_sink(progress_token)
        reset_cancel_probe(token)


def _run(
    job: dict[str, Any],
    attempt_gen: int,
    attempt_cancel: threading.Event,
    attempt_payload: dict[str, Any],
    attempt_context: Any,
) -> None:
    try:
        result = attempt_context.run(_execute, job, attempt_gen, attempt_cancel, attempt_payload)
    except ClientCancelled:
        with _LOCK:
            if job.get("run_gen") != attempt_gen or job.get("_finished") or job["status"] in {"paused", "cancelled"}:
                return
            _set_status(job, "cancelled", "已停止")
            _finish_locked(job)
        return
    except JobFailed as exc:
        message, code, status = str(exc), exc.code, exc.status
    except HTTPException as exc:
        message, status = str(exc.detail), exc.status_code
        code = "document_gone" if status == 404 else "http"
    except ValueError as exc:
        message, code, status = str(exc), "invalid", 400
    except RuntimeError as exc:
        message, code, status = str(exc), "rejected", 400
    except MemoryError:
        message, code, status = "有一个分片过大，无法处理，请拆分后重试。", "rejected", 400
    except Exception:
        logger.exception("Job %s failed", job["job_id"])
        message, code, status = "服务器处理失败，请稍后重试", "error", 500
    else:
        try:
            size = _retained_bytes(result)
        except (MemoryError, RecursionError):
            size = _MAX_FINISHED_BYTES + 1
        with _LOCK:
            if attempt_cancel.is_set() or job.get("run_gen") != attempt_gen or job.get("_finished") or job["status"] != "running":
                return
            job["result_size"] = size
            job["result"] = result
            job["status"] = "done"
            job["progress"] = _progress("done", 100, 100, "处理完成")
            _finish_locked(job)
        return
    with _LOCK:
        if attempt_cancel.is_set() or job.get("run_gen") != attempt_gen or job.get("_finished") or job["status"] != "running":
            return
        job["status"] = "failed"
        job["error"] = {"message": message, "code": code}
        job["error_status"] = status
        _finish_locked(job)


def _reclaim_after_job() -> None:
    # gc.collect() stops the interpreter. A folder of small documents must not
    # trigger a full heap scan for every file while the user is opening one.
    global _last_reclaim
    if not _RECLAIM_LOCK.acquire(blocking=False):
        return
    try:
        if time.monotonic() - _last_reclaim >= 1.0:
            reclaim_memory()
            _last_reclaim = time.monotonic()
    finally:
        _RECLAIM_LOCK.release()


def _worker(lane: _Lane) -> None:
    semaphore = heavy_semaphore if lane is _HEAVY_LANE else light_semaphore
    try:
        while True:
            with _LOCK:
                if not lane.eligible_count():
                    return
            # Other API routes use the same semaphore. Pick the file only after
            # acquiring it so a promotion can overtake queued work during contention.
            if not semaphore.acquire(timeout=0.05):
                continue
            try:
                with _LOCK:
                    if not lane.eligible_count():
                        continue
                    job = lane.take()
                    was_normal = job["priority"] == "normal"
                    attempt_gen = job["run_gen"]
                    attempt_cancel = job["cancel"]
                    attempt_payload = job.get("payload") or {}
                    base_context = job.get("context")
                    attempt_context = base_context.copy() if base_context is not None else copy_context()
                    job["active_attempts"] = job.get("active_attempts", 0) + 1
                    job["pending_reschedule"] = False
                    _set_status(job, "running", "正在处理")
                try:
                    _run(job, attempt_gen, attempt_cancel, attempt_payload, attempt_context)
                finally:
                    with _LOCK:
                        lane.running -= 1
                        if was_normal:
                            lane.normal_running -= 1
                        job["active_attempts"] = max(0, job.get("active_attempts", 1) - 1)
                        if (
                            job["active_attempts"] == 0
                            and job.get("pending_reschedule")
                            and not job.get("_finished")
                            and job["status"] == "queued"
                        ):
                            job["pending_reschedule"] = False
                            _schedule_locked(job)
            finally:
                semaphore.release()
            _reclaim_after_job()
    finally:
        with _LOCK:
            lane.workers -= 1
            _wake_locked(lane)
