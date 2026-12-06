"""Concurrent account jobs must keep placeholder ownership unambiguous."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier
import unittest
from unittest import mock

from sqlalchemy import select

from app.api.routers import workbench
from app.core import db as database
from app.core.orm import Document, LexiconEntry, User
from app.domain.user_lexicon import UserLexicon
from app.services import document_service, engine


class ParallelUserLexiconTest(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory(prefix="parallel-user-lexicon-")
        self.addCleanup(self.temp.cleanup)
        env = mock.patch.dict(os.environ, {
            "SZZZ_DATA_DIR": str(Path(self.temp.name) / "app"),
            "SZZZ_FILES_DIR": str(Path(self.temp.name) / "app" / "files"),
            "SZZZ_LEXICON_ISOLATE": "1",
        })
        env.start()
        self.addCleanup(env.stop)
        old_engine, old_factory = database.engine, database.SessionLocal
        database.engine = database.SessionLocal = None
        database.init_db()
        self.addCleanup(self._restore_database, old_engine, old_factory)
        with database.SessionLocal() as db:
            owner = User(id="parallel-owner", username="parallel-owner", password_hash="test")
            db.add(owner)
            db.flush()
            self.phones = ("13800138000", "13900139000")
            self.doc_ids = []
            for index, phone in enumerate(self.phones):
                doc = document_service.create_from_upload(
                    db, owner, f"case-{index}.txt", f"电话：{phone}".encode("utf-8")
                )
                self.doc_ids.append(doc.id)
            db.commit()

    @staticmethod
    def _restore_database(old_engine, old_factory):
        database.engine.dispose()
        database.engine, database.SessionLocal = old_engine, old_factory

    def test_concurrent_jobs_keep_unique_tokens_and_restore_each_document(self):
        gate = Barrier(2, timeout=15)
        real_compute = engine.redact_text_payload

        def parallel_compute(payload):
            result = real_compute(payload)
            gate.wait()
            return result

        def run(index):
            return workbench.execute_background_job("parallel-owner", "redact-text", {
                "document_id": self.doc_ids[index],
                "text": f"电话：{self.phones[index]}",
                "source_file": f"case-{index}.txt",
                "enable_raner": False,
                "enable_ocr": False,
                "entity_types": ["PHONE"],
                "extra_rule_ids": [],
                "redaction_mode": "placeholder",
            })

        with mock.patch.object(engine, "redact_text_payload", side_effect=parallel_compute):
            with ThreadPoolExecutor(max_workers=2) as executor:
                futures = [executor.submit(run, i) for i in range(2)]
                results = [future.result(timeout=30) for future in futures]

        tokens = []
        with database.SessionLocal() as db:
            lexicon = UserLexicon(db, "parallel-owner")
            rows = db.scalars(select(LexiconEntry).where(LexiconEntry.user_id == "parallel-owner")).all()
            for index, result in enumerate(results):
                matching = [item for item in result["redaction_map"]["items"]
                            if item["original_text"] == self.phones[index]]
                self.assertEqual(len(matching), 1)
                token = matching[0]["redacted_text"]
                tokens.append(token)
                self.assertIn(token, result["redacted_text"])
                self.assertIn(token, db.get(Document, self.doc_ids[index]).redacted_text)
                self.assertEqual(lexicon.token_to_original().get(token), self.phones[index])
                self.assertEqual(engine.restore_text_payload({
                    "redacted_text": result["redacted_text"],
                    "redaction_map": result["redaction_map"],
                })["restored_text"], f"电话：{self.phones[index]}")
            self.assertEqual(len(set(tokens)), 2)
            self.assertEqual(len(rows), 2)

    def test_same_original_reuses_number_other_account_isolated_and_cancel_does_not_persist(self):
        with database.SessionLocal() as db:
            first = UserLexicon(db, "parallel-owner", write_through=False)
            second = UserLexicon(db, "parallel-owner", write_through=False)
            token = first.assign("PHONE", self.phones[0])
            self.assertEqual(second.assign("PHONE", self.phones[0]), token)
            db.rollback()
        with database.SessionLocal() as db:
            db.add(User(id="other-owner", username="other-owner", password_hash="test"))
            db.commit()
        with database.SessionLocal() as db:
            other = UserLexicon(db, "other-owner", write_through=False)
            self.assertEqual(other.assign("PHONE", self.phones[1]), token)
            db.rollback()
        with database.SessionLocal() as db:
            self.assertEqual(db.query(LexiconEntry).count(), 0)

    def test_legacy_token_spelling_remains_the_same_mapping(self):
        from app.domain.models import EntityItem
        with database.SessionLocal() as db:
            db.add(LexiconEntry(id="legacy-entry", user_id="parallel-owner",
                                entity_type="PHONE", original_text=self.phones[0],
                                original_norm=self.phones[0], redacted_text="【电话1】"))
            db.commit()
        with database.SessionLocal() as db:
            lexicon = UserLexicon(db, "parallel-owner", write_through=False)
            token = lexicon.assign("PHONE", self.phones[0])
            self.assertEqual(token, "{{电话_0001}}")
            lexicon.persist_items([EntityItem(id="PHONE_0001", entity_type="PHONE",
                                              original_text=self.phones[0], redacted_text=token,
                                              source="regex", confidence=1, start=3, end=14)])
            db.commit()
            self.assertEqual(db.query(LexiconEntry).count(), 1)


if __name__ == "__main__":
    unittest.main()
