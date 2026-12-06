"""Business-level regressions for ambiguous restore and review precedence."""

import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.domain.models import EntityItem, RedactionMap
from app.domain.redaction_config import _whitelist, is_whitelisted
from app.domain.restorer import require_complete_restoration, restoration_status, restore_text


class SensitiveBoundaryRegressionTest(unittest.TestCase):
    def test_ambiguous_extra_placeholder_stays_unresolved(self):
        token = "{{人名_0001}}"
        mapping = RedactionMap(
            source_file="legacy.txt",
            items=[
                EntityItem(
                    id=str(index), original_text=name, redacted_text=token,
                    entity_type="PERSON", source="manual", confidence=1.0,
                    start=index * 3, end=index * 3 + len(name),
                )
                for index, name in enumerate(("张三", "李四"))
            ],
        )
        draft = "、".join([token] * 3)
        self.assertEqual(restore_text(draft, mapping), f"张三、李四、{token}")
        status = restoration_status(draft, mapping)
        self.assertEqual(status["applied_count"], 2)
        self.assertEqual(status["unmatched_count"], 1)
        with self.assertRaises(ValueError):
            require_complete_restoration(draft, mapping)

    def test_nonempty_custom_whitelist_value_matches_spacing_variant(self):
        scope = _whitelist.set(frozenset({"北辰  项目组"}))
        try:
            self.assertTrue(is_whitelisted("北辰项目组", "ORGANIZATION"))
            self.assertFalse(is_whitelisted("南辰项目组", "ORGANIZATION"))
        finally:
            _whitelist.reset(scope)

    def test_document_occurrence_exclusion_beats_global_blacklist(self):
        with TemporaryDirectory() as directory, patch.dict(os.environ, {
            "SZZZ_DATA_DIR": directory,
            "SZZZ_ADMIN_USERNAME": "admin",
            "SZZZ_ADMIN_PASSWORD": "admin12345",
            "SZZZ_LEXICON_ISOLATE": "1",
            "SZZZ_EDITION": Path(__file__).resolve().parents[3].name,
        }):
            import app.core.db as db_mod
            from app.api.web import create_app

            db_mod.engine = None
            db_mod.SessionLocal = None
            client = TestClient(create_app(), raise_server_exceptions=False)
            registration = client.post("/api/auth/register", json={
                "email": "reviewer@example.com", "username": "reviewer",
                "password": "secret12", "display_name": "Reviewer",
            })
            self.assertEqual(registration.status_code, 200, registration.text)
            blacklist = client.post("/api/redaction-config/blacklist", json={
                "values": ["张三"], "entity_type": "PERSON",
            })
            self.assertEqual(blacklist.status_code, 200, blacklist.text)
            body = {
                "text": "张三和张三", "source_file": "case.txt",
                "entity_types": ["PERSON"], "enable_raner": False,
            }
            first = client.post("/api/redact-text", json=body)
            self.assertEqual(first.status_code, 200, first.text)
            first_map = first.json()["redaction_map"]
            self.assertEqual([item["start"] for item in first_map["items"]], [0, 3])
            excluded = first_map["items"].pop(0)
            excluded.update({"source": "blacklist", "blacklist_override": True})
            first_map["exclusions"] = [excluded]
            first_map["review_revision"] = first_map.get("review_revision", 0) + 1
            reviewed = client.post("/api/redact-text", json={**body, "existing_map": first_map})
            self.assertEqual(reviewed.status_code, 200, reviewed.text)
            result = reviewed.json()["redaction_map"]
            self.assertEqual([item["start"] for item in result["items"]], [3])
            self.assertEqual([item["start"] for item in result["exclusions"]], [0])
