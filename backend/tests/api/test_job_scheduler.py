"""Exercise queue limits, fairness, and cooperative stopping with synthetic work only."""

import threading
import time
from contextlib import ExitStack
from contextvars import ContextVar

import pytest
from fastapi import HTTPException

from app.api.routers import workbench
from app.services import jobs


def until(predicate):
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.002)
    assert predicate()


@pytest.fixture
def scheduler(monkeypatch):
    # Use a gate that can also be held by another (non-job) API operation.
    lane = jobs._Lane("heavy", 2, 1)
    gate = threading.BoundedSemaphore(2)
    monkeypatch.setattr(jobs, "_HEAVY_LANE", lane)
    monkeypatch.setattr(jobs, "heavy_semaphore", gate)
    monkeypatch.setattr(jobs, "reclaim_memory", lambda: None)
    for name in ("_JOBS", "_FINISHED", "_DELIVERED", "_ACTIVE_DOCUMENTS"):
        monkeypatch.setattr(jobs, name, {})
    monkeypatch.setattr(jobs, "_active_count", 0)
    monkeypatch.setattr(jobs, "_payload_bytes", 0)
    monkeypatch.setattr(jobs, "_finished_bytes", 0)
    yield lane, gate
    for job_id in list(jobs._JOBS):
        jobs.cancel(job_id, "owner")
    until(lambda: lane.workers == 0)


def enqueue(label, **kwargs):
    return jobs.enqueue("owner", "redact-text", {"label": label}, **kwargs)["job_id"]


def test_queue_flood_bounded_workers_memory_admission_and_cleanup(scheduler, monkeypatch):
    lane, gate = scheduler
    executed = []
    monkeypatch.setattr(workbench, "execute_background_job", lambda *_: executed.append(1) or {})
    with gate, gate:
        ids = [enqueue(i) for i in range(1024)]
        assert lane.workers == 1
        with pytest.raises(HTTPException) as overflow:
            enqueue(1024)
        assert overflow.value.status_code == 429
        assert jobs.control(ids[-1], "owner", "promote")["priority"] == "foreground"
        assert lane.workers == 2
        assert len(jobs.get_statuses(ids[:1000], "owner")) == 1000
        for job_id in ids:
            assert jobs.cancel(job_id, "owner")["status"] == "cancelled"
        assert jobs._active_count == jobs._payload_bytes == 0
        assert not lane.normal and not lane.foreground
        monkeypatch.setattr(jobs, "_MAX_PAYLOAD_BYTES", 1024)
        one = enqueue("x" * 650)
        with pytest.raises(HTTPException) as too_many_bytes:
            enqueue("y" * 650)
        assert too_many_bytes.value.status_code == 429
        with pytest.raises(HTTPException) as too_large:
            enqueue("z" * 2048)
        assert too_large.value.status_code == 413
        assert jobs.cancel(one, "owner")["status"] == "cancelled"
        until(lambda: lane.workers == 0)
    assert not executed


def test_promotion_fifo_and_fairness_while_shared_gate_is_busy(scheduler, monkeypatch):
    lane, gate = scheduler
    # Only one worker dispatches so the start order can be checked deterministically.
    lane.capacity = 1
    starts = []
    marker = ContextVar("job_test_marker")
    def record(owner, kind, payload):
        starts.append((payload["label"], marker.get()))
        return {}
    monkeypatch.setattr(workbench, "execute_background_job", record)
    with ExitStack() as stack:
        stack.enter_context(gate)
        stack.enter_context(gate)
        ids = []
        for i in range(8):
            token = marker.set(i)
            try:
                ids.append(enqueue(i))
            finally:
                marker.reset(token)
        for i in (7, 6, 5, 4):
            jobs.control(ids[i], "owner", "promote")
        assert jobs.control(ids[2], "owner", "pause")["status"] == "paused"
        assert jobs.control(ids[2], "owner", "resume")["status"] == "queued"
        assert jobs.cancel(ids[3], "owner")["status"] == "cancelled"
    until(lambda: lane.workers == 0)
    assert starts == [(i, i) for i in (7, 6, 5, 0, 4, 1, 2)]


def test_foreground_slot_and_late_cancel_after_last_checkpoint(scheduler, monkeypatch):
    lane, gate = scheduler
    background = threading.Event()
    foreground = threading.Event()
    finish = threading.Event()
    def work(owner, kind, payload):
        if payload["label"] == "first":
            background.set()
            assert finish.wait(5)
        elif payload["label"] == "selected":
            foreground.set()
        return {"committed": True}
    monkeypatch.setattr(workbench, "execute_background_job", work)
    first = enqueue("first")
    try:
        assert background.wait(5)
        queued = enqueue("batch")
        selected = enqueue("selected")
        assert jobs.get_job(queued, "owner")["status"] == "queued"
        assert jobs.control(selected, "owner", "promote")["priority"] == "foreground"
        assert foreground.wait(5)
        assert jobs.get_job(queued, "owner")["status"] == "queued"
        assert jobs.cancel(first, "owner")["status"] == "cancelled"
    finally:
        finish.set()
    until(lambda: lane.workers == 0)
    assert jobs.get_job(first, "owner")["status"] == "cancelled"
    assert jobs.get_job(first, "owner")["result"] is None


def test_result_budget_prefers_fetched_results(scheduler, monkeypatch):
    lane, gate = scheduler
    monkeypatch.setattr(workbench, "execute_background_job", lambda *_: {"file_base64": "A" * 1024})
    monkeypatch.setattr(jobs, "_MAX_FINISHED_BYTES", 1024)
    with gate, gate:
        ids = [enqueue(i) for i in range(2)]
    until(lambda: lane.workers == 0)
    assert [item["job_id"] for item in jobs.get_statuses(ids, "owner")] == ids
    assert jobs.get_job(ids[0], "owner")["result"]["file_base64"] == "A" * 1024
    assert jobs.get_job(ids[1], "owner")["result"]["file_base64"] == "A" * 1024
    assert set(jobs._FINISHED) == {ids[1]}


def test_worker_creation_failure_releases_admission(scheduler, monkeypatch):
    lane, _ = scheduler
    def no_thread(_):
        raise RuntimeError("synthetic worker limit")
    monkeypatch.setattr(threading.Thread, "start", no_thread)
    job_id = enqueue("retryable")
    result = jobs.get_job(job_id, "owner")
    assert result["status"] == "failed"
    assert result["error"]["status"] == 503
    assert lane.workers == jobs._active_count == jobs._payload_bytes == 0
    assert not lane.normal


def test_immediate_resume_while_paused_attempt_is_still_running_does_not_reenter_context(scheduler, monkeypatch):
    lane, _ = scheduler
    lane.capacity = 2
    lane.normal_limit = 2
    marker = ContextVar("pause_resume_marker")
    entered_first = threading.Event()
    release_first = threading.Event()
    active_now = 0
    max_concurrent = 0
    seen_markers = []
    call_count = 0

    def work(owner, kind, payload):
        nonlocal active_now, max_concurrent, call_count
        call_count += 1
        attempt = call_count
        active_now += 1
        max_concurrent = max(max_concurrent, active_now)
        try:
            seen_markers.append(marker.get())
            if attempt == 1:
                entered_first.set()
                assert release_first.wait(5)
                jobs.raise_if_cancelled()
            return {"attempt": attempt}
        finally:
            active_now -= 1

    monkeypatch.setattr(workbench, "execute_background_job", work)
    token = marker.set("ctx-value")
    try:
        job_id = enqueue("pause-resume-race")
    finally:
        marker.reset(token)

    try:
        assert entered_first.wait(5)
        assert jobs.control(job_id, "owner", "pause")["status"] == "paused"
        assert jobs.control(job_id, "owner", "resume")["status"] == "queued"
        time.sleep(0.05)
        assert max_concurrent == 1
        assert jobs.get_job(job_id, "owner")["status"] == "queued"
    finally:
        release_first.set()

    until(lambda: jobs.get_job(job_id, "owner")["status"] in jobs.TERMINAL)
    until(lambda: lane.workers == 0)
    final = jobs.get_job(job_id, "owner")
    assert final["status"] == "done", final
    assert final["result"] == {"attempt": 2}
    assert seen_markers == ["ctx-value", "ctx-value"]
    assert max_concurrent == 1
