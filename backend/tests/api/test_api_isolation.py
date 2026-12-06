import os
import io
import unittest
import zipfile
from urllib.parse import quote
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi.testclient import TestClient


class ApiIsolationTest(unittest.TestCase):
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

    def tearDown(self):
        for key, value in self.previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self.tmp.cleanup()

    def _register(self, username: str, password: str = "secret12"):
        response = self.client.post(
            "/api/auth/register",
            json={"email": f"{username}@example.com", "username": username, "password": password, "display_name": username},
        )
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def test_register_login_and_me(self):
        self._register("alice")
        me = self.client.get("/api/auth/me")
        self.assertEqual(me.status_code, 200)
        self.assertEqual(me.json()["username"], "alice")

    def test_users_cannot_see_each_other_documents(self):
        self._register("alice")
        upload = self.client.post(
            "/api/documents/upload",
            files={"file": ("合同.txt", "联系人：李四，电话13800138000。".encode("utf-8"), "text/plain")},
        )
        self.assertEqual(upload.status_code, 200, upload.text)
        doc_id = upload.json()["id"]
        listed = self.client.get("/api/documents")
        self.assertEqual(len(listed.json()["items"]), 1)

        self.client.post("/api/auth/logout")
        self._register("bob")
        listed = self.client.get("/api/documents")
        self.assertEqual(listed.json()["items"], [])
        hidden = self.client.get(f"/api/documents/{doc_id}")
        self.assertEqual(hidden.status_code, 404)

    def test_chat_thread_isolation(self):
        self._register("alice")
        created = self.client.post("/api/chat/threads", json={"title": "Alice会话"})
        self.assertEqual(created.status_code, 200)
        thread_id = created.json()["id"]
        self.client.post("/api/auth/logout")
        self._register("bob")
        hidden = self.client.get(f"/api/chat/threads/{thread_id}")
        self.assertEqual(hidden.status_code, 404)

    def test_redaction_persists_for_owner_only(self):
        self._register("alice")
        upload = self.client.post(
            "/api/documents/upload",
            files={"file": ("合同.txt", "联系人：李四，电话13800138000。".encode("utf-8"), "text/plain")},
        )
        self.assertEqual(upload.status_code, 200, upload.text)
        doc_id = upload.json()["id"]
        redacted = self.client.post(
            "/api/redact-text",
            json={"text": "联系人：李四，电话13800138000。", "source_file": "合同.txt", "document_id": doc_id},
        )
        self.assertEqual(redacted.status_code, 200, redacted.text)
        self.assertTrue(redacted.json().get("redacted_text"))
        saved = self.client.get(f"/api/documents/{doc_id}")
        self.assertTrue(saved.json().get("redactedText") or saved.json().get("redactionMap"))
        self.client.post("/api/auth/logout")
        self._register("bob")
        hidden = self.client.get(f"/api/documents/{doc_id}")
        self.assertEqual(hidden.status_code, 404)

    def test_owner_can_delete_document_completely(self):
        self._register("alice")
        upload = self.client.post(
            "/api/documents/upload",
            files={"file": ("合同.txt", "联系人：李四，电话13800138000。".encode("utf-8"), "text/plain")},
        )
        self.assertEqual(upload.status_code, 200, upload.text)
        doc_id = upload.json()["id"]
        removed = self.client.delete(f"/api/documents/{doc_id}")
        self.assertEqual(removed.status_code, 200, removed.text)
        listed = self.client.get("/api/documents")
        self.assertEqual(listed.json()["items"], [])
        missing = self.client.get(f"/api/documents/{doc_id}")
        self.assertEqual(missing.status_code, 404)

    def test_deleting_parent_also_removes_derived_documents(self):
        self._register("alice")
        parent = self.client.post(
            "/api/documents/upload",
            files={"file": ("原稿.txt", "原稿".encode("utf-8"), "text/plain")},
        )
        self.assertEqual(parent.status_code, 200, parent.text)
        parent_id = parent.json()["id"]
        child = self.client.post(
            "/api/documents/upload",
            data={"parent_id": parent_id, "kind": "restored"},
            files={"file": ("还原稿.txt", "还原稿".encode("utf-8"), "text/plain")},
        )
        self.assertEqual(child.status_code, 200, child.text)
        child_id = child.json()["id"]

        removed = self.client.delete(f"/api/documents/{parent_id}")

        self.assertEqual(removed.status_code, 200, removed.text)
        self.assertEqual(self.client.get(f"/api/documents/{parent_id}").status_code, 404)
        self.assertEqual(self.client.get(f"/api/documents/{child_id}").status_code, 404)

    def test_only_admin_can_manage_accounts(self):
        self._register("alice")
        forbidden = self.client.get("/api/admin/users")
        self.assertEqual(forbidden.status_code, 403)
        self.client.post("/api/auth/logout")
        login = self.client.post("/api/auth/login", json={"username": "admin", "password": "admin12345"})
        self.assertEqual(login.status_code, 200, login.text)
        created = self.client.post(
            "/api/admin/users",
            json={"username": "ops_user", "password": "secret12", "display_name": "运维", "role": "user"},
        )
        self.assertEqual(created.status_code, 200, created.text)
        users = self.client.get("/api/admin/users")
        names = [item["username"] for item in users.json()["items"]]
        self.assertIn("ops_user", names)

    def test_admin_lists_report_times_in_china_time(self):
        from datetime import datetime, timedelta, timezone

        self._register("alice")
        self.client.post("/api/auth/logout")
        before = datetime.now(timezone.utc)
        self.client.post("/api/auth/login", json={"username": "admin", "password": "admin12345"})
        audit = self.client.get("/api/admin/audit").json()["items"]
        users = self.client.get("/api/admin/users").json()["items"]
        for value in [audit[0]["created_at"], users[0]["created_at"]]:
            stamp = datetime.fromisoformat(value)
            self.assertEqual(stamp.utcoffset(), timedelta(hours=8), value)
        latest = datetime.fromisoformat(audit[0]["created_at"])
        self.assertLess(abs((latest - before).total_seconds()), 60)
        self.assertEqual(latest.hour, before.astimezone(timezone(timedelta(hours=8))).hour)

    def test_health_and_auth_config(self):
        health = self.client.get("/api/health")
        self.assertEqual(health.status_code, 200)
        self.assertTrue(health.json()["ok"])
        config = self.client.get("/api/auth/config")
        self.assertTrue(config.json()["registration_open"])

    def test_owner_can_download_source_and_redacted_files_as_zip(self):
        self._register("alice")
        uploaded = self.client.post(
            "/api/documents/upload",
            files={"file": ("合同.txt", "联系人：李四。".encode("utf-8"), "text/plain")},
        )
        doc_id = uploaded.json()["id"]
        redacted = self.client.post(
            "/api/redact-text",
            json={
                "text": "联系人：李四。",
                "source_file": "合同.txt",
                "document_id": doc_id,
                "entity_types": ["PERSON"],
            },
        )
        self.assertEqual(redacted.status_code, 200, redacted.text)

        response = self.client.get(f"/api/documents/archive?include=both&ids={doc_id}")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.headers["content-type"], "application/zip")
        with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
            names = archive.namelist()
            self.assertTrue(any(name.startswith("源文件/") for name in names))
            redacted_name = next(name for name in names if name.startswith("脱敏文件/"))
            self.assertIn("{{人名_0001}}", archive.read(redacted_name).decode("utf-8"))
            self.assertIn("处理清单.json", names)

        self.client.post("/api/auth/logout")
        self._register("bob")
        hidden = self.client.get(f"/api/documents/archive?include=both&ids={doc_id}")
        self.assertEqual(hidden.status_code, 404)


    def _redacted_doc(self, name="合同.txt", text="联系人：李四。"):
        uploaded = self.client.post(
            "/api/documents/upload",
            files={"file": (name, text.encode("utf-8"), "text/plain")},
        )
        doc_id = uploaded.json()["id"]
        redacted = self.client.post(
            "/api/redact-text",
            json={"text": text, "source_file": name, "document_id": doc_id, "entity_types": ["PERSON"]},
        )
        self.assertEqual(redacted.status_code, 200, redacted.text)
        return doc_id

    def test_export_filename_choice_is_exact_and_does_not_change_saved_result(self):
        from urllib.parse import unquote
        self._register("alice")
        doc_id = self._redacted_doc("张三-13800138000.txt")
        before = self.client.get(f"/api/documents/{doc_id}").json()
        bodies = []
        for hidden in ("true", "false", "true"):
            with self.subTest(hidden=hidden):
                query = f"include=redacted&ids={doc_id}&redact_names={hidden}"
                preview = self.client.get("/api/documents/export-names?" + query)
                self.assertEqual(preview.status_code, 200, preview.text)
                self.assertEqual(preview.headers.get("cache-control"), "no-store")
                name = preview.json()["items"][0]["redacted"]
                downloaded = self.client.get("/api/documents/archive?" + query + "&single=true")
                self.assertEqual(downloaded.status_code, 200)
                actual = unquote(downloaded.headers["content-disposition"].split("filename*=UTF-8''")[1])
                self.assertEqual(actual, name)
                self.assertEqual("13800138000" in name, hidden == "false")
                bodies.append(downloaded.content)
        self.assertEqual(bodies[0], bodies[1])
        self.assertEqual(bodies[1], bodies[2])
        after = self.client.get(f"/api/documents/{doc_id}").json()
        self.assertEqual(after.get("redactionMap"), before.get("redactionMap"))
        self.assertEqual(after.get("redactedText"), before.get("redactedText"))

    def test_archive_hides_names_in_manifest_and_preview_matches_collision_resolution(self):
        import json
        self._register("alice")
        first = self._redacted_doc("隐私客户-13800138000.txt")
        second = self._redacted_doc("隐私客户-13800138000.txt")
        for hidden in ("true", "false"):
            with self.subTest(hidden=hidden):
                query = f"include=both&ids={first},{second}&redact_names={hidden}"
                planned = self.client.get("/api/documents/export-names?" + query).json()["items"]
                response = self.client.get("/api/documents/archive?" + query)
                self.assertEqual(response.status_code, 200)
                with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
                    names = archive.namelist()
                    members = [item[key] for item in planned for key in ("source_member", "redacted_member")]
                    self.assertTrue(all(name in names for name in members))
                    self.assertEqual(len(set(members)), 4)
                    manifest_name = next(name for name in names if name.endswith(".json"))
                    metadata = archive.read(manifest_name).decode("utf-8")
                    self.assertEqual("13800138000" in metadata, hidden == "false")
                    json.loads(metadata)
                    self.assertEqual(any("13800138000" in name for name in names), hidden == "false")

    def test_export_name_preview_enforces_owner_and_valid_options(self):
        self._register("alice")
        doc_id = self._redacted_doc()
        invalid = self.client.get(f"/api/documents/export-names?ids={doc_id}&redact_names=perhaps")
        self.assertEqual(invalid.status_code, 422)
        self.client.post("/api/auth/logout")
        self._register("bob")
        hidden = self.client.get(f"/api/documents/export-names?ids={doc_id}&redact_names=true")
        self.assertEqual(hidden.status_code, 404)

    def test_single_redacted_download_returns_the_file_itself(self):
        self._register("alice")
        doc_id = self._redacted_doc()
        response = self.client.get(f"/api/documents/archive?include=redacted&single=true&ids={doc_id}")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertNotEqual(response.headers["content-type"], "application/zip")
        self.assertIn("{{人名_0001}}", response.content.decode("utf-8"))
        self.assertNotIn("李四", response.content.decode("utf-8"))

    def test_several_redacted_documents_are_zipped_even_with_single(self):
        self._register("alice")
        first = self._redacted_doc("甲.txt", "联系人：李四。")
        second = self._redacted_doc("乙.txt", "联系人：王五。")
        response = self.client.get(f"/api/documents/archive?include=redacted&single=true&ids={first},{second}")
        self.assertEqual(response.headers["content-type"], "application/zip")
        with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
            names = archive.namelist()
        self.assertEqual(len([name for name in names if name.startswith("脱敏文件/")]), 2)
        self.assertFalse(any(name.startswith("源文件/") for name in names))

    def test_restored_documents_download_alone_or_zipped(self):
        self._register("alice")
        parent = self._redacted_doc()
        restored_ids = []
        for name, body in [("还原甲.txt", "联系人：李四。"), ("还原乙.txt", "联系人：王五。")]:
            uploaded = self.client.post(
                "/api/documents/upload",
                data={"kind": "restored", "parent_id": parent},
                files={"file": (name, body.encode("utf-8"), "text/plain")},
            )
            self.assertEqual(uploaded.status_code, 200, uploaded.text)
            restored_ids.append(uploaded.json()["id"])

        one = self.client.get(f"/api/documents/archive?include=restored&single=true&ids={restored_ids[0]}")
        self.assertEqual(one.status_code, 200, one.text)
        self.assertEqual(one.content.decode("utf-8"), "联系人：李四。")

        both = self.client.get(f"/api/documents/archive?include=restored&ids={','.join(restored_ids)}")
        self.assertEqual(both.headers["content-type"], "application/zip")
        self.assertIn("filename*=UTF-8''" + quote("还原文件.zip"), both.headers["content-disposition"])
        with zipfile.ZipFile(io.BytesIO(both.content)) as archive:
            restored = sorted(name for name in archive.namelist() if name.startswith("还原文件/"))
        self.assertEqual(len(restored), 2)


if __name__ == "__main__":
    unittest.main()
