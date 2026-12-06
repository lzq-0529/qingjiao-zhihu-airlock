import base64
import io
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock
from zipfile import ZIP_DEFLATED, ZipFile

from fastapi.testclient import TestClient


SENSITIVE = (
    "联系人：李四，电话13800138000，邮箱lisi@example.com，"
    "身份证号110101199001011234，案号（2024）京0101民初123号。"
)


def _png_bytes() -> bytes:
    from PIL import Image
    out = io.BytesIO()
    Image.new("RGB", (100, 60), "white").save(out, format="PNG")
    return out.getvalue()



def _minimal_xlsx() -> bytes:
    buf = io.BytesIO()
    with ZipFile(buf, "w", ZIP_DEFLATED) as zf:
        zf.writestr(
            "[Content_Types].xml",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
            '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            '<Override PartName="/xl/sharedStrings.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sharedStrings+xml"/>'
            "</Types>",
        )
        zf.writestr(
            "_rels/.rels",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
            "</Relationships>",
        )
        zf.writestr(
            "xl/_rels/workbook.xml.rels",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
            '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/sharedStrings" Target="sharedStrings.xml"/>'
            "</Relationships>",
        )
        zf.writestr(
            "xl/workbook.xml",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
            "<sheets><sheet name=\"Sheet1\" sheetId=\"1\" r:id=\"rId1\"/></sheets></workbook>",
        )
        zf.writestr(
            "xl/worksheets/sheet1.xml",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            "<sheetData><row r=\"1\"><c r=\"A1\" t=\"s\"><v>0</v></c></row></sheetData></worksheet>",
        )
        zf.writestr(
            "xl/sharedStrings.xml",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" count="1" uniqueCount="1">'
            "<si><t>联系电话13800138000</t></si></sst>",
        )
    return buf.getvalue()


class E2EBoundaryTest(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        root = Path(self.tmp.name)
        self.previous = {
            "SZZZ_DATA_DIR": os.environ.get("SZZZ_DATA_DIR"),
            "SZZZ_BATCH_ROOT": os.environ.get("SZZZ_BATCH_ROOT"),
            "SZZZ_ADMIN_USERNAME": os.environ.get("SZZZ_ADMIN_USERNAME"),
            "SZZZ_ADMIN_PASSWORD": os.environ.get("SZZZ_ADMIN_PASSWORD"),
            "SZZZ_LEXICON_ISOLATE": os.environ.get("SZZZ_LEXICON_ISOLATE"),
            "SZZZ_LLM_CONFIG": os.environ.get("SZZZ_LLM_CONFIG"),
            "SZZZ_PARSE_ENGINE": os.environ.get("SZZZ_PARSE_ENGINE"),
            "MINERU_TOKEN": os.environ.get("MINERU_TOKEN"),
            "PADDLEOCR_ACCESS_TOKEN": os.environ.get("PADDLEOCR_ACCESS_TOKEN"),
        }
        os.environ["SZZZ_DATA_DIR"] = str(root / "data")
        os.environ["SZZZ_BATCH_ROOT"] = str(root / "batch")
        self.batch_root = root / "batch"
        os.environ["SZZZ_ADMIN_USERNAME"] = "admin"
        os.environ["SZZZ_ADMIN_PASSWORD"] = "admin12345"
        os.environ["SZZZ_LEXICON_ISOLATE"] = "1"
        os.environ["SZZZ_LLM_CONFIG"] = str(root / "llm.json")
        os.environ.pop("SZZZ_PARSE_ENGINE", None)
        os.environ.pop("MINERU_TOKEN", None)
        os.environ.pop("PADDLEOCR_ACCESS_TOKEN", None)
        import app.core.db as db_mod

        db_mod.engine = None
        db_mod.SessionLocal = None
        from app.api.web import create_app

        self.client = TestClient(create_app(), raise_server_exceptions=False)

    def tearDown(self):
        for key, value in self.previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self.tmp.cleanup()

    def _register(self, username: str, password: str = "secret12", display_name: str = ""):
        response = self.client.post(
            "/api/auth/register",
            json={"email": f"{username}@example.com", "username": username, "password": password, "display_name": display_name or username},
        )
        return response

    def _login(self, username: str, password: str):
        return self.client.post("/api/auth/login", json={"username": username, "password": password})

    def _admin(self):
        self.client.post("/api/auth/logout")
        return self._login("admin", "admin12345")

    def test_unauthenticated_protected_routes(self):
        protected = [
            ("GET", "/api/auth/me"),
            ("POST", "/api/auth/logout"),
            ("GET", "/api/documents"),
            ("GET", "/api/lexicon"),
            ("POST", "/api/redact-text"),
            ("POST", "/api/restore-text"),
            ("GET", "/api/chat/threads"),
            ("POST", "/api/chat"),
            ("GET", "/api/admin/users"),
            ("GET", "/api/admin/settings"),
            ("GET", "/api/admin/audit"),
            ("POST", "/api/batch-process"),
            ("GET", "/api/handwriting-templates"),
        ]
        for method, path in protected:
            response = self.client.request(method, path, json={} if method == "POST" else None)
            self.assertEqual(response.status_code, 401, f"{method} {path} -> {response.status_code} {response.text}")

    def test_public_health_and_auth_config(self):
        health = self.client.get("/api/health")
        self.assertEqual(health.status_code, 200)
        self.assertTrue(health.json()["ok"])
        config = self.client.get("/api/auth/config")
        self.assertEqual(config.status_code, 200)
        self.assertTrue(config.json()["registration_open"])

    def test_register_validation_boundaries(self):
        short_name = self._register("a", "secret12")
        self.assertEqual(short_name.status_code, 400)
        short_pw = self._register("alice", "12345")
        self.assertEqual(short_pw.status_code, 422)
        ok = self._register("alice", "secret12")
        self.assertEqual(ok.status_code, 200, ok.text)
        dup = self._register("alice", "secret12")
        self.assertEqual(dup.status_code, 400)
        self.assertIn("已经注册", dup.json()["error"])

    def test_login_wrong_password_and_disabled_account(self):
        self._register("bob")
        bad = self._login("bob", "wrongpass")
        self.assertEqual(bad.status_code, 400)
        self.assertIn("邮箱或密码错误", bad.json()["error"])
        users = self._admin().json()
        listed = self.client.get("/api/admin/users").json()["items"]
        uid = next(item["id"] for item in listed if item["username"] == "bob")
        disabled = self.client.post(f"/api/admin/users/{uid}", json={"disabled": True})
        self.assertEqual(disabled.status_code, 200)
        self.client.post("/api/auth/logout")
        blocked = self._login("bob", "secret12")
        self.assertEqual(blocked.status_code, 403)
        self.assertIn("禁用", blocked.json()["error"])

    def test_whitespace_username_is_not_usable(self):
        response = self._register("  ", "secret12")
        self.assertIn(response.status_code, {400, 422})

    def test_logout_clears_session(self):
        self._register("carol")
        self.assertEqual(self.client.get("/api/auth/me").status_code, 200)
        self.assertEqual(self.client.post("/api/auth/logout").status_code, 200)
        self.assertEqual(self.client.get("/api/auth/me").status_code, 401)

    def test_document_empty_unsupported_and_oversize(self):
        self._register("dave")
        empty = self.client.post("/api/documents/upload", files={"file": ("空.txt", b"", "text/plain")})
        self.assertEqual(empty.status_code, 400)
        self.assertIn("空", empty.json()["error"])
        bad_type = self.client.post(
            "/api/documents/upload",
            files={"file": ("secret.exe", b"MZ", "application/octet-stream")},
        )
        self.assertEqual(bad_type.status_code, 400)
        self.assertIn("不支持", bad_type.json()["error"])
        too_big = self.client.post(
            "/api/documents/upload",
            files={"file": ("huge.txt", b"x" * (200 * 1024 * 1024 + 1), "text/plain")},
        )
        self.assertEqual(too_big.status_code, 400)
        self.assertIn("200MB", too_big.json()["error"])

    def test_image_upload_prepares_ocr_pdf_without_running_ocr(self):
        self._register("erin")
        uploaded = self.client.post(
            "/api/documents/upload",
            files={"file": ("stamp.png", _png_bytes(), "image/png")},
        )
        self.assertEqual(uploaded.status_code, 200, uploaded.text)
        body = uploaded.json()
        self.assertTrue(body["sourceFile"]["ocrPdfBase64"])
        self.assertEqual(body["sourceFile"]["type"], "image")
        self.assertFalse(body.get("redactedText"))
        stale = dict(body)
        stale["sourceFile"] = {
            **body["sourceFile"],
            "name": "stamp.pdf",
            "type": "pdf",
        }
        saved = self.client.put(
            f"/api/documents/{body['id']}",
            json={"workspace": stale},
        )
        self.assertEqual(saved.status_code, 200, saved.text)
        reloaded = self.client.get(f"/api/documents/{body['id']}").json()
        self.assertEqual(reloaded["sourceFile"]["type"], "image")
        self.assertEqual(reloaded["sourceFile"]["name"], "stamp.png")

    def test_redact_restore_roundtrip_and_empty_text(self):
        self._register("frank")
        empty = self.client.post("/api/redact-text", json={"text": "", "source_file": "empty.txt", "enable_raner": False})
        self.assertEqual(empty.status_code, 200, empty.text)
        self.assertEqual(empty.json()["redacted_text"], "")
        redacted = self.client.post(
            "/api/redact-text",
            json={"text": SENSITIVE, "source_file": "合同.txt", "enable_raner": False},
        )
        self.assertEqual(redacted.status_code, 200, redacted.text)
        payload = redacted.json()
        self.assertNotIn("13800138000", payload["redacted_text"])
        self.assertNotIn("lisi@example.com", payload["redacted_text"])
        types = {item["entity_type"] for item in payload["redaction_map"]["items"]}
        self.assertTrue({"PHONE", "EMAIL", "ID_CARD"} <= types)
        restored = self.client.post(
            "/api/restore-text",
            json={"redacted_text": payload["redacted_text"], "redaction_map": payload["redaction_map"]},
        )
        self.assertEqual(restored.status_code, 200, restored.text)
        self.assertIn("13800138000", restored.json()["restored_text"])
        no_map = self.client.post("/api/restore-text", json={"redacted_text": payload["redacted_text"]})
        self.assertEqual(no_map.status_code, 200, no_map.text)
        self.assertEqual(no_map.json()["restored_text"], restored.json()["restored_text"])

    def test_redact_persists_only_for_owner_document(self):
        self._register("gina")
        upload = self.client.post(
            "/api/documents/upload",
            files={"file": ("合同.txt", SENSITIVE.encode("utf-8"), "text/plain")},
        )
        doc_id = upload.json()["id"]
        self.client.post(
            "/api/redact-text",
            json={"text": SENSITIVE, "source_file": "合同.txt", "document_id": doc_id, "enable_raner": False},
        )
        saved = self.client.get(f"/api/documents/{doc_id}")
        self.assertTrue(saved.json().get("redactedText"))
        brief = self.client.get(f"/api/documents/{doc_id}/brief")
        self.assertEqual(brief.status_code, 200)
        raw = self.client.get(f"/api/documents/{doc_id}/file")
        self.assertEqual(
            raw.status_code,
            200,
            f"中文文件名下载应返回文件，实际 {raw.status_code} {raw.text[:200]}",
        )
        self.client.post("/api/auth/logout")
        self._register("hank")
        self.assertEqual(self.client.get(f"/api/documents/{doc_id}").status_code, 404)
        self.assertEqual(self.client.get(f"/api/documents/{doc_id}/file").status_code, 404)
        leaked = self.client.post(
            "/api/redact-text",
            json={"text": SENSITIVE, "document_id": doc_id, "enable_raner": False},
        )
        self.assertEqual(leaked.status_code, 404)

    def test_xlsx_redact_endpoint(self):
        self._register("ivy")
        payload = {
            "filename": "phones.xlsx",
            "file_base64": base64.b64encode(_minimal_xlsx()).decode("ascii"),
            "enable_raner": False,
        }
        result = self.client.post("/api/redact-xlsx", json=payload)
        self.assertEqual(result.status_code, 200, result.text)
        self.assertNotIn("13800138000", result.json().get("redacted_text") or "")

    def test_chat_empty_and_thread_isolation(self):
        self._register("judy")
        empty = self.client.post("/api/chat", json={"content": "   ", "document_ids": []})
        self.assertEqual(empty.status_code, 400)
        created = self.client.post("/api/chat/threads", json={"title": "Judy会话"})
        thread_id = created.json()["id"]
        listed = self.client.get("/api/chat/threads")
        self.assertEqual(len(listed.json()["items"]), 1)
        self.client.post("/api/auth/logout")
        self._register("kyle")
        hidden = self.client.get(f"/api/chat/threads/{thread_id}")
        self.assertEqual(hidden.status_code, 404)
        deleted = self.client.delete(f"/api/chat/threads/{thread_id}")
        self.assertEqual(deleted.status_code, 404)

    def test_chat_settings_are_admin_only(self):
        self._register("lisa")
        forbidden = self.client.post("/api/chat/settings", json={"model": "agnes-3.0-flash"})
        self.assertEqual(forbidden.status_code, 403)
        self._admin()
        ok = self.client.post("/api/chat/settings", json={"model": "agnes-3.0-flash"})
        self.assertEqual(ok.status_code, 200, ok.text)
        saved = self.client.post(
            "/api/admin/settings",
            json={
                "agnes_api_key": "wk-agnes-secret-0123456789abcdef",
                "agnes_base_url": "https://api.agnes-ai.cn/v1",
                "dashscope_api_key": "sk-dashscope-secret",
                "model": "deepseek-flash",
            },
        )
        self.assertEqual(saved.status_code, 200, saved.text)
        self.assertTrue(saved.json()["agnes_configured"])
        self.assertNotIn("agnes-secret", saved.text)
        self.assertNotIn("sk-dashscope-secret", saved.text)
        models = {item["id"]: item for item in saved.json()["models"]}
        self.assertEqual(set(models), {"agnes-3.0-flash"})
        self.assertTrue(models["agnes-3.0-flash"]["available"])
        self.assertEqual(saved.json()["model"], "agnes-3.0-flash")
        public = self.client.get("/api/chat/status")
        self.assertNotIn("agnes-secret", public.text)
        self.assertNotIn("upstream", public.text)
        self.assertEqual([item["id"] for item in public.json()["models"]], ["agnes-3.0-flash"])

    def test_email_sign_up_and_sign_in(self):
        missing = self.client.post("/api/auth/register", json={"password": "secret12"})
        self.assertEqual(missing.status_code, 400)
        bad = self.client.post("/api/auth/register", json={"email": "not-an-email", "password": "secret12"})
        self.assertEqual(bad.status_code, 400)
        created = self.client.post(
            "/api/auth/register",
            json={"email": " Lead@Example.COM ", "password": "secret12", "marketing_opt_in": True},
        )
        self.assertEqual(created.status_code, 200, created.text)
        self.assertEqual(created.json()["email"], "lead@example.com")
        self.assertEqual(created.json()["username"], "lead@example.com")
        self.assertEqual(created.json()["display_name"], "lead")
        self.client.post("/api/auth/logout")
        again = self.client.post("/api/auth/register", json={"email": "lead@example.com", "password": "secret12"})
        self.assertEqual(again.status_code, 400)
        self.assertIn("已经注册", again.json()["error"])
        wrong = self.client.post("/api/auth/login", json={"email": "lead@example.com", "password": "wrong-pass"})
        self.assertEqual(wrong.status_code, 400)
        signed_in = self.client.post("/api/auth/login", json={"email": "LEAD@example.com", "password": "secret12"})
        self.assertEqual(signed_in.status_code, 200, signed_in.text)
        self.client.post("/api/auth/logout")
        self._admin()
        listed = {item["email"]: item for item in self.client.get("/api/admin/users").json()["items"] if item["email"]}
        self.assertTrue(listed["lead@example.com"]["marketing_opt_in"])
        exported = self.client.get("/api/admin/users/emails.csv")
        self.assertEqual(exported.status_code, 200)
        self.assertIn("text/csv", exported.headers["content-type"])
        self.assertIn("lead@example.com", exported.text)
        self.assertIn("同意接收产品邮件", exported.text)
        self.client.post("/api/auth/logout")
        self._register("mona")
        self.assertEqual(self.client.get("/api/admin/users/emails.csv").status_code, 403)

    def test_admin_cannot_disable_self_or_drop_last_admin(self):
        self._admin()
        me = self.client.get("/api/auth/me").json()
        disable_self = self.client.post(f"/api/admin/users/{me['id']}", json={"disabled": True})
        self.assertEqual(disable_self.status_code, 400)
        demote = self.client.post(f"/api/admin/users/{me['id']}", json={"role": "user"})
        self.assertEqual(demote.status_code, 400)
        missing = self.client.post("/api/admin/users/no-such-user", json={"disabled": True})
        self.assertEqual(missing.status_code, 404)
        short = self.client.post("/api/admin/users", json={"username": "x", "password": "123", "role": "user"})
        self.assertIn(short.status_code, {400, 422})

    def test_disabling_user_revokes_existing_sessions(self):
        created = self._register("revoked-user")
        user_id = created.json()["id"]
        admin_client = TestClient(self.client.app, raise_server_exceptions=False)
        logged_in = admin_client.post(
            "/api/auth/login",
            json={"username": "admin", "password": "admin12345"},
        )
        self.assertEqual(logged_in.status_code, 200, logged_in.text)
        disabled = admin_client.post(
            f"/api/admin/users/{user_id}",
            json={"disabled": True},
        )
        self.assertEqual(disabled.status_code, 200, disabled.text)
        self.assertEqual(self.client.get("/api/auth/me").status_code, 401)

    def test_registration_can_be_closed(self):
        self._admin()
        saved = self.client.post("/api/admin/settings", json={"registration_open": False})
        self.assertEqual(saved.status_code, 200)
        self.assertFalse(saved.json()["registration_open"])
        public = self.client.get("/api/auth/config")
        self.assertFalse(public.json()["registration_open"])
        self.client.post("/api/auth/logout")
        blocked = self._register("newbie")
        self.assertEqual(blocked.status_code, 403)
        self._admin()
        self.client.post("/api/admin/settings", json={"registration_open": True})

    def test_admin_can_configure_mineru_parse_engine(self):
        with mock.patch.dict(os.environ, {"SZZZ_NER_BACKEND": "", "SZZZ_NER": ""}):
            public = self.client.get("/api/parse/status")
            self.assertEqual(public.status_code, 200)
            self.assertEqual(public.json()["ocr_engine"], "paddleocr")
            self._register("mona")
            forbidden = self.client.post("/api/admin/settings", json={"ocr_engine": "mineru", "mineru_token": "secret-token"})
            self.assertEqual(forbidden.status_code, 403)
            self.client.post("/api/auth/logout")
            self._admin()
            saved = self.client.post(
                "/api/admin/settings",
                json={
                    "ocr_engine": "mineru",
                    "ner_engine": "gliner",
                    "mineru_token": "secret-token",
                    "mineru_model": "vlm",
                },
            )
            self.assertEqual(saved.status_code, 200, saved.text)
            body = saved.json()
            self.assertEqual(body["ocr_engine"], "mineru")
            self.assertEqual(body["ner_engine"], "ernie")
            self.assertTrue(body["mineru_configured"])
            self.assertNotIn("secret-token", str(body))
            status = self.client.get("/api/parse/status")
            self.assertEqual(status.json()["ocr_engine"], "mineru")
            self.assertEqual(status.json()["ner_engine"], "ernie")
            self.assertTrue(status.json()["mineru_configured"])
            self.assertNotIn("secret-token", str(status.json()))

    def test_admin_can_configure_paddleocr_official_api(self):
        self._admin()
        saved = self.client.post(
            "/api/admin/settings",
            json={
                "ocr_engine": "paddleocr_api",
                "paddleocr_token": "pd-secret-token",
                "paddleocr_model": "PaddleOCR-VL-1.6",
            },
        )
        self.assertEqual(saved.status_code, 200, saved.text)
        body = saved.json()
        self.assertEqual(body["ocr_engine"], "paddleocr_api")
        self.assertTrue(body["paddleocr_configured"])
        self.assertEqual(body["paddleocr_model"], "PaddleOCR-VL-1.6")
        self.assertNotIn("pd-secret-token", str(body))
        status = self.client.get("/api/parse/status")
        self.assertEqual(status.json()["ocr_engine"], "paddleocr_api")
        self.assertTrue(status.json()["paddleocr_configured"])

    def test_non_admin_cannot_see_admin_surfaces(self):
        self._register("mona")
        self.assertEqual(self.client.get("/api/admin/users").status_code, 403)
        self.assertEqual(self.client.get("/api/admin/settings").status_code, 403)
        self.assertEqual(self.client.get("/api/admin/audit").status_code, 403)

    def test_batch_missing_dir_and_missing_job(self):
        self._register("nina")
        user_id = self.client.get("/api/auth/me").json()["id"]
        missing = self.client.post(
            "/api/batch-process",
            json={
                "input_dir": str(self.batch_root / user_id / "missing"),
                "output_md": True,
            },
        )
        self.assertEqual(missing.status_code, 400)
        self.assertIn("文件夹", missing.json()["error"])
        escaped = self.client.post(
            "/api/batch-process",
            json={"input_dir": str(Path(self.tmp.name) / "outside"), "output_md": True},
        )
        self.assertEqual(escaped.status_code, 403)
        status = self.client.post("/api/batch-status", json={"job_id": "missing"})
        self.assertEqual(status.status_code, 404)
        cancel = self.client.post("/api/batch-cancel", json={"job_id": "missing"})
        self.assertEqual(cancel.status_code, 404)

    def test_batch_process_text_folder(self):
        self._register("owen")
        user_id = self.client.get("/api/auth/me").json()["id"]
        folder = self.batch_root / user_id / "batch-in"
        folder.mkdir(parents=True)
        (folder / "a.txt").write_text("电话13800138000", encoding="utf-8")
        result = self.client.post(
            "/api/batch-process",
            json={"input_dir": str(folder), "output_md": True, "output_docx": False, "redact": True, "enable_raner": False},
        )
        self.assertEqual(result.status_code, 200, result.text)
        self.assertGreaterEqual(result.json()["success"], 1)

    def test_batch_job_status_is_hidden_from_other_users(self):
        from app.services.batch import BATCH_JOBS, BATCH_JOB_LOCK

        self._register("batch-owner")
        owner_id = self.client.get("/api/auth/me").json()["id"]
        with BATCH_JOB_LOCK:
            BATCH_JOBS["private-job"] = {
                "job_id": "private-job",
                "user_id": owner_id,
                "status": "done",
            }
        try:
            self.client.post("/api/auth/logout")
            self._register("batch-other")
            status = self.client.post(
                "/api/batch-status", json={"job_id": "private-job"}
            )
            cancel = self.client.post(
                "/api/batch-cancel", json={"job_id": "private-job"}
            )
            self.assertEqual(status.status_code, 404)
            self.assertEqual(cancel.status_code, 404)
            self.assertNotIn(owner_id, status.text)
        finally:
            with BATCH_JOB_LOCK:
                BATCH_JOBS.pop("private-job", None)

    def test_handwriting_templates_list(self):
        self._register("paul")
        listed = self.client.get("/api/handwriting-templates")
        self.assertEqual(listed.status_code, 200, listed.text)
        self.assertIn("templates", listed.json())

    def test_export_from_text(self):
        self._register("quinn")
        exported = self.client.post(
            "/api/export-redacted-docx-from-text",
            json={"redacted_text": "联系人【姓名1】，电话【电话1】", "filename": "out.txt"},
        )
        self.assertEqual(exported.status_code, 200, exported.text)
        self.assertTrue(exported.json().get("file_base64"))

    def test_export_redacted_pdf_keeps_pdf(self):
        try:
            import fitz
        except ImportError:
            self.skipTest("Install PDF deps: pip install -r requirements-pdf.txt")
        self._register("rory")
        with TemporaryDirectory() as tmp:
            source = Path(tmp) / "demo.pdf"
            doc = fitz.open()
            try:
                page = doc.new_page()
                page.insert_text((72, 120), "电话13800138000", fontname="china-ss", fontsize=12)
                doc.save(str(source))
            finally:
                doc.close()
            exported = self.client.post(
                "/api/export-redacted-pdf",
                json={
                    "filename": "demo.pdf",
                    "file_base64": base64.b64encode(source.read_bytes()).decode("ascii"),
                    "redaction_map": {
                        "source_file": "demo.pdf",
                        "items": [
                            {
                                "id": "phone-1",
                                "original_text": "13800138000",
                                "redacted_text": "【电话1】",
                                "entity_type": "PHONE",
                                "source": "regex",
                                "confidence": 1,
                                "start": 2,
                                "end": 13,
                            }
                        ],
                    },
                },
            )
        self.assertEqual(exported.status_code, 200, exported.text)
        payload = exported.json()
        self.assertTrue(str(payload.get("filename") or "").endswith(".pdf"))
        raw = base64.b64decode(payload["file_base64"])
        self.assertTrue(raw.startswith(b"%PDF"))
        self.assertIn("【电话1】", payload.get("redacted_text") or "")

    def test_unknown_api_is_not_spa_html(self):
        response = self.client.get("/api/does-not-exist")
        self.assertEqual(response.status_code, 404)


if __name__ == "__main__":
    unittest.main()

class ManualFieldAndAssetBoundaryTest(unittest.TestCase):
    setUp = E2EBoundaryTest.setUp
    tearDown = E2EBoundaryTest.tearDown
    _register = E2EBoundaryTest._register

    def test_manual_fields_are_scoped_and_receive_unique_tokens(self):
        self._register('manualtest')
        def add(text):
            return self.client.post('/api/manual-fields',json={'text':text,'items':[{'id':'manual','original_text':text,'redacted_text':'【人名1】','entity_type':'PERSON','source':'manual','confidence':1,'start':0,'end':len(text),'confirmed':True}]})
        a,b=add('测试甲'),add('测试乙')
        self.assertEqual(a.status_code,200,a.text);self.assertEqual(b.status_code,200,b.text)
        self.assertNotEqual(a.json()['items'][0]['redacted_text'],b.json()['items'][0]['redacted_text'])

    def test_missing_office_script_is_404_instead_of_html(self):
        response=self.client.get('/onlyoffice-preview/not-a-real-file.js')
        self.assertEqual(response.status_code,404)
        self.assertNotIn('<!doctype html',response.text.lower())
