import os
import sqlite3
import threading
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from fastapi.testclient import TestClient


def _probe_write_lock(db_path: Path) -> str:
    """Try to take SQLite's write lock without waiting; returns "free" or the error text."""
    conn = sqlite3.connect(db_path, timeout=0)
    try:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("ROLLBACK")
        return "free"
    except sqlite3.OperationalError as exc:
        return str(exc)
    finally:
        conn.close()


class WriteLockWindowTest(unittest.TestCase):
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

        self.db_mod = db_mod
        self.client = TestClient(create_app())
        response = self.client.post(
            "/api/auth/register",
            json={"username": "alice", "email": "alice@example.com", "password": "secret12", "display_name": "Alice"},
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.db_path = Path(db_mod.engine.url.database)

    def tearDown(self):
        for key, value in self.previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self.tmp.cleanup()

    def test_office_export_runs_without_holding_the_database_write_lock(self):
        item = {
            "id": "e1",
            "original_text": "林嘉禾",
            "redacted_text": "{{人名_0001}}",
            "entity_type": "PERSON",
            "source": "rule",
            "confidence": "0.9",
            "start": 2,
            "end": 5,
        }
        recognized = {
            "source_text": "原告林嘉禾起诉。",
            "redacted_text": "原告{{人名_0001}}起诉。",
            "redaction_map": {"items": [item], "redaction_mode": "placeholder"},
        }
        seen: list[str] = []

        def slow_export(_payload):
            seen.append(_probe_write_lock(self.db_path))
            return {"file_base64": ""}

        with (
            mock.patch("app.services.engine.redact_docx_payload", return_value=recognized),
            mock.patch("app.services.engine.export_redacted_docx_payload", side_effect=slow_export),
        ):
            response = self.client.post(
                "/api/redact-docx",
                json={
                    "filename": "判决书.docx",
                    "file_base64": "UEsDBA==",
                    "existing_map": {"items": [item]},
                    "enable_raner": False,
                },
            )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(seen, ["free"])
        self.assertEqual(self.client.get("/api/lexicon").json()["count"], 1)

    def test_concurrent_whitelist_adds_of_the_same_value_all_succeed(self):
        statuses: list[int] = []
        barrier = threading.Barrier(8)

        def add():
            barrier.wait()
            statuses.append(
                self.client.post("/api/redaction-config/whitelist", json={"values": ["鲁迅"]}).status_code
            )

        threads = [threading.Thread(target=add) for _ in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(statuses, [200] * 8)
        items = self.client.get("/api/redaction-config/whitelist").json()["items"]
        self.assertEqual([row["value"] for row in items], ["鲁迅"])

    def test_concurrent_saves_of_one_document_with_different_maps_all_succeed(self):
        text = "甲" * 2000
        uploaded = self.client.post(
            "/api/documents/upload", files={"file": ("表格.txt", text.encode("utf-8"), "text/plain")}
        )
        self.assertEqual(uploaded.status_code, 200, uploaded.text)
        doc_id = uploaded.json()["id"]

        def workspace(count: int) -> dict:
            items = [
                {
                    "id": f"e{i}",
                    "original_text": "甲",
                    "redacted_text": "{{编号_0001}}",
                    "entity_type": "OTHER_NUMBER",
                    "source": "rule",
                    "confidence": "0.9",
                    "start": i,
                    "end": i + 1,
                }
                for i in range(count)
            ]
            return {"sourceText": text, "redactionMap": {"items": items, "redaction_mode": "placeholder"}}

        first = self.client.put(f"/api/documents/{doc_id}", json={"workspace": workspace(300)})
        self.assertEqual(first.status_code, 200, first.text)
        statuses: list[int] = []
        barrier = threading.Barrier(12)

        def save(count: int):
            barrier.wait()
            statuses.append(
                self.client.put(f"/api/documents/{doc_id}", json={"workspace": workspace(count)}).status_code
            )

        threads = [threading.Thread(target=save, args=(400 + 100 * i,)) for i in range(12)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(statuses, [200] * 12)

    def test_first_map_saved_by_two_requests_does_not_collide(self):
        from app.services import document_service as docs
        from app.core.orm import Document

        uploaded = self.client.post(
            "/api/documents/upload", files={"file": ("新文件.txt", "原告林嘉禾。".encode("utf-8"), "text/plain")}
        )
        doc_id = uploaded.json()["id"]
        item = {"id": "e1", "original_text": "林嘉禾", "redacted_text": "{{人名_0001}}", "entity_type": "PERSON", "start": 2, "end": 5}
        with self.db_mod.SessionLocal() as first, self.db_mod.SessionLocal() as second:
            doc_a, doc_b = first.get(Document, doc_id), second.get(Document, doc_id)
            self.assertIsNone(doc_a.redaction_map)
            self.assertIsNone(doc_b.redaction_map)
            docs.persist_map(first, doc_a, {"items": [item]})
            first.commit()
            docs.persist_map(second, doc_b, {"items": [item, {**item, "id": "e2", "start": 0, "end": 1}]})
            second.commit()
        with self.db_mod.SessionLocal() as check:
            doc = check.get(Document, doc_id)
            self.assertEqual(doc.redaction_map.total, 2)
            self.assertEqual(len(docs.stored_redaction_map(doc)["items"]), 2)

    def test_concurrent_saves_that_add_the_same_lexicon_entry_all_succeed(self):
        text = "原告上海云帆信息科技有限公司。"
        uploaded = self.client.post(
            "/api/documents/upload", files={"file": ("判决书.txt", text.encode("utf-8"), "text/plain")}
        )
        self.assertEqual(uploaded.status_code, 200, uploaded.text)
        doc_id = uploaded.json()["id"]
        workspace = {
            "sourceText": text,
            "redactedText": "原告{{机构_0001}}。",
            "redactionMap": {
                "items": [
                    {
                        "id": "e1",
                        "original_text": "上海云帆信息科技有限公司",
                        "redacted_text": "{{机构_0001}}",
                        "entity_type": "ORGANIZATION",
                        "source": "rule",
                        "confidence": "0.9",
                        "start": 2,
                        "end": 14,
                    }
                ],
                "redaction_mode": "placeholder",
            },
        }
        statuses: list[int] = []
        barrier = threading.Barrier(8)

        def save():
            barrier.wait()
            statuses.append(self.client.put(f"/api/documents/{doc_id}", json={"workspace": workspace}).status_code)

        threads = [threading.Thread(target=save) for _ in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(statuses, [200] * 8)

    def test_plan_c_global_lexicon_and_lightweight_per_file_map(self):
        import json
        from sqlalchemy import func, select
        from app.core.orm import Document, EntityRow, LexiconEntry
        from app.services import document_service as docs

        text = "甲方：上海云帆信息科技有限公司，联系人：林嘉禾，电话：13800138000。"
        up = self.client.post(
            "/api/documents/upload", files={"file": ("主合同.txt", text.encode("utf-8"), "text/plain")}
        )
        self.assertEqual(up.status_code, 200, up.text)
        doc_id = up.json()["id"]

        redacted = self.client.post(
            "/api/redact-text",
            json={
                "text": text,
                "document_id": doc_id,
                "entity_types": ["PHONE"],
                "enable_raner": False,
                "capture_recognition_snapshot": True,
            },
        )
        self.assertEqual(redacted.status_code, 200, redacted.text)
        redacted_payload = redacted.json()
        redacted_text = redacted_payload["redacted_text"]
        self.assertTrue("{{电话_0001}}" in redacted_text or "{{PHONE_0001}}" in redacted_text)

        # 1. Verify DB storage is deduplicated and lightweight under Plan C
        with self.db_mod.SessionLocal() as db:
            doc = db.get(Document, doc_id)
            raw_ws = json.loads(doc.workspace_json)
            self.assertNotIn("redactionMap", raw_ws)
            self.assertNotIn("recognitionSnapshot", raw_ws)
            raw_map = json.loads(doc.redaction_map.payload_json)
            for item in raw_map["items"]:
                self.assertNotIn("original_text", item)
            entity_row_count = db.scalar(select(func.count()).select_from(EntityRow))
            self.assertEqual(entity_row_count, 0)
            lex_count = db.scalar(select(func.count()).select_from(LexiconEntry))
            self.assertGreaterEqual(lex_count, 1)
            # Snapshot is externalized on disk and still readable
            self.assertIsNotNone(docs.stored_recognition_snapshot(doc))

        # 2. Verify API hydration returns complete items with original_text intact
        fetched = self.client.get(f"/api/documents/{doc_id}").json()
        phone_items = [i for i in fetched["redactionMap"]["items"] if i["entity_type"] == "PHONE"]
        self.assertEqual(len(phone_items), 1)
        self.assertEqual(phone_items[0]["original_text"], "13800138000")
        self.assertIn(phone_items[0]["redacted_text"], {"{{电话_0001}}", "{{PHONE_0001}}"})

        # 3. Delete the source document completely, then verify restoration still works via global UserLexicon!
        deleted = self.client.delete(f"/api/documents/{doc_id}")
        self.assertEqual(deleted.status_code, 200)
        restored = self.client.post("/api/restore-text", json={"redacted_text": f"请致电 {redacted_text}"})
        self.assertEqual(restored.status_code, 200, restored.text)
        self.assertIn("13800138000", restored.json()["restored_text"])


class GracefulShutdownTest(unittest.TestCase):
    def test_server_stops_waiting_for_stuck_requests(self):
        from app import server

        with mock.patch("uvicorn.run") as run, mock.patch("app.api.web.create_app", return_value=object()):
            server.run(host="127.0.0.1", port=0, reload=False)
        self.assertLessEqual(run.call_args.kwargs.get("timeout_graceful_shutdown") or 10**9, 15)


if __name__ == "__main__":
    unittest.main()
