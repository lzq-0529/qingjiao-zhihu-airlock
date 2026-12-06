import os
import unittest
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from fastapi.testclient import TestClient

TEXT = "联系人：李四，电话13800138000。".encode("utf-8")


class GuestTrialTest(unittest.TestCase):
    ENV = ("SZZZ_DATA_DIR", "SZZZ_ADMIN_USERNAME", "SZZZ_ADMIN_PASSWORD", "SZZZ_LEXICON_ISOLATE",
           "SZZZ_GUEST_MAX_UPLOAD_MB", "SZZZ_GUEST_MAX_DOCUMENTS", "SZZZ_MEMBER_MAX_DOCUMENTS", "SZZZ_GUEST_TTL_HOURS")

    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.previous = {key: os.environ.get(key) for key in self.ENV}
        os.environ["SZZZ_DATA_DIR"] = str(Path(self.tmp.name) / "data")
        os.environ["SZZZ_ADMIN_USERNAME"] = "admin"
        os.environ["SZZZ_ADMIN_PASSWORD"] = "admin12345"
        os.environ["SZZZ_LEXICON_ISOLATE"] = "1"
        for key in ("SZZZ_GUEST_MAX_UPLOAD_MB", "SZZZ_GUEST_MAX_DOCUMENTS", "SZZZ_MEMBER_MAX_DOCUMENTS", "SZZZ_GUEST_TTL_HOURS"):
            os.environ.pop(key, None)
        import app.core.db as db_mod
        import app.core.guest as guest_mod

        db_mod.engine = None
        db_mod.SessionLocal = None
        guest_mod._created_by_host.clear()
        guest_mod._last_purge = 0.0
        from app.api.web import create_app

        self.app = create_app()
        self.client = TestClient(self.app)

    def tearDown(self):
        import app.core.db as db_mod

        self.client.close()
        if db_mod.engine is not None:
            db_mod.engine.dispose()
        for key, value in self.previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self.tmp.cleanup()

    # helpers -------------------------------------------------------------

    def _client(self):
        return TestClient(self.app)

    def _start_guest(self, client=None):
        response = (client or self.client).post("/api/auth/guest")
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def _upload(self, client=None, name="合同.txt", data=TEXT):
        return (client or self.client).post(
            "/api/documents/upload", files={"file": (name, data, "text/plain")}
        )

    def _scratch(self, client=None, *, document_id=None, kind="source", parent_id=None):
        document_id = document_id or str(uuid.uuid4())
        return (client or self.client).put(f"/api/documents/{document_id}", json={"workspace": {
            "name": "editable.txt", "kind": kind, "parent_id": parent_id,
            "sourceText": "Synthetic editable input", "sourceFile": {
                "name": "editable.txt", "type": "restore-preview" if kind == "restored" else "text",
                "scratch": True,
            },
        }})

    def _register(self, client, username, password="secret12"):
        response = client.post(
            "/api/auth/register",
            json={"email": f"{username}@example.com", "username": username, "password": password, "display_name": username},
        )
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def _db(self):
        import app.core.db as db_mod

        return db_mod.SessionLocal()

    def _assert_register_required(self, response):
        self.assertEqual(response.status_code, 403, response.text)
        self.assertEqual(response.headers.get("x-szzz-register-required"), "1")

    def _set_registration(self, open_: bool):
        from app.core.orm import AppSetting

        with self._db() as db:
            row = db.get(AppSetting, "registration_open")
            if row is None:
                db.add(AppSetting(key="registration_open", value="1" if open_ else "0"))
            else:
                row.value = "1" if open_ else "0"
            db.commit()

    # starting a trial ----------------------------------------------------

    def test_visitor_gets_a_guest_session_without_registering(self):
        guest = self._start_guest()
        self.assertEqual(guest["role"], "guest")
        self.assertEqual(self.client.get("/api/auth/me").json()["id"], guest["id"])
        self.assertEqual(self._start_guest()["id"], guest["id"])
        config = self.client.get("/api/auth/config").json()["guest_trial"]
        self.assertTrue(config["enabled"])
        self.assertEqual(config["ttl_hours"], 24)

    def test_crawlers_get_no_guest_and_pages_ask_not_to_be_indexed(self):
        googlebot = "Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko; compatible; Googlebot/2.1; +http://www.google.com/bot.html) Chrome/140.0 Safari/537.36"
        response = self.client.post("/api/auth/guest", headers={"user-agent": googlebot})
        self.assertEqual(response.status_code, 403)
        self.assertEqual(self.client.get("/api/auth/me").status_code, 401)
        self.assertEqual(self.client.get("/api/auth/config").headers["x-robots-tag"], "noindex, nofollow")

    def test_a_signed_in_user_keeps_their_account_when_trial_is_requested(self):
        user = self._register(self.client, "alice")
        self.assertEqual(self._start_guest()["id"], user["id"])

    def test_no_trial_when_self_registration_is_closed(self):
        self._set_registration(False)
        response = self.client.post("/api/auth/guest")
        self.assertEqual(response.status_code, 403)
        self.assertFalse(self.client.get("/api/auth/config").json()["guest_trial"]["enabled"])

    def test_guest_creation_is_rate_limited_per_address(self):
        with patch("app.core.guest._CREATE_MAX_PER_WINDOW", 2):
            self._start_guest(self._client())
            self._start_guest(self._client())
            self.assertEqual(self._client().post("/api/auth/guest").status_code, 429)

    def test_guest_accounts_cannot_be_signed_in_to_or_impersonated(self):
        guest = self._start_guest()
        other = self._client()
        login = other.post("/api/auth/login", json={"username": guest["username"], "password": "anything1"})
        self.assertEqual(login.status_code, 400)
        register = other.post("/api/auth/register", json={"email": "guest-abc@example.com", "username": "guest-abc", "password": "secret12"})
        self.assertEqual(register.status_code, 400)

    # what guests can and cannot do ----------------------------------------

    def test_guest_can_upload_recognise_and_preview(self):
        self._start_guest()
        upload = self._upload()
        self.assertEqual(upload.status_code, 200, upload.text)
        redacted = self.client.post(
            "/api/redact-text",
            json={"text": TEXT.decode(), "enable_raner": False, "entity_types": ["PHONE"]},
        )
        self.assertEqual(redacted.status_code, 200, redacted.text)
        self.assertIn("13800138000", str(redacted.json()["redaction_map"]))
        preview = self.client.post(
            "/api/export-redacted-docx-from-text",
            json={"filename": "合同.txt", "redacted_text": "电话{{电话_0001}}", "preview": True},
        )
        self.assertEqual(preview.status_code, 200, preview.text)
        self.assertEqual(self.client.get("/api/chat/threads").status_code, 200)
        self.assertEqual(self.client.get("/api/chat/status").status_code, 200)

    def test_guest_is_asked_to_register_before_taking_results_away(self):
        self._start_guest()
        doc_id = self._upload().json()["id"]
        self._assert_register_required(
            self.client.post(
                "/api/export-redacted-docx-from-text",
                json={"filename": "合同.txt", "redacted_text": "电话{{电话_0001}}"},
            )
        )
        for path in ("/api/export-redacted-pdf", "/api/export-redacted-docx", "/api/export-redacted-xlsx",
                     "/api/export-redacted-pptx"):
            self._assert_register_required(self.client.post(path, json={"document_id": doc_id}))
        self._assert_register_required(self.client.get(f"/api/documents/archive?ids={doc_id}"))
        self._assert_register_required(self.client.post("/api/chat/threads", json={"title": "试试"}))
        self._assert_register_required(self.client.post("/api/chat", json={"content": "你好"}))
        self._assert_register_required(self.client.post("/api/chat/stream", json={"content": "你好"}))
        self._assert_register_required(self.client.post("/api/batch-start", json={"input_dir": "x"}))
        self._assert_register_required(self.client.post("/api/batch-process", json={"input_dir": "x"}))

    def test_guest_upload_limits(self):
        os.environ["SZZZ_GUEST_MAX_UPLOAD_MB"] = "1"
        os.environ["SZZZ_GUEST_MAX_DOCUMENTS"] = "2"
        self._start_guest()
        too_big = self._upload(name="大.txt", data=b"a" * (1024 * 1024 + 1))
        self.assertEqual(too_big.status_code, 400)
        self.assertIn("1MB", too_big.json()["error"])
        self.assertEqual(self._upload(name="一.txt").status_code, 200)
        self.assertEqual(self._upload(name="二.txt").status_code, 200)
        third = self._upload(name="三.txt")
        self.assertEqual(third.status_code, 403)
        self.assertEqual(third.headers.get("x-szzz-desktop-required"), "1")
        self.assertEqual(third.headers.get("x-szzz-upload-limit"), "2")

    def test_deleting_all_files_does_not_reset_lifetime_usage(self):
        for role in ("guest", "member"):
            client = self._client()
            if role == "guest":
                self._start_guest(client)
            else:
                self._register(client, "quota_delete")
            for index in range(3):
                uploaded = self._upload(client, name=f"file{index}.txt")
                self.assertEqual(uploaded.status_code, 200, uploaded.text)
                self.assertEqual(uploaded.json()["upload_trial"]["used"], index + 1)
                self.assertEqual(
                    uploaded.headers.get("x-szzz-upload-limit-reached"), "1" if index == 2 else None
                )
                self.assertEqual(client.delete(f"/api/documents/{uploaded.json()['id']}").status_code, 200)
            self.assertEqual(client.get("/api/documents").json()["items"], [])
            fourth = self._upload(client)
            self.assertEqual(fourth.status_code, 403, fourth.text)
            self.assertEqual(fourth.headers.get("x-szzz-desktop-required"), "1")
            client.close()

    def test_rejected_and_failed_uploads_do_not_consume_usage(self):
        from unittest.mock import patch
        self._register(self.client, "quota_failure")
        self.assertEqual(self._upload(name="invalid.exe").status_code, 400)
        self.assertEqual(self._upload(name="invalid.pdf").status_code, 400)
        self.assertEqual(self._upload(data=b"").status_code, 400)
        with patch("app.services.document_service.create_from_upload", side_effect=ValueError("parse failed")):
            self.assertEqual(self._upload().status_code, 400)
        for index in range(3):
            response = self._upload()
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.json()["upload_trial"]["used"], index + 1)

    def test_editable_inputs_and_uploads_share_one_lifetime_allowance(self):
        for role in ("guest", "member"):
            with self.subTest(role=role), self._client() as client:
                if role == "guest":
                    self._start_guest(client)
                else:
                    self._register(client, "scratch_mixed")
                first = self._scratch(client)
                self.assertEqual(first.status_code, 200, first.text)
                self.assertEqual(first.json()["upload_trial"]["used"], 1)
                saved = self._scratch(client, document_id=first.json()["id"])
                self.assertEqual(saved.status_code, 200, saved.text)
                self.assertNotIn("upload_trial", saved.json())
                self.assertEqual(self._upload(client).json()["upload_trial"]["used"], 2)
                third = self._scratch(client)
                self.assertEqual(third.status_code, 200, third.text)
                self.assertEqual(third.json()["upload_trial"]["used"], 3)
                self.assertEqual(third.headers.get("x-szzz-upload-limit-reached"), "1")
                self.assertEqual(self._scratch(client).status_code, 403)
                self.assertEqual(self._upload(client).status_code, 403)
                self.assertEqual(client.delete(f"/api/documents/{first.json()['id']}").status_code, 200)
                blocked = self._scratch(client)
                self.assertEqual(blocked.status_code, 403, blocked.text)
                self.assertEqual(blocked.headers.get("x-szzz-desktop-required"), "1")
                self.assertEqual(len(client.get("/api/documents").json()["items"]), 2)
                # Previously created files remain editable at the limit.
                self.assertEqual(self._scratch(client, document_id=third.json()["id"]).status_code, 200)

    def test_editable_restore_only_exempts_an_owned_existing_parent(self):
        other = self._client()
        self._register(other, "scratch_other")
        foreign_id = self._upload(other).json()["id"]
        self._register(self.client, "scratch_restore")
        source_id = self._upload().json()["id"]
        self._scratch()
        self._scratch()
        attached = self._scratch(kind="restored", parent_id=source_id)
        self.assertEqual(attached.status_code, 200, attached.text)
        self.assertNotIn("upload_trial", attached.json())
        for parent_id in (None, "missing-parent", foreign_id):
            self.assertEqual(self._scratch(kind="restored", parent_id=parent_id).status_code, 403)
        self_id = str(uuid.uuid4())
        self.assertEqual(self._scratch(document_id=self_id, kind="restored", parent_id=self_id).status_code, 403)
        self.assertEqual(self._scratch(kind="source", parent_id=source_id).status_code, 403)
        other.close()

    def test_standalone_editable_restore_counts_as_a_new_input(self):
        self._start_guest()
        for index in range(3):
            saved = self._scratch(kind="restored")
            self.assertEqual(saved.status_code, 200, saved.text)
            self.assertEqual(saved.json()["upload_trial"]["used"], index + 1)
        self.assertEqual(self._scratch(kind="restored").status_code, 403)

    def test_failed_editable_creation_rolls_back_usage(self):
        from fastapi import HTTPException

        self._register(self.client, "scratch_failure")
        with patch("app.services.document_service.apply_workspace", side_effect=HTTPException(400, "synthetic failure")):
            self.assertEqual(self._scratch().status_code, 400)
        self.assertEqual(self.client.get("/api/documents").json()["items"], [])
        for index in range(3):
            self.assertEqual(self._scratch().json()["upload_trial"]["used"], index + 1)

    def test_concurrent_editable_creations_cannot_exceed_allowance(self):
        from concurrent.futures import ThreadPoolExecutor

        self._register(self.client, "scratch_parallel")
        cookies = dict(self.client.cookies)

        def create(index):
            with self._client() as client:
                client.cookies.update(cookies)
                return (self._scratch(client) if index % 2 else self._upload(client)).status_code

        with ThreadPoolExecutor(max_workers=5) as pool:
            statuses = list(pool.map(create, range(5)))
        self.assertEqual(sorted(statuses), [200, 200, 200, 403, 403])
        self.assertEqual(len(self.client.get("/api/documents").json()["items"]), 3)

    def test_previously_uncounted_editable_sources_are_reconciled(self):
        from app.core.orm import OnlineUploadUsage
        from app.core.upload_quota import initialize_legacy_usage

        user = self._register(self.client, "scratch_legacy")
        self._upload()
        self._scratch()
        self._scratch()
        with self._db() as db:
            # Simulate the old save route creating editable files without reservations.
            db.get(OnlineUploadUsage, user["id"]).used = 1
            db.commit()
            initialize_legacy_usage(db)
            self.assertEqual(db.get(OnlineUploadUsage, user["id"]).used, 3)
        items = self.client.get("/api/documents").json()["items"]
        self.client.delete(f"/api/documents/{items[0]['id']}")
        self.assertEqual(self._scratch().status_code, 403)
        self.assertEqual(self._upload().status_code, 403)

    def test_legacy_standalone_restores_are_reconciled_for_guests_and_members(self):
        from app.core.orm import OnlineUploadUsage
        from app.core.upload_quota import initialize_legacy_usage

        for role in ("guest", "member"):
            for missing_usage in (False, True):
                with self.subTest(role=role, missing_usage=missing_usage), self._client() as client:
                    user = (self._start_guest(client) if role == "guest" else
                            self._register(client, f"legacy_restore_{missing_usage}"))
                    saved_ids = []
                    for _ in range(3):
                        saved = self._scratch(client, kind="restored")
                        self.assertEqual(saved.status_code, 200, saved.text)
                        saved_ids.append(saved.json()["id"])
                    with self._db() as db:
                        usage = db.get(OnlineUploadUsage, user["id"])
                        if missing_usage:
                            db.delete(usage)
                        else:
                            usage.used = 0
                        db.commit()
                        for _ in range(2):
                            initialize_legacy_usage(db)
                            db.expire_all()
                            self.assertEqual(db.get(OnlineUploadUsage, user["id"]).used, 3)
                    self.assertEqual(self._scratch(client, kind="restored").status_code, 403)
                    self.assertEqual(self._upload(client).status_code, 403)
                    self.assertEqual(self._scratch(client, document_id=saved_ids[0], kind="restored").status_code, 200)

    def test_legacy_restore_reconciliation_excludes_children_and_never_refunds_usage(self):
        from app.core.orm import OnlineUploadUsage
        from app.core.upload_quota import initialize_legacy_usage

        user = self._register(self.client, "legacy_restore_mixed")
        source = self._upload().json()["id"]
        self.assertEqual(self._scratch(kind="restored", parent_id=source).status_code, 200)
        self.assertEqual(self._scratch(kind="restored").status_code, 200)
        for parent_id in (source, None):
            data = {"kind": "restored"}
            if parent_id:
                data["parent_id"] = parent_id
            uploaded = self.client.post("/api/documents/upload", data=data,
                                        files={"file": ("restored.txt", TEXT, "text/plain")})
            self.assertEqual(uploaded.status_code, 200, uploaded.text)
        with self._db() as db:
            db.get(OnlineUploadUsage, user["id"]).used = 0
            db.commit()
            for _ in range(2):
                initialize_legacy_usage(db)
                # Three independent inputs; the upload log and retained file
                # must not count twice, and the two child restores stay free.
                self.assertEqual(db.get(OnlineUploadUsage, user["id"]).used, 3)
            db.get(OnlineUploadUsage, user["id"]).used = 7
            db.commit()
            initialize_legacy_usage(db)
            self.assertEqual(db.get(OnlineUploadUsage, user["id"]).used, 7)
        self.assertEqual(self._scratch().status_code, 403)

    def test_admin_and_desktop_editable_creations_remain_unlimited(self):
        admin = self._client()
        admin.post("/api/auth/login", json={"username": "admin", "password": "admin12345"})
        for _ in range(4):
            response = self._scratch(admin)
            self.assertEqual(response.status_code, 200, response.text)
            self.assertNotIn("upload_trial", response.json())
        admin.close()
        self._register(self.client, "scratch_desktop")
        with patch.dict(os.environ, {"SZZZ_EDITION": "desktop"}):
            for _ in range(4):
                self.assertEqual(self._scratch().status_code, 200)

    def test_registering_does_not_reset_deleted_guest_uploads(self):
        self._start_guest()
        for _ in range(3):
            uploaded = self._upload()
            self.client.delete(f"/api/documents/{uploaded.json()['id']}")
        self._register(self.client, "quota_register")
        self.assertEqual(self._upload().status_code, 403)

    def test_signing_in_merges_lifetime_usage_including_deleted_files(self):
        member = self._client()
        self._register(member, "quota_merge")
        self.assertEqual(self._upload(member).status_code, 200)
        self._start_guest()
        for _ in range(2):
            uploaded = self._upload()
            self.client.delete(f"/api/documents/{uploaded.json()['id']}")
        login = self.client.post("/api/auth/login", json={"username": "quota_merge", "password": "secret12"})
        self.assertEqual(login.status_code, 200, login.text)
        self.assertEqual(self._upload().status_code, 403)
        self.assertEqual(self._upload(member).status_code, 403)
        member.close()

    def test_concurrent_uploads_share_one_atomic_limit(self):
        from concurrent.futures import ThreadPoolExecutor
        self._register(self.client, "quota_parallel")
        cookies = dict(self.client.cookies)

        def upload(index):
            with self._client() as client:
                client.cookies.update(cookies)
                return self._upload(client, name=f"parallel{index}.txt").status_code

        with ThreadPoolExecutor(max_workers=5) as pool:
            statuses = list(pool.map(upload, range(5)))
        self.assertEqual(sorted(statuses), [200, 200, 200, 403, 403])
        self.assertEqual(len(self.client.get("/api/documents").json()["items"]), 3)

    def test_legacy_upload_logs_are_backfilled_once_even_after_deletion(self):
        from app.core.orm import OnlineUploadUsage
        from app.core.upload_quota import initialize_legacy_usage
        user = self._register(self.client, "quota_legacy")
        for _ in range(3):
            uploaded = self._upload()
            self.client.delete(f"/api/documents/{uploaded.json()['id']}")
        with self._db() as db:
            db.delete(db.get(OnlineUploadUsage, user["id"]))
            db.commit()
            initialize_legacy_usage(db)
            self.assertEqual(db.get(OnlineUploadUsage, user["id"]).used, 3)
            initialize_legacy_usage(db)
            self.assertEqual(db.get(OnlineUploadUsage, user["id"]).used, 3)
        self.assertEqual(self._upload().status_code, 403)

    def test_child_source_and_unattached_kinds_do_not_bypass_limit(self):
        self._register(self.client, "quota_kind")
        parent = self._upload().json()["id"]
        self._upload()
        self._upload()
        for extra in ({"kind": "restored"}, {"kind": "attachment"}, {"kind": "generated"},
                      {"kind": "redacted"}, {"parent_id": parent, "kind": "source"}):
            response = self.client.post("/api/documents/upload", data=extra,
                                        files={"file": ("extra.txt", TEXT, "text/plain")})
            self.assertEqual(response.status_code, 403, response.text)

    def test_existing_files_and_attached_restores_remain_available_at_limit(self):
        self._register(self.client, "quota_restore")
        parent = self._upload().json()["id"]
        self._upload()
        self._upload()
        self.assertEqual(self.client.get(f"/api/documents/{parent}/file").content, TEXT)
        restored = self.client.post("/api/documents/upload", data={"parent_id": parent, "kind": "restored"},
                                    files={"file": ("restored.txt", TEXT, "text/plain")})
        self.assertEqual(restored.status_code, 200, restored.text)
        self.assertNotIn("upload_trial", restored.json())
        self.assertEqual(self._upload().status_code, 403)

    def test_admin_and_desktop_uploads_are_not_limited(self):
        admin = self._client()
        admin.post("/api/auth/login", json={"username": "admin", "password": "admin12345"})
        for _ in range(4):
            self.assertEqual(self._upload(admin).status_code, 200)
        self._register(self.client, "quota_desktop")
        with patch.dict(os.environ, {"SZZZ_EDITION": "desktop"}):
            for _ in range(4):
                self.assertEqual(self._upload().status_code, 200)
        admin.close()

    def test_registered_users_are_not_held_to_guest_limits(self):
        os.environ["SZZZ_GUEST_MAX_UPLOAD_MB"] = "1"
        os.environ["SZZZ_GUEST_MAX_DOCUMENTS"] = "1"
        self._register(self.client, "alice")
        self.assertEqual(self._upload(name="一.txt").status_code, 200)
        self.assertEqual(self._upload(name="大.txt", data=b"a" * (1024 * 1024 + 1)).status_code, 200)
        self.assertEqual(self._upload(name="三.txt").status_code, 200)
        # 4th upload for registered online user hits the 3-document online cap and prompts Desktop download
        fourth = self._upload(name="四.txt")
        self.assertEqual(fourth.status_code, 403)
        self.assertEqual(fourth.headers.get("x-szzz-desktop-required"), "1")

    def test_guest_requests_never_reach_paid_cloud_parsers(self):
        from app.ocr import parse_settings
        from app.ocr.parse_settings import ENGINE_MINERU, ParseSettings

        seen = []

        def fake_payload(payload):
            seen.append((parse_settings.uses_mineru(), parse_settings.uses_paddleocr_api()))
            return {"redaction_map": {"items": [], "statistics": {"total": 0}}, "redacted_text": ""}

        with patch("app.ocr.parse_settings.load_settings", return_value=ParseSettings(engine=ENGINE_MINERU, mineru_token="t")), \
                patch("app.api.routers.workbench.engine.redact_text_payload", side_effect=fake_payload):
            guest = self._client()
            self._start_guest(guest)
            guest.post("/api/redact-text", json={"text": "张三"})
            member = self._client()
            self._register(member, "alice")
            member.post("/api/redact-text", json={"text": "张三"})
        self.assertEqual(seen, [(False, False), (True, False)])

    # keeping the work -------------------------------------------------------

    def test_registering_converts_the_guest_and_keeps_every_document(self):
        guest = self._start_guest()
        upload = self._upload()
        doc_id = upload.json()["id"]
        original = self.client.get(f"/api/documents/{doc_id}/file")
        self.assertEqual(original.status_code, 200)

        user = self._register(self.client, "alice")

        self.assertEqual(user["id"], guest["id"])
        self.assertEqual(user["role"], "user")
        self.assertEqual(self.client.get("/api/auth/me").json()["username"], "alice")
        self.assertIn(doc_id, [item["id"] for item in self.client.get("/api/documents").json()["items"]])
        self.assertEqual(self.client.get(f"/api/documents/{doc_id}/file").content, original.content)
        self.assertEqual(self.client.get(f"/api/documents/archive?ids={doc_id}").status_code, 200)
        login = self._client().post("/api/auth/login", json={"username": "alice", "password": "secret12"})
        self.assertEqual(login.status_code, 200)

    def test_signing_in_moves_trial_documents_into_the_existing_account(self):
        from app.core import config
        from app.core.orm import Document, User

        alice = self._client()
        alice_user = self._register(alice, "alice")
        own_id = self._upload(alice, name="旧合同.txt").json()["id"]

        guest = self._start_guest()
        trial_id = self._upload(name="试用合同.txt").json()["id"]
        trial_bytes = self.client.get(f"/api/documents/{trial_id}/file").content

        login = self.client.post("/api/auth/login", json={"username": "alice", "password": "secret12"})
        self.assertEqual(login.status_code, 200, login.text)
        self.assertEqual(login.json()["merged_documents"], 1)

        ids = [item["id"] for item in self.client.get("/api/documents").json()["items"]]
        self.assertIn(own_id, ids)
        self.assertIn(trial_id, ids)
        self.assertEqual(self.client.get(f"/api/documents/{trial_id}/file").content, trial_bytes)
        self.assertFalse((config.files_dir() / guest["id"]).exists())
        with self._db() as db:
            self.assertIsNone(db.get(User, guest["id"]))
            doc = db.get(Document, trial_id)
            self.assertEqual(doc.user_id, alice_user["id"])
            self.assertTrue(doc.storage_path.startswith(f"{alice_user['id']}/"))

    def test_a_member_signing_in_again_moves_nothing(self):
        self._register(self.client, "alice")
        self._upload()
        login = self.client.post("/api/auth/login", json={"username": "alice", "password": "secret12"})
        self.assertEqual(login.json()["merged_documents"], 0)
        self.assertEqual(len(self.client.get("/api/documents").json()["items"]), 1)

    # cleanup -----------------------------------------------------------------

    def test_expired_guests_are_deleted_with_their_files(self):
        from app.core import config
        from app.core.guest import purge_expired_guests
        from app.core.orm import Document, Session as SessionRow, User

        stale = self._start_guest()
        stale_doc = self._upload().json()["id"]
        fresh_client = self._client()
        fresh = self._start_guest(fresh_client)
        self._upload(fresh_client)
        member_client = self._client()
        member = self._register(member_client, "alice")
        with self._db() as db:
            old = datetime.now(timezone.utc) - timedelta(days=30)
            db.get(User, stale["id"]).created_at = old
            db.get(User, member["id"]).created_at = old
            db.commit()
            self.assertEqual(purge_expired_guests(db), 1)
            db.commit()
            self.assertIsNone(db.get(User, stale["id"]))
            self.assertIsNone(db.get(Document, stale_doc))
            self.assertEqual(db.query(SessionRow).filter_by(user_id=stale["id"]).count(), 0)
            self.assertIsNotNone(db.get(User, fresh["id"]))
            self.assertIsNotNone(db.get(User, member["id"]))
        self.assertFalse((config.files_dir() / stale["id"]).exists())
        self.assertEqual(self.client.get("/api/auth/me").status_code, 401)

    def test_admin_user_list_leaves_out_guests(self):
        self._start_guest(self._client())
        admin = self._client()
        admin.post("/api/auth/login", json={"username": "admin", "password": "admin12345"})
        roles = {item["role"] for item in admin.get("/api/admin/users").json()["items"]}
        self.assertNotIn("guest", roles)
        self.assertIn("admin", roles)

    def test_the_desktop_window_signs_in_as_the_local_admin_with_its_key(self):
        with patch.dict(os.environ, {"SZZZ_DESKTOP_KEY": "k" * 40}):
            response = self.client.get("/api/auth/desktop", params={"key": "k" * 40}, follow_redirects=False)
            self.assertEqual(response.status_code, 303)
            self.assertEqual(response.headers["location"], "/redact")
            self.assertEqual(self.client.get("/api/auth/me").json()["role"], "admin")

    def test_the_desktop_app_never_falls_back_to_a_trial_account(self):
        with patch.dict(os.environ, {"SZZZ_DESKTOP_KEY": "k" * 40}):
            self.assertEqual(self._start_guest()["role"], "admin")
            self.client.post("/api/auth/logout")
            self.assertEqual(self._start_guest()["role"], "admin")

    def test_desktop_sign_in_refuses_a_wrong_key_and_is_off_without_one(self):
        with patch.dict(os.environ, {"SZZZ_DESKTOP_KEY": "k" * 40}):
            self.assertEqual(self.client.get("/api/auth/desktop", params={"key": "x" * 40}).status_code, 404)
        os.environ.pop("SZZZ_DESKTOP_KEY", None)
        self.assertEqual(self.client.get("/api/auth/desktop", params={"key": ""}).status_code, 404)
        self.assertEqual(self.client.get("/api/auth/me").status_code, 401)


if __name__ == "__main__":
    unittest.main()
