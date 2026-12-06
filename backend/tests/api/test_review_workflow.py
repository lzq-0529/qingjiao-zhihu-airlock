import copy
import json
import os
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.domain.models import EntityItem, RedactionMap
from app.domain.restorer import applied_restore_map, require_complete_restoration, restoration_status
from app.domain.review_state import reconcile, source_digest


def item(value: str, token: str, start: int, *, confirmed: bool = False) -> dict:
    return EntityItem(
        id="PHONE_0001",
        original_text=value,
        redacted_text=token,
        entity_type="PHONE",
        source="regex",
        confidence=1.0,
        start=start,
        end=start + len(value),
        confirmed=confirmed,
    ).to_dict()


class ReviewMapContractTest(unittest.TestCase):
    def test_metadata_survives_model_roundtrip(self):
        excluded = item("13800138000", "【电话1】", 3)
        raw = {
            "source_file": "a.txt",
            "items": [],
            "exclusions": [excluded],
            "source_digest": "digest",
            "locked_types": ["PHONE"],
            "review_revision": 7,
        }
        result = RedactionMap.from_dict(raw).to_dict()
        self.assertEqual(result["exclusions"], [excluded])
        self.assertEqual(result["source_digest"], "digest")
        self.assertEqual(result["locked_types"], ["PHONE"])
        self.assertEqual(result["review_revision"], 7)

    def test_unmatched_restore_returns_no_applied_mapping(self):
        mapping = RedactionMap.from_dict(
            {"source_file": "a.txt", "items": [item("13800138000", "【电话1】", 0)]}
        )
        applied = applied_restore_map("changed.txt", "占位符已被删除", mapping)
        self.assertEqual(applied.items, [])

    def test_incomplete_restoration_is_detected_before_export(self):
        mapping = RedactionMap.from_dict(
            {"source_file": "a.txt", "items": [item("13800138000", "{{电话_0001}}", 0)]}
        )
        text = "{{电话_0001}} 与 {{机构_0099}}"
        status = restoration_status(text, mapping)
        self.assertEqual(status["applied_count"], 1)
        self.assertEqual(status["unmatched_count"], 1)
        self.assertEqual(status["unmatched_tokens"], ["{{机构_0099}}"])
        with self.assertRaisesRegex(ValueError, "不完整还原稿"):
            require_complete_restoration(text, mapping)

    def test_locked_type_keeps_reviewed_items_and_ignores_new_machine_proposals(self):
        text = "电话13800138000，备用13900139000"
        first = item("13800138000", "【电话9】", text.index("13800138000"), confirmed=True)
        second = item("13900139000", "【电话2】", text.index("13900139000"))
        previous = {
            "items": [first],
            "exclusions": [],
            "source_digest": source_digest(text),
            "locked_types": ["PHONE"],
            "review_revision": 3,
        }
        result = reconcile(text, {"source_file": "a.txt", "items": [first, second]}, previous)
        self.assertEqual([entry["original_text"] for entry in result["items"]], ["13800138000"])
        self.assertEqual(result["locked_types"], ["PHONE"])
        self.assertEqual(result["review_revision"], 3)

    def test_rerecognition_keeps_a_machine_proposal_this_run_missed(self):
        text = "电话13800138000，备用13900139000"
        found = item("13800138000", "【电话1】", text.index("13800138000"))
        missed = item("13900139000", "【电话2】", text.index("13900139000"))
        previous = {
            "items": [found, missed],
            "exclusions": [],
            "source_digest": source_digest(text),
            "review_revision": 2,
        }
        result = reconcile(text, {"source_file": "a.txt", "items": [found]}, previous)
        self.assertEqual(
            [entry["original_text"] for entry in result["items"]],
            ["13800138000", "13900139000"],
        )
        self.assertFalse(any(entry["confirmed"] for entry in result["items"]))

    def test_rerecognition_does_not_bring_back_an_excluded_field(self):
        text = "电话13800138000，备用13900139000"
        excluded = item("13900139000", "【电话2】", text.index("13900139000"))
        found = item("13800138000", "【电话1】", text.index("13800138000"))
        previous = {
            "items": [found],
            "exclusions": [excluded],
            "source_digest": source_digest(text),
            "review_revision": 2,
        }
        result = reconcile(text, {"source_file": "a.txt", "items": [found, excluded]}, previous)
        self.assertEqual([entry["original_text"] for entry in result["items"]], ["13800138000"])


class ReviewPersistenceApiTest(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        root = Path(self.tmp.name)
        self.previous = {
            "SZZZ_DATA_DIR": os.environ.get("SZZZ_DATA_DIR"),
            "SZZZ_ADMIN_USERNAME": os.environ.get("SZZZ_ADMIN_USERNAME"),
            "SZZZ_ADMIN_PASSWORD": os.environ.get("SZZZ_ADMIN_PASSWORD"),
            "SZZZ_LEXICON_ISOLATE": os.environ.get("SZZZ_LEXICON_ISOLATE"),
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
        response = self.client.post(
            "/api/auth/register",
            json={"email": "reviewer@example.com", "username": "reviewer", "password": "secret12", "display_name": "Reviewer"},
        )
        self.assertEqual(response.status_code, 200, response.text)

    def tearDown(self):
        for key, value in self.previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self.tmp.cleanup()

    def upload_text(self, text: str) -> str:
        response = self.client.post(
            "/api/documents/upload",
            files={"file": ("a.txt", text.encode("utf-8"), "text/plain")},
        )
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()["id"]

    def recognize(self, document_id: str, text: str, existing_map: dict | None = None) -> dict:
        payload = {
            "text": text,
            "source_file": "a.txt",
            "document_id": document_id,
            "enable_raner": False,
        }
        if existing_map is not None:
            payload["existing_map"] = existing_map
        response = self.client.post("/api/redact-text", json=payload)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def save_map(self, document_id: str, redaction_map: dict) -> None:
        response = self.client.put(
            f"/api/documents/{document_id}",
            json={"workspace": {"redactionMap": redaction_map}},
        )
        self.assertEqual(response.status_code, 200, response.text)

    def test_empty_or_stale_client_map_cannot_overwrite_persisted_review(self):
        text = "电话：13800138000"
        document_id = self.upload_text(text)
        baseline = self.recognize(document_id, text)
        reviewed = copy.deepcopy(baseline["redaction_map"])
        reviewed["items"][0]["confirmed"] = True
        reviewed["review_revision"] = 2
        self.save_map(document_id, reviewed)

        empty_result = self.recognize(document_id, text, {})
        self.assertEqual(
            empty_result["redaction_map"]["items"][0]["redacted_text"],
            baseline["redaction_map"]["items"][0]["redacted_text"],
        )
        self.assertTrue(empty_result["redaction_map"]["items"][0]["confirmed"])

        stale = copy.deepcopy(baseline["redaction_map"])
        stale["review_revision"] = 1
        stale_result = self.recognize(document_id, text, stale)
        self.assertEqual(
            stale_result["redaction_map"]["items"][0]["redacted_text"],
            baseline["redaction_map"]["items"][0]["redacted_text"],
        )
        self.assertEqual(stale_result["redaction_map"]["review_revision"], 2)

    def test_weaker_rerecognition_still_redacts_every_unconfirmed_field(self):
        text = "电话：13800138000，备用：13900139000"
        document_id = self.upload_text(text)
        baseline = self.recognize(document_id, text)
        self.assertEqual(len(baseline["redaction_map"]["items"]), 2)
        self.save_map(document_id, baseline["redaction_map"])

        weaker = {
            "source_text": text,
            "redacted_text": text,
            "redaction_map": {
                **baseline["redaction_map"],
                "items": baseline["redaction_map"]["items"][:1],
            },
            "redaction_hints": [],
        }
        with patch(
            "app.api.routers.workbench.engine.redact_text_payload",
            return_value=weaker,
        ):
            again = self.client.post(
                "/api/redact-text",
                json={
                    "text": text,
                    "source_file": "a.txt",
                    "document_id": document_id,
                    "enable_raner": False,
                },
            )

        self.assertEqual(again.status_code, 200, again.text)
        payload = again.json()
        self.assertEqual(len(payload["redaction_map"]["items"]), 2)
        self.assertNotIn("13800138000", payload["redacted_text"])
        self.assertNotIn("13900139000", payload["redacted_text"])

    def test_newer_client_revision_survives_save_request_race(self):
        text = "电话：13800138000"
        document_id = self.upload_text(text)
        baseline = self.recognize(document_id, text)
        reviewed = copy.deepcopy(baseline["redaction_map"])
        reviewed["items"][0]["confirmed"] = True
        reviewed["review_revision"] = 1

        result = self.recognize(document_id, text, reviewed)
        self.assertEqual(
            result["redaction_map"]["items"][0]["redacted_text"],
            baseline["redaction_map"]["items"][0]["redacted_text"],
        )
        self.assertTrue(result["redaction_map"]["items"][0]["confirmed"])

    def test_equal_revision_recognition_keeps_text_and_map_tokens_consistent(self):
        text = "联系人：张三，电话：13800138000"
        document_id = self.upload_text(text)
        baseline = self.recognize(document_id, text)
        legacy = copy.deepcopy(baseline["redaction_map"])
        legacy["review_revision"] = 0
        for index, item in enumerate(legacy["items"], start=1):
            item["redacted_text"] = f"【旧占位符{index}】"
        import app.core.db as db_mod
        from app.core.orm import Document

        with db_mod.SessionLocal() as db:
            document = db.get(Document, document_id)
            workspace = json.loads(document.workspace_json or "{}")
            workspace["redactionMap"] = legacy
            document.workspace_json = json.dumps(workspace, ensure_ascii=False)
            document.redaction_map.payload_json = json.dumps(
                legacy,
                ensure_ascii=False,
            )
            db.commit()

        response = self.client.post(
            "/api/redact-text",
            json={
                "text": text,
                "source_file": "a.txt",
                "document_id": document_id,
                "enable_raner": False,
                "placeholder_style": "typed_braces",
            },
        )
        self.assertEqual(response.status_code, 200, response.text)
        result = response.json()
        tokens = [
            item["redacted_text"]
            for item in result["redaction_map"]["items"]
        ]
        self.assertTrue(tokens)
        self.assertTrue(all(token.startswith("{{") for token in tokens))
        self.assertTrue(
            all(token in result["redacted_text"] for token in tokens)
        )

        stored = self.client.get(f"/api/documents/{document_id}")
        self.assertEqual(stored.status_code, 200, stored.text)
        workspace = stored.json()
        self.assertEqual(
            workspace["redactionMap"]["items"],
            result["redaction_map"]["items"],
        )
        self.assertEqual(workspace["redactedText"], result["redacted_text"])

    def test_word_table_control_migration_keeps_saved_review(self):
        from io import BytesIO
        from docx import Document
        from docx.oxml import OxmlElement

        doc = Document()
        cell = doc.add_table(rows=1, cols=1).cell(0, 0)
        paragraph = cell.paragraphs[0]
        paragraph.add_run("newform@example.test")
        control = OxmlElement("w:sdt")
        content = OxmlElement("w:sdtContent")
        paragraph._p.addprevious(control)
        control.append(content)
        content.append(paragraph._p)
        body = "保留决定。 13800138000；跳过 skip@example.test"
        doc.add_paragraph(body)
        stream = BytesIO()
        doc.save(stream)
        response = self.client.post("/api/documents/upload", files={"file": ("form.docx", stream.getvalue())})
        self.assertEqual(response.status_code, 200, response.text)
        document_id = response.json()["id"]
        old_source = "\n\n" + body + "\n"
        old_item = {**item("13800138000", "{{电话_0088}}", old_source.index("138"), confirmed=True),
                    "source": "manual"}
        excluded = {**item("skip@example.test", "{{邮箱_0077}}", old_source.index("skip")),
                    "id": "excluded-mail", "entity_type": "EMAIL"}
        previous = {"source_file": "form.docx", "items": [old_item], "exclusions": [excluded],
                    "source_digest": source_digest(old_source), "review_revision": 5, "locked_types": ["PHONE"]}
        saved = self.client.put(f"/api/documents/{document_id}",
                                json={"workspace": {"sourceText": old_source, "redactionMap": previous}})
        self.assertEqual(saved.status_code, 200, saved.text)
        request = {"document_id": document_id, "filename": "form.docx", "enable_raner": False,
                   "entity_types": ["EMAIL", "PHONE"], "capture_recognition_snapshot": True}
        from app.services import engine
        recognize = engine.redact_docx_payload
        started, release = Event(), Event()

        def delayed_recognition(payload):
            started.set()
            self.assertTrue(release.wait(10))
            return recognize(payload)

        with patch.object(engine, "redact_docx_payload", side_effect=delayed_recognition), ThreadPoolExecutor(1) as pool:
            pending = pool.submit(self.client.post, "/api/redact-docx", json=request)
            try:
                self.assertTrue(started.wait(10))
                previous["review_revision"] = 6
                self.save_map(document_id, previous)
            finally:
                release.set()
            self.assertEqual(pending.result(timeout=15).status_code, 409)
        response = self.client.post("/api/redact-docx", json=request)
        self.assertEqual(response.status_code, 200, response.text)
        result = response.json()
        self.assertTrue(result["source_text"].startswith(old_source))
        self.assertNotEqual(result["source_text"], old_source)
        workspace = self.client.get(f"/api/documents/{document_id}").json()
        for review in (result["redaction_map"], workspace["redactionMap"]):
            self.assertEqual(review["source_digest"], source_digest(result["source_text"]))
            self.assertEqual(review["review_revision"], 6)
            self.assertEqual(review["locked_types"], ["PHONE"])
            self.assertEqual([x["original_text"] for x in review["exclusions"]], ["skip@example.test"])
            active = {x["original_text"]: x for x in review["items"]}
            self.assertEqual(set(active), {"13800138000", "newform@example.test"})
            self.assertTrue(active["13800138000"]["confirmed"])
            self.assertEqual(active["13800138000"]["redacted_text"], old_item["redacted_text"])
        self.assertIn("skip@example.test", result["redacted_text"])
        self.assertNotIn("newform@example.test", result["redacted_text"])

    def test_word_recognition_finishing_after_confirm_all_keeps_reviewed_map(self):
        text = "电话：13800138000"
        document_id = self.upload_text(text)
        baseline = self.recognize(document_id, text)
        stale_map = copy.deepcopy(baseline["redaction_map"])
        stale_hint = {
            "id": "EMPTY_FIELD_1",
            "entity_type": "EMPTY_FIELD",
            "source": "empty-field-hint",
            "field_name": "联系电话",
            "confirmed": False,
        }
        started = Event()
        release = Event()

        recognition_result = {
            "source_text": text,
            "redacted_text": "电话：【电话1】",
            "redaction_map": stale_map,
            "redaction_hints": [stale_hint],
            "filename": "a_脱敏.docx",
            "file_base64": "ZmFrZQ==",
        }

        def delayed_recognition(_payload):
            started.set()
            self.assertTrue(release.wait(5), "test did not release delayed Word recognition")
            return copy.deepcopy(recognition_result)

        with (
            patch("app.api.routers.workbench.engine.redact_docx_payload", side_effect=delayed_recognition),
            patch(
                "app.api.routers.workbench.engine.export_redacted_docx_payload",
                return_value={
                    "redacted_text": "电话：【电话1】",
                    "filename": "a_脱敏.docx",
                    "file_base64": "ZmFrZQ==",
                },
            ),
            ThreadPoolExecutor(max_workers=1) as pool,
        ):
            request = pool.submit(
                self.client.post,
                "/api/redact-docx",
                json={
                    "filename": "a.docx",
                    "file_base64": "ZmFrZQ==",
                    "document_id": document_id,
                    "existing_map": stale_map,
                    "enable_raner": False,
                },
            )
            self.assertTrue(started.wait(5), "Word recognition did not start")
            reviewed = copy.deepcopy(stale_map)
            reviewed["items"] = [{**entry, "confirmed": True} for entry in reviewed["items"]]
            reviewed["review_revision"] = 1
            saved = self.client.put(
                f"/api/documents/{document_id}",
                json={
                    "workspace": {
                        "redactionMap": reviewed,
                        "hints": [{**stale_hint, "confirmed": True}],
                    },
                },
            )
            self.assertEqual(saved.status_code, 200, saved.text)
            release.set()
            response = request.result(timeout=10)

        self.assertEqual(response.status_code, 200, response.text)
        self.assertTrue(response.json()["redaction_map"]["items"][0]["confirmed"])
        self.assertTrue(response.json()["redaction_hints"][0]["confirmed"])
        stored = self.client.get(f"/api/documents/{document_id}").json()
        self.assertTrue(stored["redactionMap"]["items"][0]["confirmed"])
        self.assertTrue(stored["hints"][0]["confirmed"])

    def test_excluded_detection_is_not_written_to_cross_document_lexicon(self):
        text = "电话：13800138000"
        document_id = self.upload_text(text)
        excluded = item("13800138000", "【电话1】", text.index("13800138000"))
        redaction_map = {
            "source_file": "a.txt",
            "items": [],
            "exclusions": [excluded],
            "source_digest": source_digest(text),
            "locked_types": [],
            "review_revision": 1,
        }
        self.save_map(document_id, redaction_map)

        result = self.recognize(document_id, text, {})
        self.assertEqual(result["redaction_map"]["items"], [])
        status = self.client.get("/api/lexicon")
        self.assertEqual(status.status_code, 200, status.text)
        self.assertEqual(status.json()["count"], 0)

    def test_unbound_restore_uses_the_account_table(self):
        redacted = self.client.post(
            "/api/redact-text",
            json={"text": "电话：13800138000", "source_file": "a.txt", "enable_raner": False},
        )
        self.assertEqual(redacted.status_code, 200, redacted.text)
        response = self.client.post(
            "/api/restore-text",
            json={"redacted_text": redacted.json()["redacted_text"]},
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["restored_text"], "电话：13800138000")

    def test_rerecognized_document_still_restores_its_earlier_placeholders(self):
        text = "联系人：张三，电话：13800138000"
        document_id = self.upload_text(text)
        first = self.recognize(document_id, text)
        self.save_map(document_id, first["redaction_map"])
        earlier_draft = first["redacted_text"]
        narrower = {**first["redaction_map"], "items": [item for item in first["redaction_map"]["items"] if item["entity_type"] == "PHONE"]}
        self.save_map(document_id, narrower)
        response = self.client.post(
            "/api/restore-text",
            json={"document_id": document_id, "redacted_text": earlier_draft},
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["restored_text"], text)

    def test_restore_api_rejects_partial_output(self):
        text = "电话：13800138000"
        document_id = self.upload_text(text)
        redacted = self.recognize(document_id, text)
        self.save_map(document_id, redacted["redaction_map"])
        response = self.client.post(
            "/api/restore-text",
            json={
                "document_id": document_id,
                "redacted_text": f"{redacted['redacted_text']}；机构：{{{{机构_9999}}}}",
            },
        )
        self.assertEqual(response.status_code, 400, response.text)
        self.assertIn("不完整还原稿", response.json().get("error", ""))
