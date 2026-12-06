import json
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from fastapi.testclient import TestClient


class ChatFlowTest(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        root = Path(self.tmp.name)
        self.previous = {
            "SZZZ_DATA_DIR": os.environ.get("SZZZ_DATA_DIR"),
            "SZZZ_ADMIN_USERNAME": os.environ.get("SZZZ_ADMIN_USERNAME"),
            "SZZZ_ADMIN_PASSWORD": os.environ.get("SZZZ_ADMIN_PASSWORD"),
            "SZZZ_LEXICON_ISOLATE": os.environ.get("SZZZ_LEXICON_ISOLATE"),
            "SZZZ_LLM_CONFIG": os.environ.get("SZZZ_LLM_CONFIG"),
            "OPENAI_API_KEY": os.environ.get("OPENAI_API_KEY"),
        }
        os.environ["SZZZ_DATA_DIR"] = str(root / "data")
        os.environ["SZZZ_ADMIN_USERNAME"] = "admin"
        os.environ["SZZZ_ADMIN_PASSWORD"] = "admin12345"
        os.environ["SZZZ_LEXICON_ISOLATE"] = "1"
        os.environ["SZZZ_LLM_CONFIG"] = str(root / "llm.json")
        os.environ.pop("OPENAI_API_KEY", None)
        import app.core.db as db_mod

        db_mod.engine = None
        db_mod.SessionLocal = None
        self.db_mod = db_mod
        from app.api.web import create_app

        self.client = TestClient(create_app(), raise_server_exceptions=False)
        # The upload quick scan runs the NER model when 增强识别 is on; keep the real one out of tests.
        self.model_items = patch("app.services.engine._detect_model_items", return_value=[])
        self.model_items.start()
        self.addCleanup(self.model_items.stop)

    def tearDown(self):
        self.client.close()
        if self.db_mod.engine is not None:
            self.db_mod.engine.dispose()
        for key, value in self.previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self.tmp.cleanup()

    def _register(self, username: str = "mia"):
        response = self.client.post(
            "/api/auth/register",
            json={"email": f"{username}@example.com", "username": username, "password": "secret12", "display_name": username},
        )
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def _make_redacted(
        self,
        name: str = "合同.txt",
        *,
        original: str = "李四",
        token: str = "【人名1】",
    ):
        uploaded = self.client.post(
            "/api/documents/upload",
            files={"file": (name, f"联系人：{original}。".encode("utf-8"), "text/plain")},
        )
        self.assertEqual(uploaded.status_code, 200, uploaded.text)
        doc_id = uploaded.json()["id"]
        saved = self.client.put(
            f"/api/documents/{doc_id}",
            json={
                "workspace": {
                    "name": name,
                    "kind": "redacted",
                    "redactedText": f"联系人：{token}。",
                    "redactionMap": {
                        "items": [
                            {
                                "id": "person-1",
                                "entity_type": "PERSON",
                                "original_text": original,
                                "redacted_text": token,
                                "source": "manual",
                                "confidence": 1,
                                "start": 4,
                                "end": 4 + len(original),
                                "confirmed": True,
                            }
                        ],
                        "statistics": {"total": 1},
                    },
                }
            },
        )
        self.assertEqual(saved.status_code, 200, saved.text)
        return doc_id

    def _force_historical_workspace(self, document_id: str, workspace: dict) -> None:
        """Create a pre-uniqueness fixture without passing through today's save guard."""
        from app.services import document_service as docs
        from app.core.auth import new_id
        from app.core.orm import Document, RedactionMapRow

        assert self.db_mod.SessionLocal is not None
        with self.db_mod.SessionLocal() as session:
            document = session.get(Document, document_id)
            self.assertIsNotNone(document)
            legacy_map = workspace.get("redactionMap") or workspace.get("redaction_map") or {}
            # Historical invalid mappings predate both the HTTP guard and the
            # persistence guard. Seed their row directly, without teaching the
            # current writer to accept conflicting placeholders.
            docs.apply_workspace(session, document, {
                key: value for key, value in workspace.items()
                if key not in {"redactionMap", "redaction_map"}
            })
            row = document.redaction_map
            if row is None:
                row = RedactionMapRow(id=new_id(), document_id=document.id)
                session.add(row)
            row.payload_json = json.dumps(legacy_map, ensure_ascii=False)
            row.total = len(legacy_map.get("items") or [])
            document.kind = "redacted"
            document.status = "redacted"
            session.commit()

    def _make_historical_redacted(
        self,
        name: str,
        *,
        original: str,
        token: str,
    ) -> str:
        uploaded = self.client.post(
            "/api/documents/upload",
            files={"file": (name, f"联系人：{original}。".encode("utf-8"), "text/plain")},
        )
        self.assertEqual(uploaded.status_code, 200, uploaded.text)
        document_id = uploaded.json()["id"]
        self._force_historical_workspace(
            document_id,
            {
                "name": name,
                "kind": "redacted",
                "redactedText": f"联系人：{token}。",
                "redactionMap": {
                    "items": [
                        {
                            "id": "person-legacy",
                            "entity_type": "PERSON",
                            "original_text": original,
                            "redacted_text": token,
                            "source": "legacy",
                            "confidence": 1,
                            "start": 4,
                            "end": 4 + len(original),
                            "confirmed": True,
                        }
                    ],
                    "statistics": {"total": 1},
                },
            },
        )
        return document_id

    def _redact_document(
        self,
        name: str,
        text: str,
        entity_types: list[str],
    ) -> tuple[str, dict]:
        uploaded = self.client.post(
            "/api/documents/upload",
            files={"file": (name, text.encode("utf-8"), "text/plain")},
        )
        self.assertEqual(uploaded.status_code, 200, uploaded.text)
        doc_id = uploaded.json()["id"]
        redacted = self.client.post(
            "/api/redact-text",
            json={
                "document_id": doc_id,
                "source_file": name,
                "text": text,
                "entity_types": entity_types,
                "enable_raner": False,
                "placeholder_style": "typed_braces",
            },
        )
        self.assertEqual(redacted.status_code, 200, redacted.text)
        return doc_id, redacted.json()

    def test_source_file_cannot_enter_chat(self):
        self._register()
        uploaded = self.client.post(
            "/api/documents/upload",
            files={"file": ("原稿.txt", "李四的电话是13800138000。".encode("utf-8"), "text/plain")},
        )
        self.assertEqual(uploaded.status_code, 200, uploaded.text)
        doc_id = uploaded.json()["id"]
        listed = self.client.get("/api/documents").json()["items"]
        self.assertFalse(listed[0]["chat_safe"])
        blocked = self.client.post("/api/chat", json={"content": "摘要一下", "document_ids": [doc_id]})
        self.assertEqual(blocked.status_code, 400, blocked.text)
        self.assertIn("脱敏稿", blocked.json().get("error") or blocked.json().get("detail") or "")

    def _upload_auto(self, name: str, text: str) -> dict:
        uploaded = self.client.post(
            "/api/documents/upload",
            data={"kind": "auto"},
            files={"file": (name, text.encode("utf-8"), "text/plain")},
        )
        self.assertEqual(uploaded.status_code, 200, uploaded.text)
        return uploaded.json()

    def test_downloaded_redacted_copy_is_quotable_and_restores_through_its_job(self):
        self._register()
        job_id = self._make_redacted(token="{{人名_0001}}")
        copy = self._upload_auto("合同_脱敏_2.txt", "联系人：{{人名_0001}}。")
        self.assertEqual(copy["kind"], "redacted")
        self.assertEqual(copy["parent_id"], job_id)
        listed = {item["id"]: item for item in self.client.get("/api/documents").json()["items"]}
        self.assertTrue(listed[copy["id"]]["chat_safe"])

        calls = []

        def fake_run(messages, document=None, **kwargs):
            calls.append(document)
            return {"reply": "负责人是{{人名_0001}}。", "model": "test", "web_search": False, "generated": []}

        with patch("app.api.routers.chat.run_chat", side_effect=fake_run):
            response = self.client.post("/api/chat", json={"content": "负责人是谁", "document_ids": [copy["id"]]})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertIn("{{人名_0001}}", str(calls[0]))
        self.assertNotIn("李四", str(calls[0]))
        self.assertEqual(response.json()["messages"][-1]["restoration"]["content"], "负责人是李四。")

    def test_redacted_copy_hides_values_its_job_redacts(self):
        self._register()
        self._make_redacted(token="{{人名_0001}}")
        copy = self._upload_auto("合同_脱敏.txt", "联系人：{{人名_0001}}，经办人李四。")
        self.assertEqual(copy["redactedText"], "联系人：{{人名_0001}}，经办人{{人名_0001}}。")

    def test_redacted_copy_without_a_matching_job_is_still_quotable(self):
        self._register()
        copy = self._upload_auto("外来_脱敏.txt", "联系人：{{人名_0007}}。")
        self.assertEqual(copy["kind"], "redacted")
        self.assertIsNone(copy["parent_id"])
        listed = {item["id"]: item for item in self.client.get("/api/documents").json()["items"]}
        self.assertTrue(listed[copy["id"]]["chat_safe"])

    def test_blacked_out_export_of_a_job_is_quotable(self):
        self._register()
        job_id = self._make_redacted(name="合同.txt", token="{{人名_0001}}")
        import fitz

        pdf = fitz.open()
        pdf.new_page().insert_text((72, 72), "Contact: ", fontsize=12)
        data = pdf.tobytes()
        uploaded = self.client.post(
            "/api/documents/upload",
            data={"kind": "auto"},
            files={"file": ("合同_涂黑_2 (1).pdf", data, "application/pdf")},
        )
        self.assertEqual(uploaded.status_code, 200, uploaded.text)
        copy = uploaded.json()
        self.assertEqual(copy["kind"], "redacted")
        self.assertEqual(copy["parent_id"], job_id)
        self.assertNotIn("quick_scan", copy)
        self.assertIn("Contact", copy["redactedText"])
        self.assertNotIn("已上传", copy["redactedText"])

    def test_renamed_unredacted_pdf_is_not_taken_for_a_blacked_out_export(self):
        self._register()
        self._make_redacted(name="合同.txt", token="{{人名_0001}}")
        import fitz

        pdf = fitz.open()
        pdf.new_page().insert_text((72, 72), "联系人：李四", fontname="china-s", fontsize=12)
        uploaded = self.client.post(
            "/api/documents/upload",
            data={"kind": "auto"},
            files={"file": ("合同_涂黑.pdf", pdf.tobytes(), "application/pdf")},
        )
        self.assertEqual(uploaded.status_code, 200, uploaded.text)
        self.assertEqual(uploaded.json()["kind"], "source")
        self.assertGreater(uploaded.json()["quick_scan"]["chars"], 0)

    def test_blacked_out_export_that_still_shows_a_value_stays_an_original(self):
        self._register()
        self._make_redacted(name="合同.txt", token="{{人名_0001}}")
        leaked = self._upload_auto("合同_涂黑.txt", "联系人：李四。")
        self.assertEqual(leaked["kind"], "source")
        self.assertIsNone(leaked["parent_id"])

    def test_unrecognised_upload_reports_a_quick_scan(self):
        self._register()
        original = self._upload_auto("原稿.txt", "请联系 13800138000 或 test@example.com。")
        self.assertEqual(original["kind"], "source")
        labels = {entry["label"]: entry["count"] for entry in original["quick_scan"]["types"]}
        self.assertGreaterEqual(original["quick_scan"]["total"], 2)
        self.assertIn("电话", labels)
        self.assertIn("邮箱", labels)
        clean = self._upload_auto("说明.txt", "这是一份不含任何个人信息的产品说明。")
        self.assertEqual(clean["quick_scan"]["total"], 0)

    def test_quick_scan_counts_names_only_the_model_finds(self):
        from app.domain.models import EntityItem

        self._register()
        text = "宋晓东律师代理自然人起诉邢丽。"
        self.model_items.stop()
        with patch(
            "app.services.engine._detect_model_items",
            return_value=[
                EntityItem("m1", "宋晓东", "", "PERSON", "raner", 0.99, 0, 3),
                EntityItem("m2", "邢丽", "", "PERSON", "raner", 0.99, 12, 14),
            ],
        ):
            scanned = self._upload_auto("利冲汇总.txt", text)
        self.model_items.start()
        labels = {entry["type"]: entry["count"] for entry in scanned["quick_scan"]["types"]}
        self.assertEqual(labels.get("PERSON"), 2)
        self.assertFalse(scanned["quick_scan"]["truncated"])

    def test_user_can_quote_an_unrecognised_file_as_is(self):
        self._register()
        original = self._upload_auto("说明.txt", "这是一份产品说明。")
        quoted = self.client.post(f"/api/documents/{original['id']}/quote-as-is")
        self.assertEqual(quoted.status_code, 200, quoted.text)
        self.assertEqual(quoted.json()["kind"], "attachment")
        listed = {item["id"]: item for item in self.client.get("/api/documents").json()["items"]}
        self.assertTrue(listed[original["id"]]["chat_safe"])
        calls = []

        def fake_run(messages, document=None, **kwargs):
            calls.append(document)
            return {"reply": "好的。", "model": "test", "web_search": False, "generated": []}

        with patch("app.api.routers.chat.run_chat", side_effect=fake_run):
            response = self.client.post("/api/chat", json={"content": "总结", "document_ids": [original["id"]]})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertIn("这是一份产品说明", str(calls[0]))

    def test_restored_file_cannot_be_quoted_as_is(self):
        self._register()
        restored = self.client.post(
            "/api/documents/upload",
            data={"kind": "restored"},
            files={"file": ("合同_还原.txt", "联系人：李四。".encode("utf-8"), "text/plain")},
        )
        refused = self.client.post(f"/api/documents/{restored.json()['id']}/quote-as-is")
        self.assertEqual(refused.status_code, 400, refused.text)

    def test_another_users_file_cannot_be_quoted_as_is(self):
        self._register("mia")
        original = self._upload_auto("说明.txt", "这是一份产品说明。")
        self.client.post("/api/auth/logout")
        self._register("noah")
        refused = self.client.post(f"/api/documents/{original['id']}/quote-as-is")
        self.assertEqual(refused.status_code, 404, refused.text)

    def test_chat_uploads_are_marked_so_the_workbench_can_leave_them_out(self):
        self._register()
        from_chat = self._upload_auto("参考.txt", "这是一份产品说明。")
        from_workbench = self.client.post(
            "/api/documents/upload",
            files={"file": ("合同.txt", "联系人：李四。".encode("utf-8"), "text/plain")},
        ).json()
        saved = self.client.put(
            f"/api/documents/{from_chat['id']}",
            json={"workspace": {"name": "参考.txt", "sourceText": "这是一份产品说明。"}},
        )
        self.assertEqual(saved.status_code, 200, saved.text)
        workspaces = {item["id"]: item for item in self.client.get("/api/documents/workspaces").json()["items"]}
        self.assertEqual(workspaces[from_chat["id"]].get("origin"), "chat")
        self.assertNotIn("origin", workspaces[from_workbench["id"]])

    def test_auto_upload_without_placeholders_stays_an_original(self):
        self._register()
        original = self._upload_auto("原稿.txt", "李四的电话是13800138000。【附件1】见后。")
        self.assertEqual(original["kind"], "source")
        blocked = self.client.post("/api/chat", json={"content": "摘要一下", "document_ids": [original["id"]]})
        self.assertEqual(blocked.status_code, 400, blocked.text)

    def test_restored_file_is_never_sent_to_the_model(self):
        self._register()
        restored = self.client.post(
            "/api/documents/upload",
            data={"kind": "restored"},
            files={"file": ("合同_还原.txt", "联系人：李四。".encode("utf-8"), "text/plain")},
        )
        self.assertEqual(restored.status_code, 200, restored.text)
        restored_id = restored.json()["id"]
        saved = self.client.put(
            f"/api/documents/{restored_id}",
            json={"workspace": {"name": "合同_还原.txt", "kind": "restored", "redactedText": "联系人：李四。"}},
        )
        self.assertEqual(saved.status_code, 200, saved.text)
        listed = {item["id"]: item for item in self.client.get("/api/documents").json()["items"]}
        self.assertFalse(listed[restored_id]["chat_safe"])
        blocked = self.client.post("/api/chat", json={"content": "摘要一下", "document_ids": [restored_id]})
        self.assertEqual(blocked.status_code, 400, blocked.text)

        seen = {}

        def fake_run(messages, document=None, extra_briefs=None, **kwargs):
            seen["listed"] = kwargs["list_files"]()
            seen["read"] = kwargs["read_file"](restored_id)
            return {"reply": "好的", "model": "test", "web_search": False, "generated": []}

        with patch("app.api.routers.chat.run_chat", side_effect=fake_run):
            response = self.client.post("/api/chat", json={"content": "我有哪些文件"})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertNotIn(restored_id, seen["listed"])
        self.assertNotIn("李四", seen["read"])

    def test_values_missed_elsewhere_are_masked_before_the_model(self):
        self._register()
        text = "联系人：李四，王五。李四负责验收，王五旁听。"
        uploaded = self.client.post(
            "/api/documents/upload",
            files={"file": ("纪要.txt", text.encode("utf-8"), "text/plain")},
        )
        self.assertEqual(uploaded.status_code, 200, uploaded.text)
        doc_id = uploaded.json()["id"]

        def person(value, token, start):
            return {
                "id": f"p-{start}",
                "entity_type": "PERSON",
                "original_text": value,
                "redacted_text": token,
                "source": "manual",
                "confidence": 1,
                "start": start,
                "end": start + len(value),
                "confirmed": True,
            }

        saved = self.client.put(
            f"/api/documents/{doc_id}",
            json={
                "workspace": {
                    "name": "纪要.txt",
                    "kind": "redacted",
                    "redactedText": "联系人：【人名1】，【人名2】。李四负责验收，王五旁听。",
                    "redactionMap": {
                        "items": [person("李四", "【人名1】", 4), person("王五", "【人名2】", 7)],
                        "exclusions": [person("王五", "【人名2】", 17)],
                        "statistics": {"total": 2},
                    },
                }
            },
        )
        self.assertEqual(saved.status_code, 200, saved.text)
        seen = {}

        def fake_run(messages, document=None, extra_briefs=None, **kwargs):
            seen["document"] = document
            return {"reply": "好的", "model": "test", "web_search": False, "generated": []}

        with patch("app.api.routers.chat.run_chat", side_effect=fake_run):
            response = self.client.post("/api/chat", json={"content": "摘要", "document_ids": [doc_id]})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(
            seen["document"]["redacted_text"],
            "联系人：【人名1】，【人名2】。【人名1】负责验收，王五旁听。",
        )

    def test_follow_up_reuses_thread_attachments(self):
        self._register()
        doc_id = self._make_redacted()
        calls = []

        def fake_run(messages, document=None, extra_briefs=None, **kwargs):
            calls.append({"document": document, "messages": messages, "extra": extra_briefs})
            return {"reply": f"回复{len(calls)}", "model": "test", "web_search": False, "generated": []}

        with patch("app.api.routers.chat.run_chat", side_effect=fake_run):
            first = self.client.post("/api/chat", json={"content": "先做摘要", "document_ids": [doc_id]})
            self.assertEqual(first.status_code, 200, first.text)
            thread_id = first.json()["thread"]["id"]
            second = self.client.post(
                "/api/chat",
                json={"content": "再短一点", "thread_id": thread_id, "document_ids": []},
            )
            self.assertEqual(second.status_code, 200, second.text)

        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0]["document"]["name"], "合同.txt")
        self.assertIn("【人名1】", calls[0]["document"]["redacted_text"])
        self.assertEqual(calls[1]["document"]["name"], "合同.txt")
        self.assertIn("【人名1】", calls[1]["document"]["redacted_text"])
        self.assertNotIn("李四", str(calls[1]["document"]))
        self.assertEqual(second.json()["thread"]["document_ids"], [doc_id])

    def test_matching_reply_has_local_restoration_but_model_history_stays_redacted(self):
        self._register()
        doc_id = self._make_redacted()
        calls = []

        def fake_run(messages, document=None, **kwargs):
            calls.append(messages)
            reply = "负责人是【人名1】。" if len(calls) == 1 else "普通回答，不含占位符。"
            return {"reply": reply, "model": "test", "web_search": False, "generated": []}

        with patch("app.api.routers.chat.run_chat", side_effect=fake_run):
            first = self.client.post("/api/chat", json={"content": "负责人是谁", "document_ids": [doc_id]})
            self.assertEqual(first.status_code, 200, first.text)
            first_data = first.json()
            first_answer = first_data["messages"][-1]
            self.assertEqual(first_answer["content"], "负责人是【人名1】。")
            self.assertEqual(first_answer["restoration"]["content"], "负责人是李四。")
            self.assertEqual(first_answer["restoration"]["applied_count"], 1)
            self.assertEqual(first_answer["restoration"]["document_names"], ["合同.txt"])
            self.assertTrue(first_answer["restoration"]["local_only"])

            thread_id = first_data["thread"]["id"]
            second = self.client.post(
                "/api/chat",
                json={"content": "继续", "thread_id": thread_id, "document_ids": []},
            )
            self.assertEqual(second.status_code, 200, second.text)

        self.assertIn("【人名1】", str(calls[1]))
        self.assertNotIn("李四", str(calls[1]))
        self.assertNotIn("restoration", second.json()["messages"][-1])

        history = self.client.get(f"/api/chat/threads/{thread_id}").json()
        self.assertEqual(history["messages"][1]["restoration"]["content"], "负责人是李四。")

    def test_historical_single_document_alias_collision_is_fully_restored(self):
        self._register()
        doc_id = self._make_redacted(token="{{人名_0001}}")
        self._force_historical_workspace(
            doc_id,
            {
                "name": "合同.txt",
                "kind": "redacted",
                "redactedText": "{{人名_0001}}提到{{机构_0001}}。",
                "redactionMap": {
                    "items": [
                            {
                                "id": "person-1",
                                "entity_type": "PERSON",
                                "original_text": "李四",
                                "redacted_text": "{{人名_0001}}",
                                "source": "manual",
                                "confidence": 1,
                                "start": 0,
                                "end": 2,
                                "confirmed": True,
                            },
                            {
                                "id": "org-full",
                                "entity_type": "ORGANIZATION",
                                "original_text": "中信信托有限责任公司",
                                "redacted_text": "{{机构_0001}}",
                                "source": "legacy",
                                "confidence": 1,
                                "start": 3,
                                "end": 13,
                                "confirmed": True,
                            },
                            {
                                "id": "org-alias",
                                "entity_type": "ORGANIZATION_ABBR",
                                "original_text": "中信信托",
                                "redacted_text": "{{机构_0001}}",
                                "source": "legacy",
                                "confidence": 1,
                                "start": 14,
                                "end": 18,
                                "confirmed": True,
                            },
                    ],
                    "statistics": {"total": 3},
                },
            },
        )

        def fake_run(*args, **kwargs):
            return {
                "reply": "{{人名_0001}}提到{{机构_0001}}。",
                "model": "test",
                "web_search": False,
                "generated": [],
            }

        with patch("app.api.routers.chat.run_chat", side_effect=fake_run):
            response = self.client.post(
                "/api/chat",
                json={"content": "概括合同", "document_ids": [doc_id]},
            )
        self.assertEqual(response.status_code, 200, response.text)
        restoration = response.json()["messages"][-1]["restoration"]
        self.assertEqual(restoration["content"], "李四提到中信信托。")
        self.assertEqual(restoration["applied_count"], 2)
        self.assertEqual(restoration["unmatched_count"], 0)

    def test_chat_restores_brace_alias_for_legacy_document_map(self):
        self._register()
        doc_id = self._make_redacted(token="【人名1】")

        def fake_run(*args, **kwargs):
            return {
                "reply": "负责人是{{人名_0001}}。",
                "model": "test",
                "web_search": False,
                "generated": [],
            }

        with patch("app.api.routers.chat.run_chat", side_effect=fake_run):
            response = self.client.post(
                "/api/chat",
                json={"content": "负责人是谁", "document_ids": [doc_id]},
            )
        self.assertEqual(response.status_code, 200, response.text)
        restoration = response.json()["messages"][-1]["restoration"]
        self.assertEqual(restoration["content"], "负责人是李四。")
        self.assertEqual(restoration["unmatched_count"], 0)

    def test_conflicting_document_tokens_are_not_auto_restored(self):
        self._register()
        first_id = self._make_redacted("甲.txt", original="李四", token="【人名1】")
        second_id = self._make_historical_redacted(
            "乙.txt",
            original="张三",
            token="【人名1】",
        )

        def fake_run(*args, **kwargs):
            return {
                "reply": "负责人是【人名1】。",
                "model": "test",
                "web_search": False,
                "generated": [],
            }

        with patch("app.api.routers.chat.run_chat", side_effect=fake_run):
            response = self.client.post(
                "/api/chat",
                json={"content": "负责人是谁", "document_ids": [first_id, second_id]},
            )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertNotIn("restoration", response.json()["messages"][-1])

    def test_unknown_placeholder_is_not_guessed(self):
        self._register()
        doc_id = self._make_redacted()

        def fake_run(*args, **kwargs):
            return {
                "reply": "负责人是【人名99】。",
                "model": "test",
                "web_search": False,
                "generated": [],
            }

        with patch("app.api.routers.chat.run_chat", side_effect=fake_run):
            response = self.client.post(
                "/api/chat",
                json={"content": "负责人是谁", "document_ids": [doc_id]},
            )
        self.assertEqual(response.status_code, 200, response.text)
        answer = response.json()["messages"][-1]
        self.assertEqual(answer["content"], "负责人是【人名99】。")
        self.assertNotIn("restoration", answer)

    def test_partially_matching_reply_is_not_exposed_as_restored(self):
        self._register()
        doc_id = self._make_redacted(token="{{人名_0001}}")

        def fake_run(*args, **kwargs):
            return {
                "reply": "{{人名_0001}}与{{机构_0099}}签约。",
                "model": "test",
                "web_search": False,
                "generated": [],
            }

        with patch("app.api.routers.chat.run_chat", side_effect=fake_run):
            response = self.client.post(
                "/api/chat",
                json={"content": "谁签约", "document_ids": [doc_id]},
            )
        self.assertEqual(response.status_code, 200, response.text)
        answer = response.json()["messages"][-1]
        self.assertEqual(answer["content"], "{{人名_0001}}与{{机构_0099}}签约。")
        self.assertNotIn("restoration", answer)

    def test_identical_mapping_across_documents_can_be_restored(self):
        self._register()
        first_id = self._make_redacted("甲.txt", original="李四", token="【人名1】")
        second_id = self._make_redacted("乙.txt", original="李四", token="【人名1】")

        def fake_run(*args, **kwargs):
            return {
                "reply": "负责人是【人名1】。",
                "model": "test",
                "web_search": False,
                "generated": [],
            }

        with patch("app.api.routers.chat.run_chat", side_effect=fake_run):
            response = self.client.post(
                "/api/chat",
                json={"content": "负责人是谁", "document_ids": [first_id, second_id]},
            )
        self.assertEqual(response.status_code, 200, response.text)
        restoration = response.json()["messages"][-1]["restoration"]
        self.assertEqual(restoration["content"], "负责人是李四。")
        self.assertEqual(restoration["document_names"], ["甲.txt", "乙.txt"])

    def test_complex_multi_document_answer_restores_exactly_with_account_unique_tokens(self):
        self._register()
        entity_types = [
            "PERSON",
            "ORGANIZATION",
            "ORGANIZATION_ABBR",
            "ID_CARD",
            "PHONE",
            "EMAIL",
            "BANK_ACCOUNT",
            "SOCIAL_CREDIT_CODE",
            "IP",
            "CASE_NUMBER",
            "LAWYER_LICENSE_NUMBER",
        ]
        first_text = (
            "甲方：北京星河科技有限公司（以下简称“星河科技”）。\n"
            "法定代表人：张三，身份证号：110101199001011234，"
            "联系电话：13800138000，电子邮箱：zhangsan@example.com。\n"
            "银行账号：6222026006705354217，"
            "统一社会信用代码：91110108772551611J，服务器IP：192.168.1.100。\n"
            "案号：（2024）京0101民初123号，律师执业证号：11101202410001238。"
        )
        second_text = (
            "乙方：上海云帆数据有限公司（以下简称“云帆数据”）。\n"
            "项目负责人：李四，联系电话：13900139000，电子邮箱：lisi@example.cn。\n"
            "银行账号：6222026006705354999，"
            "统一社会信用代码：91500103MA7Q1R3S5T，服务器IP：10.0.0.8。\n"
            "共同联系人：张三，联系电话：13800138000。"
        )
        first_id, first = self._redact_document("甲方合同.txt", first_text, entity_types)
        second_id, second = self._redact_document("乙方补充协议.txt", second_text, entity_types)
        first_items = first["redaction_map"]["items"]
        second_items = second["redaction_map"]["items"]
        self.assertTrue(
            set(entity_types)
            <= {item["entity_type"] for item in first_items},
            first_items,
        )
        self.assertTrue(
            {
                "PERSON",
                "ORGANIZATION",
                "ORGANIZATION_ABBR",
                "PHONE",
                "EMAIL",
                "BANK_ACCOUNT",
                "SOCIAL_CREDIT_CODE",
                "IP",
            }
            <= {item["entity_type"] for item in second_items},
            second_items,
        )

        originals_by_token: dict[str, set[str]] = {}
        tokens_by_original: dict[str, set[str]] = {}
        for item in [*first_items, *second_items]:
            originals_by_token.setdefault(item["redacted_text"], set()).add(item["original_text"])
            tokens_by_original.setdefault(item["original_text"], set()).add(item["redacted_text"])
        self.assertTrue(all(len(values) == 1 for values in originals_by_token.values()))
        self.assertTrue(all(len(values) == 1 for values in tokens_by_original.values()))
        self.assertGreaterEqual(len(tokens_by_original), 18)
        self.assertEqual(len(tokens_by_original["张三"]), 1)
        self.assertEqual(len(tokens_by_original["13800138000"]), 1)

        first_restored = self.client.post(
            "/api/restore-text",
            json={"document_id": first_id, "redacted_text": first["redacted_text"]},
        )
        second_restored = self.client.post(
            "/api/restore-text",
            json={"document_id": second_id, "redacted_text": second["redacted_text"]},
        )
        self.assertEqual(first_restored.status_code, 200, first_restored.text)
        self.assertEqual(second_restored.status_code, 200, second_restored.text)
        self.assertEqual(first_restored.json()["restored_text"], first_text)
        self.assertEqual(second_restored.json()["restored_text"], second_text)
        self.assertTrue(first_restored.json()["complete"])
        self.assertTrue(second_restored.json()["complete"])
        self.assertEqual(first_restored.json()["unmatched_count"], 0)
        self.assertEqual(second_restored.json()["unmatched_count"], 0)

        token_by_original = {
            item["original_text"]: item["redacted_text"]
            for item in [*first_items, *second_items]
        }
        ai_reply = (
            f"{token_by_original['李四']}代表{token_by_original['上海云帆数据有限公司']}，"
            f"电话为{token_by_original['13900139000']}；"
            f"{token_by_original['张三']}代表{token_by_original['北京星河科技有限公司']}，"
            f"电话为{token_by_original['13800138000']}。"
            f"复核联系人仍为{token_by_original['张三']}，"
            f"甲方信用代码为{token_by_original['91110108772551611J']}，"
            f"收款账号为{token_by_original['6222026006705354217']}，"
            f"服务器为{token_by_original['192.168.1.100']}。"
        )
        expected = (
            "李四代表上海云帆数据有限公司，电话为13900139000；"
            "张三代表北京星河科技有限公司，电话为13800138000。"
            "复核联系人仍为张三，甲方信用代码为91110108772551611J，"
            "收款账号为6222026006705354217，服务器为192.168.1.100。"
        )

        def fake_run(*args, **kwargs):
            return {
                "reply": ai_reply,
                "model": "test",
                "web_search": False,
                "generated": [],
            }

        with patch("app.api.routers.chat.run_chat", side_effect=fake_run):
            response = self.client.post(
                "/api/chat",
                json={
                    "content": "综合两份文件核对主体、联系方式和账户",
                    "document_ids": [first_id, second_id],
                },
            )
        self.assertEqual(response.status_code, 200, response.text)
        restoration = response.json()["messages"][-1]["restoration"]
        self.assertEqual(restoration["content"], expected)
        self.assertEqual(restoration["applied_count"], 10)
        self.assertEqual(restoration["unmatched_count"], 0)
        self.assertEqual(restoration["conflict_count"], 0)
        self.assertTrue(restoration["complete"])
        self.assertEqual(
            restoration["document_names"],
            ["甲方合同.txt", "乙方补充协议.txt"],
        )

        def reply_with_second_document_token(*args, **kwargs):
            return {
                "reply": f"主体为{token_by_original['上海云帆数据有限公司']}。",
                "model": "test",
                "web_search": False,
                "generated": [],
            }

        with patch(
            "app.api.routers.chat.run_chat",
            side_effect=reply_with_second_document_token,
        ):
            scoped_response = self.client.post(
                "/api/chat",
                json={"content": "只核对甲方文件", "document_ids": [first_id]},
            )
        self.assertEqual(scoped_response.status_code, 200, scoped_response.text)
        # The account table restores a placeholder from a file not attached to this turn.
        scoped = scoped_response.json()["messages"][-1]["restoration"]
        self.assertEqual(scoped["content"], "主体为上海云帆数据有限公司。")
        self.assertEqual(scoped["document_names"], [])

    def test_another_users_mapping_cannot_restore_an_answer(self):
        self._register("owner")
        other_doc_id = self._make_redacted()
        self.client.post("/api/auth/logout")
        self._register("viewer")

        def fake_run(*args, **kwargs):
            self.assertIsNone(kwargs.get("document"))
            return {
                "reply": "负责人是【人名1】。",
                "model": "test",
                "web_search": False,
                "generated": [],
            }

        with patch("app.api.routers.chat.run_chat", side_effect=fake_run):
            response = self.client.post(
                "/api/chat",
                json={"content": "负责人是谁", "document_ids": [other_doc_id]},
            )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertNotIn("restoration", response.json()["messages"][-1])

    def test_document_read_by_chat_tool_is_available_for_local_restoration(self):
        self._register()
        doc_id = self._make_redacted()

        def fake_run(*args, read_file=None, **kwargs):
            self.assertIn("【人名1】", read_file(doc_id))
            return {
                "reply": "负责人是【人名1】。",
                "model": "test",
                "web_search": False,
                "generated": [],
            }

        with patch("app.api.routers.chat.run_chat", side_effect=fake_run):
            response = self.client.post("/api/chat", json={"content": "读取合同并回答"})
        self.assertEqual(response.status_code, 200, response.text)
        data = response.json()
        self.assertEqual(data["messages"][-1]["restoration"]["content"], "负责人是李四。")
        self.assertEqual(data["thread"]["document_ids"], [doc_id])

    def test_recent_thread_floats_to_top(self):
        self._register()
        doc_id = self._make_redacted()
        older = self.client.post("/api/chat/threads", json={"title": "旧会话"}).json()["id"]

        def fake_run(*args, **kwargs):
            return {"reply": "好", "model": "test", "web_search": False, "generated": []}

        with patch("app.api.routers.chat.run_chat", side_effect=fake_run):
            sent = self.client.post("/api/chat", json={"content": "新问题", "document_ids": [doc_id]})
        self.assertEqual(sent.status_code, 200, sent.text)
        items = self.client.get("/api/chat/threads").json()["items"]
        self.assertEqual(items[0]["id"], sent.json()["thread"]["id"])
        self.assertEqual(items[1]["id"], older)

    def _read_sse(self, response):
        return b"".join(response.iter_bytes()).decode("utf-8", errors="replace")

    def test_stream_persists_only_after_done(self):
        self._register()
        doc_id = self._make_redacted()

        async def fake_stream(*args, **kwargs):
            yield {"type": "delta", "text": "你好"}
            yield {"type": "done", "reply": "你好", "model": "test", "web_search": False, "generated": []}

        with patch("app.api.routers.chat.stream_chat", fake_stream):
            with self.client.stream("POST", "/api/chat/stream", json={"content": "流式摘要", "document_ids": [doc_id]}) as resp:
                body = self._read_sse(resp)
                self.assertEqual(resp.status_code, 200, body)
        self.assertIn("event: meta", body)
        self.assertIn("event: delta", body)
        self.assertIn("event: done", body)
        items = self.client.get("/api/chat/threads").json()["items"]
        self.assertEqual(len(items), 1)
        detail = self.client.get(f"/api/chat/threads/{items[0]['id']}").json()
        self.assertEqual(len(detail["messages"]), 2)
        self.assertEqual(detail["messages"][1]["content"], "你好")

    def test_stream_done_includes_local_restoration(self):
        self._register()
        doc_id = self._make_redacted()

        async def fake_stream(*args, **kwargs):
            yield {"type": "delta", "text": "负责人是【人名1】。"}
            yield {
                "type": "done",
                "reply": "负责人是【人名1】。",
                "model": "test",
                "web_search": False,
                "generated": [],
            }

        with patch("app.api.routers.chat.stream_chat", fake_stream):
            with self.client.stream(
                "POST",
                "/api/chat/stream",
                json={"content": "负责人是谁", "document_ids": [doc_id]},
            ) as resp:
                body = self._read_sse(resp)
        self.assertIn("event: done", body)
        self.assertIn('"restoration"', body)
        self.assertIn("负责人是李四。", body)

    def test_stream_cancel_does_not_persist(self):
        self._register()

        async def fake_stream(*args, **kwargs):
            yield {"type": "delta", "text": "半句"}
            yield {"type": "cancelled"}

        with patch("app.api.routers.chat.stream_chat", fake_stream):
            with self.client.stream("POST", "/api/chat/stream", json={"content": "会被取消"}) as resp:
                body = self._read_sse(resp)
                self.assertEqual(resp.status_code, 200, body)
        self.assertNotIn("event: done", body)
        items = self.client.get("/api/chat/threads").json()["items"]
        self.assertEqual(items, [])

    def test_stream_forwards_status_event(self):
        self._register()

        async def fake_stream(*args, **kwargs):
            yield {"type": "status", "text": "正在检索公开资料…"}
            yield {"type": "delta", "text": "好"}
            yield {"type": "done", "reply": "好", "model": "test", "web_search": False, "generated": []}

        with patch("app.api.routers.chat.stream_chat", fake_stream):
            with self.client.stream("POST", "/api/chat/stream", json={"content": "查一下"}) as resp:
                body = self._read_sse(resp)
        self.assertIn("event: status", body)
        self.assertIn("正在检索公开资料", body)

    def test_rename_thread(self):
        self._register()
        created = self.client.post("/api/chat/threads", json={"title": "旧标题"})
        thread_id = created.json()["id"]
        empty = self.client.patch(f"/api/chat/threads/{thread_id}", json={"title": "   "})
        self.assertEqual(empty.status_code, 400)
        renamed = self.client.patch(f"/api/chat/threads/{thread_id}", json={"title": "合同摘要"})
        self.assertEqual(renamed.status_code, 200, renamed.text)
        self.assertEqual(renamed.json()["title"], "合同摘要")
        listed = self.client.get("/api/chat/threads").json()["items"]
        self.assertEqual(listed[0]["title"], "合同摘要")
        self.client.post("/api/auth/logout")
        self._register("ned")
        hidden = self.client.patch(f"/api/chat/threads/{thread_id}", json={"title": "别人的"})
        self.assertEqual(hidden.status_code, 404)
