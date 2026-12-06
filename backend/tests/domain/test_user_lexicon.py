import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.domain.models import EntityItem
from app.core.orm import LexiconEntry
from app.domain.user_lexicon import UserLexicon


class UserLexiconApiTest(unittest.TestCase):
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

        self.db_mod = db_mod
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

    def _redact(self, text: str, source_file: str = "a.txt"):
        response = self.client.post(
            "/api/redact-text",
            json={"text": text, "source_file": source_file, "enable_raner": False},
        )
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def test_same_user_reuses_tokens_across_files(self):
        self._register("alice")
        first = self._redact("联系人：李四，电话13800138000。", "a.txt")
        second = self._redact("联系人：李四，电话13800138000。", "b.txt")
        first_tokens = {item["original_text"]: item["redacted_text"] for item in first["redaction_map"]["items"]}
        second_tokens = {item["original_text"]: item["redacted_text"] for item in second["redaction_map"]["items"]}
        self.assertEqual(first_tokens["李四"], second_tokens["李四"])
        self.assertEqual(first_tokens["13800138000"], second_tokens["13800138000"])
        status = self.client.get("/api/lexicon")
        self.assertEqual(status.status_code, 200)
        self.assertEqual(status.json()["scope"], "user")
        self.assertTrue(status.json()["append_only"])

    def test_new_file_accumulates_without_rewriting(self):
        self._register("alice")
        first = self._redact("联系人：李四。", "a.txt")
        second = self._redact("联系人：王五。", "b.txt")
        first_li = next(item["redacted_text"] for item in first["redaction_map"]["items"] if item["original_text"] == "李四")
        second_tokens = {item["original_text"]: item["redacted_text"] for item in second["redaction_map"]["items"]}
        self.assertEqual(second_tokens["王五"], "{{人名_0002}}")
        self.assertNotEqual(second_tokens["王五"], first_li)
        later = self._redact("联系人：李四。", "c.txt")
        later_li = next(item["redacted_text"] for item in later["redaction_map"]["items"] if item["original_text"] == "李四")
        self.assertEqual(later_li, first_li)

    def test_restore_without_document_context_uses_the_account_table(self):
        self._register("alice")
        redacted = self._redact("电话13800138000。", "a.txt")
        restored = self.client.post("/api/restore-text", json={"redacted_text": redacted["redacted_text"]})
        self.assertEqual(restored.status_code, 200, restored.text)
        self.assertEqual(restored.json()["restored_text"], "电话13800138000。")

    def test_users_do_not_share_mapping_tables(self):
        self._register("alice")
        alice = self._redact("联系人：李四。", "a.txt")
        alice_token = next(item["redacted_text"] for item in alice["redaction_map"]["items"] if item["original_text"] == "李四")
        self.client.post("/api/auth/logout")
        self._register("bob")
        bob = self._redact("联系人：王五。", "b.txt")
        bob_token = next(item["redacted_text"] for item in bob["redaction_map"]["items"] if item["original_text"] == "王五")
        self.assertEqual(alice_token, "{{人名_0001}}")
        self.assertEqual(bob_token, "{{人名_0001}}")
        restored = self.client.post("/api/restore-text", json={"redacted_text": alice["redacted_text"]})
        self.assertNotIn("李四", restored.text)
        self.client.post("/api/auth/logout")
        self.client.post("/api/auth/login", json={"username": "alice", "password": "secret12"})
        alice_again = self.client.get("/api/lexicon")
        self.assertGreaterEqual(alice_again.json()["count"], 1)

    def test_clear_does_not_delete_persisted_rows(self):
        self._register("alice")
        self._redact("联系人：李四。", "a.txt")
        assert self.db_mod.SessionLocal is not None
        with self.db_mod.SessionLocal() as session:
            rows = list(session.scalars(select(LexiconEntry)))
            self.assertGreaterEqual(len(rows), 1)
            user_id = rows[0].user_id
            lexicon = UserLexicon(session, user_id)
            lexicon.clear()
            leftover = list(session.scalars(select(LexiconEntry).where(LexiconEntry.user_id == user_id)))
            self.assertGreaterEqual(len(leftover), 1)
            self.assertEqual(lexicon.lookup("PERSON", "李四"), leftover[0].redacted_text)
            session.rollback()

    def test_keys_and_values_stay_unique(self):
        self._register("alice")
        self._redact("联系人：李四。", "a.txt")
        assert self.db_mod.SessionLocal is not None
        with self.db_mod.SessionLocal() as session:
            row = session.scalars(select(LexiconEntry)).first()
            self.assertIsNotNone(row)
            lexicon = UserLexicon(session, row.user_id)
            first = lexicon.assign("PERSON", "李四")
            self.assertEqual(first, row.redacted_text)
            lexicon.remember_items(
                [
                    EntityItem(
                        id="1",
                        original_text="王五",
                        redacted_text=first,
                        entity_type="PERSON",
                        source="test",
                        confidence=1.0,
                        start=0,
                        end=2,
                    ),
                    EntityItem(
                        id="2",
                        original_text="李四",
                        redacted_text="【人名9】",
                        entity_type="PERSON",
                        source="test",
                        confidence=1.0,
                        start=0,
                        end=2,
                    ),
                ]
            )
            session.commit()
            self.assertEqual(lexicon.lookup("PERSON", "李四"), first)
            self.assertNotEqual(lexicon.lookup("PERSON", "王五"), first)
            tokens = [item.redacted_text for item in session.scalars(select(LexiconEntry)).all()]
            originals = [item.original_norm for item in session.scalars(select(LexiconEntry)).all()]
            self.assertEqual(len(tokens), len(set(tokens)))
            self.assertEqual(len(originals), len(set(originals)))

    def test_document_save_rejects_account_mapping_collisions(self):
        self._register("alice")
        first = self._redact("联系人：李四。", "a.txt")
        token = next(
            item["redacted_text"]
            for item in first["redaction_map"]["items"]
            if item["original_text"] == "李四"
        )
        uploaded = self.client.post(
            "/api/documents/upload",
            files={"file": ("b.txt", "联系人：王五。".encode("utf-8"), "text/plain")},
        )
        self.assertEqual(uploaded.status_code, 200, uploaded.text)
        saved = self.client.put(
            f"/api/documents/{uploaded.json()['id']}",
            json={
                "workspace": {
                    "name": "b.txt",
                    "kind": "redacted",
                    "sourceText": "联系人：王五。",
                    "redactedText": f"联系人：{token}。",
                    "redactionMap": {
                        "items": [
                            {
                                "id": "PERSON_0001",
                                "entity_type": "PERSON",
                                "original_text": "王五",
                                "redacted_text": token,
                                "source": "manual",
                                "confidence": 1,
                                "start": 4,
                                "end": 6,
                                "confirmed": True,
                            }
                        ]
                    },
                }
            },
        )
        self.assertEqual(saved.status_code, 400, saved.text)
        self.assertIn("已对应其他原文", saved.json().get("detail") or saved.json().get("error", ""))

        duplicate = self.client.post(
            "/api/documents/upload",
            files={"file": ("c.txt", "联系人：李四。".encode("utf-8"), "text/plain")},
        )
        self.assertEqual(duplicate.status_code, 200, duplicate.text)
        duplicate_saved = self.client.put(
            f"/api/documents/{duplicate.json()['id']}",
            json={
                "workspace": {
                    "name": "c.txt",
                    "kind": "redacted",
                    "sourceText": "联系人：李四。",
                    "redactedText": "联系人：{{人名_9999}}。",
                    "redactionMap": {
                        "items": [
                            {
                                "id": "PERSON_9999",
                                "entity_type": "PERSON",
                                "original_text": "李四",
                                "redacted_text": "{{人名_9999}}",
                                "source": "manual",
                                "confidence": 1,
                                "start": 4,
                                "end": 6,
                                "confirmed": True,
                            }
                        ]
                    },
                }
            },
        )
        self.assertEqual(duplicate_saved.status_code, 200, duplicate_saved.text)
        restored_old = self.client.post("/api/restore-text", json={"redacted_text": f"联系人：{token}。"})
        restored_new = self.client.post("/api/restore-text", json={"redacted_text": "联系人：{{人名_9999}}。"})
        self.assertEqual(restored_old.json()["restored_text"], "联系人：李四。")
        self.assertEqual(restored_new.json()["restored_text"], "联系人：李四。")

    def test_changing_an_entity_type_preserves_old_placeholder_and_adds_new(self):
        self._register("alice")
        first = self._redact("联系人：李四。", "a.txt")
        old_token = next(
            item["redacted_text"]
            for item in first["redaction_map"]["items"]
            if item["original_text"] == "李四"
        )
        uploaded = self.client.post(
            "/api/documents/upload",
            files={"file": ("b.txt", "联系人：李四。".encode("utf-8"), "text/plain")},
        )
        self.assertEqual(uploaded.status_code, 200, uploaded.text)
        new_token = "{{机构_0001}}"
        saved = self.client.put(
            f"/api/documents/{uploaded.json()['id']}",
            json={
                "workspace": {
                    "name": "b.txt",
                    "kind": "redacted",
                    "sourceText": "联系人：李四。",
                    "redactedText": f"联系人：{new_token}。",
                    "redactionMap": {
                        "items": [
                            {
                                "id": "ORGANIZATION_0001",
                                "entity_type": "ORGANIZATION",
                                "original_text": "李四",
                                "redacted_text": new_token,
                                "source": "manual",
                                "confidence": 1,
                                "start": 4,
                                "end": 6,
                                "confirmed": True,
                            }
                        ]
                    },
                }
            },
        )
        self.assertEqual(saved.status_code, 200, saved.text)
        assert self.db_mod.SessionLocal is not None
        with self.db_mod.SessionLocal() as session:
            rows = session.scalars(
                select(LexiconEntry).where(LexiconEntry.original_text == "李四")
            ).all()
            tokens = {row.redacted_text for row in rows}
            self.assertIn(old_token, tokens)
            self.assertIn(new_token, tokens)
        self.assertEqual(
            self.client.post("/api/restore-text", json={"redacted_text": f"联系人：{old_token}。"}).json()["restored_text"],
            "联系人：李四。",
        )
        self.assertEqual(
            self.client.post("/api/restore-text", json={"redacted_text": f"联系人：{new_token}。"}).json()["restored_text"],
            "联系人：李四。",
        )
