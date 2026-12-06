"""Background jobs stay off the request thread and can be cancelled."""

import os
import threading
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from fastapi import HTTPException
from fastapi.testclient import TestClient


class JobApiTest(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        root = Path(self.tmp.name)
        self.previous = {
            key: os.environ.get(key)
            for key in ("SZZZ_DATA_DIR", "SZZZ_ADMIN_USERNAME", "SZZZ_ADMIN_PASSWORD", "SZZZ_LEXICON_ISOLATE")
        }
        os.environ["SZZZ_DATA_DIR"] = str(root / "data")
        os.environ["SZZZ_ADMIN_USERNAME"] = "admin"
        os.environ["SZZZ_ADMIN_PASSWORD"] = "admin12345"
        os.environ["SZZZ_LEXICON_ISOLATE"] = "1"
        import app.core.db as db_mod

        db_mod.engine = None
        db_mod.SessionLocal = None
        from app.api.web import create_app

        self.client = TestClient(create_app())
        self.client.post(
            "/api/auth/register",
            json={"email": "alice@example.com", "username": "alice", "password": "secret12", "display_name": "alice"},
        )

    def tearDown(self):
        # SQLite pools keep files open on Windows until explicitly disposed.
        self.client.close()
        import app.core.db as db_mod
        if db_mod.engine is not None:
            db_mod.engine.dispose()
        for key, value in self.previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self.tmp.cleanup()

    def _upload(self) -> str:
        response = self.client.post(
            "/api/documents/upload",
            files={"file": ("a.txt", "联系人：李四。".encode("utf-8"), "text/plain")},
        )
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()["id"]

    def test_redact_text_job_finishes_with_the_sync_shape(self):
        document_id = self._upload()
        created = self.client.post(
            "/api/jobs",
            json={
                "kind": "redact-text",
                "document_id": document_id,
                "payload": {"text": "联系人：李四。", "enable_raner": False, "document_id": document_id},
            },
        )
        self.assertEqual(created.status_code, 202, created.text)
        body = created.json()
        self.assertEqual(body["status"], "queued")
        job_id = body["job_id"]
        deadline = time.time() + 30
        view = {}
        while time.time() < deadline:
            view = self.client.get(f"/api/jobs/{job_id}").json()
            if view["status"] in {"done", "failed", "cancelled"}:
                break
            time.sleep(0.05)
        self.assertEqual(view["status"], "done", view)
        self.assertIn("redaction_map", view["result"])
        self.assertIsNone(view["error"])
        self.assertIn("phase", view["progress"])

        self.client.post("/api/auth/logout")
        self.client.post(
            "/api/auth/register",
            json={"email": "bob@example.com", "username": "bob", "password": "secret12", "display_name": "bob"},
        )
        hidden = self.client.get(f"/api/jobs/{job_id}")
        self.assertEqual(hidden.status_code, 404, hidden.text)
        missing = self.client.get("/api/jobs/does-not-exist")
        self.assertEqual(missing.status_code, 404, missing.text)

    def test_stale_snapshot_job_exposes_conflict_status_for_fresh_recognition(self):
        document_id = self._upload()
        # A legacy document has no usable snapshot. The async endpoint must
        # carry the same 409 as the sync endpoint so the UI can run recognition.
        created = self.client.post("/api/jobs", json={
            "kind": "reproject", "document_id": document_id,
            "payload": {"entity_types": ["PERSON"], "reset_review": True},
        })
        self.assertEqual(created.status_code, 202, created.text)
        job_id = created.json()["job_id"]
        deadline = time.time() + 30
        while time.time() < deadline:
            view = self.client.get(f"/api/jobs/{job_id}").json()
            if view["status"] in {"done", "failed", "cancelled"}:
                break
            time.sleep(0.05)
        self.assertEqual(view["status"], "failed", view)
        self.assertEqual(view["error"]["code"], "http")
        self.assertEqual(view["error"].get("status"), 409)

    def test_cancel_stops_the_worker_and_keeps_the_document(self):
        document_id = self._upload()
        started = threading.Event()

        def slow(payload):
            from app.core.job_cancel import raise_if_cancelled

            started.set()
            for _ in range(400):
                raise_if_cancelled()
                time.sleep(0.05)
            return {"redacted_text": payload.get("text") or "", "redaction_map": {"items": []}}

        import app.services.engine as engine

        original = engine.redact_text_payload
        engine.redact_text_payload = slow
        job_id = ""
        try:
            created = self.client.post(
                "/api/jobs",
                json={
                    "kind": "redact-text",
                    "document_id": document_id,
                    "payload": {"text": "联系人：李四。", "enable_raner": False, "document_id": document_id},
                },
            )
            self.assertEqual(created.status_code, 202, created.text)
            job_id = created.json()["job_id"]
            self.assertTrue(started.wait(5), "job did not start")
            listed = self.client.get("/api/documents")
            self.assertEqual(listed.status_code, 200, listed.text)
            self.assertLess(listed.elapsed.total_seconds(), 1.0, listed.elapsed)
            cancelled = self.client.post(f"/api/jobs/{job_id}/cancel")
            self.assertEqual(cancelled.status_code, 200, cancelled.text)
            self.assertEqual(cancelled.json()["job_id"], job_id)
            self.assertIn(cancelled.json()["status"], {"cancelling", "cancelled"})
            deadline = time.time() + 5
            status = "running"
            while time.time() < deadline:
                status = self.client.get(f"/api/jobs/{job_id}").json()["status"]
                if status == "cancelled":
                    break
                time.sleep(0.05)
            self.assertEqual(status, "cancelled")
        finally:
            engine.redact_text_payload = original

    def test_duplicate_submission_reattaches_to_the_active_job(self):
        document_id = self._upload()
        started = threading.Event()
        release = threading.Event()

        def slow(payload):
            started.set()
            release.wait(5)
            return {"redacted_text": payload.get("text") or "", "redaction_map": {"items": []}}

        import app.services.engine as engine

        original = engine.redact_text_payload
        engine.redact_text_payload = slow
        try:
            request = {
                "kind": "redact-text",
                "document_id": document_id,
                "payload": {"text": "联系人：李四。", "enable_raner": False, "document_id": document_id},
            }
            first = self.client.post("/api/jobs", json=request)
            self.assertEqual(first.status_code, 202, first.text)
            job_id = first.json()["job_id"]
            self.assertTrue(started.wait(5), "job did not start")

            duplicate = self.client.post("/api/jobs", json=request)
            self.assertEqual(duplicate.status_code, 202, duplicate.text)
            self.assertEqual(duplicate.json()["job_id"], first.json()["job_id"])
            self.assertTrue(duplicate.json()["reused"])

            active = self.client.get("/api/jobs/active", params={"document_id": document_id})
            self.assertEqual(active.status_code, 200, active.text)
            self.assertEqual(active.json()["job_id"], first.json()["job_id"])
            self.assertIn(active.json()["status"], {"queued", "running"})
        finally:
            release.set()
            deadline = time.time() + 5
            while job_id and time.time() < deadline:
                if self.client.get(f"/api/jobs/{job_id}").json().get("status") in {"done", "failed", "cancelled"}:
                    break
                time.sleep(0.05)
            engine.redact_text_payload = original

    def test_job_controls_batch_status_and_native_import_reservation(self):
        from concurrent.futures import ThreadPoolExecutor
        from app.api.routers import workbench
        from app.core.job_cancel import raise_if_cancelled
        from app.services import jobs

        document_id = self._upload()
        entered = threading.Event()
        release = threading.Event()
        attempts = []

        def process(owner, kind, payload):
            attempts.append(owner)
            entered.set()
            if not release.wait(10):
                raise AssertionError("worker was not released")
            raise_if_cancelled()
            return {"success": True}

        body = {"kind": "redact-text", "document_id": document_id}
        with patch.object(workbench, "execute_background_job", side_effect=process):
            created = self.client.post("/api/jobs", json=body)
            self.assertEqual(created.status_code, 202, created.text)
            job_id = created.json()["job_id"]
            self.assertTrue(entered.wait(5))
            try:
                owner = attempts[0]
                with ThreadPoolExecutor(max_workers=6) as pool:
                    retries = list(pool.map(lambda _: jobs.enqueue(owner, body["kind"], body), range(16)))
                self.assertTrue(all(r["reused"] and r["job_id"] == job_id for r in retries))
                pause = self.client.post(f"/api/jobs/{job_id}/pause").json()
                self.assertEqual(pause["status"], "paused")
                active = self.client.get("/api/jobs/active").json()["items"]
                self.assertEqual([row["job_id"] for row in active], [job_id])
                self.assertNotIn("result", active[0])
                self.assertEqual(self.client.post("/api/jobs", json={**body, "kind": "reproject"}).status_code, 409)
            finally:
                release.set()
            self.assertEqual(self.client.get("/api/jobs/active", params={"document_id": document_id}).json()["status"], "paused")
            # A source write on another file must not block job controls.
            with ThreadPoolExecutor(max_workers=1) as pool:
                with jobs.reserve_document_source_change("another-file", owner):
                    promotion = pool.submit(self.client.post, f"/api/jobs/{job_id}/promote")
                    self.assertEqual(promotion.result(timeout=3).json()["priority"], "foreground")
            with self.assertRaises(HTTPException) as conflict:
                with jobs.reserve_document_source_change(document_id, owner):
                    self.fail("paused job lost the source reservation")
            self.assertEqual(conflict.exception.status_code, 409)
            self.assertEqual(self.client.post(f"/api/jobs/{job_id}/resume").json()["status"], "queued")
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                v = self.client.get(f"/api/jobs/{job_id}").json()
                if v["status"] == "done":
                    break
                time.sleep(0.01)
            self.assertEqual(v["result"], {"success": True})
            self.assertEqual(attempts, [owner, owner])
            self.assertEqual(self.client.get("/api/jobs/active").json()["items"], [])
            with ThreadPoolExecutor(max_workers=1) as pool:
                with jobs.reserve_document_source_change(document_id, owner):
                    submission = pool.submit(self.client.post, "/api/jobs", json=body)
                    self.assertEqual(submission.result(timeout=3).status_code, 409)
        response = self.client.post("/api/jobs/statuses", json={"job_ids": ["missing", job_id, job_id]})
        rows = response.json()["items"]
        self.assertEqual([row["status"] for row in rows], ["done"])
        self.assertNotIn("result", rows[0])
        self.assertEqual(self.client.post("/api/jobs/statuses", json={"job_ids": ["missing"] * 1001}).status_code, 422)
        self.client.post("/api/auth/logout")
        self.client.post("/api/auth/register", json={"email": "bob@example.com", "username": "bob", "password": "secret12", "display_name": "bob"})
        self.assertEqual(self.client.post("/api/jobs/statuses", json={"job_ids": [job_id]}).json()["items"], [])
        for action in ("cancel", "promote", "pause", "resume"):
            self.assertEqual(self.client.post(f"/api/jobs/{job_id}/{action}").status_code, 404)

    def test_sync_redact_still_returns_the_old_body(self):
        response = self.client.post(
            "/api/redact-text",
            json={"text": "联系人：李四。", "enable_raner": False},
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertIn("redaction_map", response.json())

    def test_saving_results_remains_running_until_persistence_finishes(self):
        from app.api.routers import workbench

        document_id = self._upload()
        saving = threading.Event()
        release = threading.Event()
        original = workbench._maybe_persist

        def persist(*args, **kwargs):
            saving.set()
            if not release.wait(10):
                raise RuntimeError("test did not release persistence")
            return original(*args, **kwargs)

        with patch.object(workbench, "_maybe_persist", side_effect=persist):
            try:
                created = self.client.post("/api/jobs", json={
                    "kind": "redact-text", "document_id": document_id,
                    "payload": {"text": "电话13800138000", "enable_raner": False,
                                "document_id": document_id},
                })
                self.assertEqual(created.status_code, 202, created.text)
                job_id = created.json()["job_id"]
                self.assertTrue(saving.wait(5), "job never reached persistence")
                snapshot = self.client.get(f"/api/jobs/{job_id}").json()
                self.assertEqual(snapshot["status"], "running")
                self.assertEqual(snapshot["progress"]["phase"], "saving")
                self.assertEqual(snapshot["progress"]["total"], 0)
                self.assertIsNone(snapshot["result"])
            finally:
                release.set()
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline:
                snapshot = self.client.get(f"/api/jobs/{job_id}").json()
                if snapshot["status"] in {"done", "failed", "cancelled"}:
                    break
                time.sleep(0.02)
            self.assertEqual(snapshot["status"], "done", snapshot)
            self.assertEqual(snapshot["progress"]["phase"], "done")
