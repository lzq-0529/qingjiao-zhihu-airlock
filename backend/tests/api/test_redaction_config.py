import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi.testclient import TestClient


class RedactionConfigApiTest(unittest.TestCase):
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
            json={"email": "alice@example.com", "username": "alice", "password": "secret12", "display_name": "Alice"},
        )
        self.assertEqual(response.status_code, 200, response.text)

    def tearDown(self):
        for key, value in self.previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self.tmp.cleanup()

    def test_custom_type_examples_join_the_redaction_pipeline(self):
        created = self.client.post(
            "/api/redaction-config/custom-types",
            json={
                "name": "客户代号",
                "definition": "合同中用于指代客户的内部代号",
                "examples": ["海鸥计划", "北辰项目组"],
            },
        )
        self.assertEqual(created.status_code, 200, created.text)
        item = created.json()

        redacted = self.client.post(
            "/api/redact-text",
            json={
                "text": "本次服务客户代号为海鸥计划。",
                "entity_types": [item["code"]],
                "enable_raner": False,
                "placeholder_style": "typed_braces",
            },
        )
        self.assertEqual(redacted.status_code, 200, redacted.text)
        findings = redacted.json()["redaction_map"]["items"]
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0]["entity_type"], item["code"])
        self.assertEqual(findings[0]["field_name"], "客户代号")
        self.assertEqual(findings[0]["custom_type_id"], item["id"])
        self.assertEqual(findings[0]["redacted_text"], "{{客户代号_0001}}")

    def test_custom_type_crud_and_account_isolation(self):
        created = self.client.post(
            "/api/redaction-config/custom-types",
            json={"name": "内部项目", "definition": "尚未公开的项目名称", "examples": ["启明星"]},
        ).json()
        updated = self.client.put(
            f"/api/redaction-config/custom-types/{created['id']}",
            json={"definition": "内部项目完整名称", "enabled": False},
        )
        self.assertEqual(updated.status_code, 200, updated.text)
        self.assertFalse(updated.json()["enabled"])

        self.client.post("/api/auth/logout")
        self.client.post(
            "/api/auth/register",
            json={"email": "bob@example.com", "username": "bob", "password": "secret12", "display_name": "Bob"},
        )
        self.assertEqual(self.client.get("/api/redaction-config/custom-types").json()["items"], [])
        hidden = self.client.delete(f"/api/redaction-config/custom-types/{created['id']}")
        self.assertEqual(hidden.status_code, 404)

    def test_custom_types_can_be_organized_into_categories(self):
        category = self.client.post(
            "/api/redaction-config/custom-categories",
            json={"name": "诉讼项目"},
        )
        self.assertEqual(category.status_code, 200, category.text)
        category_id = category.json()["id"]
        created = self.client.post(
            "/api/redaction-config/custom-types",
            json={
                "category_id": category_id,
                "name": "内部案名",
                "definition": "尚未公开的内部案件名称",
                "examples": ["北辰一号案"],
            },
        )
        self.assertEqual(created.status_code, 200, created.text)
        self.assertEqual(created.json()["category_id"], category_id)

        non_empty = self.client.delete(
            f"/api/redaction-config/custom-categories/{category_id}"
        )
        self.assertEqual(non_empty.status_code, 400)

        non_empty_type = self.client.delete(
            f"/api/redaction-config/custom-types/{created.json()['id']}"
        )
        self.assertEqual(non_empty_type.status_code, 400)
        self.assertIn("词条", non_empty_type.text)

        cleared = self.client.put(
            f"/api/redaction-config/custom-types/{created.json()['id']}",
            json={"examples": []},
        )
        self.assertEqual(cleared.status_code, 200, cleared.text)
        self.assertEqual(cleared.json()["examples"], [])

        deleted_type = self.client.delete(
            f"/api/redaction-config/custom-types/{created.json()['id']}"
        )
        self.assertEqual(deleted_type.status_code, 200, deleted_type.text)
        removed = self.client.delete(
            f"/api/redaction-config/custom-categories/{category_id}"
        )
        self.assertEqual(removed.status_code, 200, removed.text)

    def test_whitelist_enable_disable_and_bulk_delete(self):
        added = self.client.post(
            "/api/redaction-config/whitelist",
            json={"values": ["李四", "北京星河科技有限公司"], "note": "固定公开主体"},
        )
        self.assertEqual(added.status_code, 200, added.text)
        rows = added.json()["items"]
        self.assertEqual(len(rows), 2)

        skipped = self.client.post(
            "/api/redact-text",
            json={"text": "联系人：李四。", "entity_types": ["PERSON"], "enable_raner": False},
        )
        self.assertEqual(skipped.status_code, 200, skipped.text)
        self.assertEqual(skipped.json()["redaction_map"]["items"], [])

        li = next(row for row in rows if row["value"] == "李四")
        disabled = self.client.put(
            f"/api/redaction-config/whitelist/{li['id']}",
            json={"enabled": False},
        )
        self.assertEqual(disabled.status_code, 200, disabled.text)
        detected = self.client.post(
            "/api/redact-text",
            json={"text": "联系人：李四。", "entity_types": ["PERSON"], "enable_raner": False},
        )
        self.assertTrue(detected.json()["redaction_map"]["items"])

        deleted = self.client.post(
            "/api/redaction-config/whitelist/bulk",
            json={"ids": [row["id"] for row in rows], "action": "delete"},
        )
        self.assertEqual(deleted.status_code, 200, deleted.text)
        self.assertEqual(self.client.get("/api/redaction-config/whitelist").json()["items"], [])

    def test_personal_default_fields_are_persisted_and_isolated(self):
        initial = self.client.get("/api/redaction-config/preferences")
        self.assertEqual(initial.status_code, 200, initial.text)
        self.assertFalse(initial.json()["configured"])
        self.assertIn("PHONE", initial.json()["default_entity_types"])

        saved = self.client.put(
            "/api/redaction-config/preferences",
            json={
                "default_entity_types": ["PHONE", "EMAIL"],
                "default_extra_rule_ids": [],
                "enable_raner": False,
                "enable_ocr": False,
            },
        )
        self.assertEqual(saved.status_code, 200, saved.text)
        self.assertTrue(saved.json()["configured"])
        self.assertEqual(saved.json()["default_entity_types"], ["PHONE", "EMAIL"])
        self.assertFalse(saved.json()["enable_raner"])
        self.assertFalse(saved.json()["enable_ocr"])

        invalid = self.client.put(
            "/api/redaction-config/preferences",
            json={
                "default_entity_types": ["REMOVED_TYPE"],
                "default_extra_rule_ids": [],
            },
        )
        self.assertEqual(invalid.status_code, 400, invalid.text)

        self.client.post("/api/auth/logout")
        self.client.post(
            "/api/auth/register",
            json={"email": "bob@example.com", "username": "bob", "password": "secret12", "display_name": "Bob"},
        )
        other = self.client.get("/api/redaction-config/preferences")
        self.assertEqual(other.status_code, 200, other.text)
        self.assertFalse(other.json()["configured"])

    def test_blacklist_forces_redaction_even_when_entity_type_is_unselected(self):
        custom = self.client.post(
            "/api/redaction-config/custom-types",
            json={"name": "内部代号"},
        )
        self.assertEqual(custom.status_code, 200, custom.text)
        custom_type = custom.json()

        added_custom = self.client.post(
            "/api/redaction-config/blacklist",
            json={"values": ["海鸥九号"], "entity_type": custom_type["code"], "note": "保密代号"},
        )
        self.assertEqual(added_custom.status_code, 200, added_custom.text)
        self.assertEqual(added_custom.json()["items"][0]["field_name"], "内部代号")

        added_person = self.client.post(
            "/api/redaction-config/blacklist",
            json={"values": ["诸葛玄明"], "entity_type": "PERSON"},
        )
        self.assertEqual(added_person.status_code, 200, added_person.text)

        redacted = self.client.post(
            "/api/redact-text",
            json={
                "text": "本次项目代号为海鸥九号，对接人为诸葛玄明。",
                "entity_types": ["PHONE"],
                "enable_raner": False,
                "placeholder_style": "typed_braces",
            },
        )
        self.assertEqual(redacted.status_code, 200, redacted.text)
        body = redacted.json()
        self.assertIn("{{内部代号_0001}}", body["redacted_text"])
        self.assertIn("{{人名_0001}}", body["redacted_text"])
        items = body["redaction_map"]["items"]
        self.assertEqual({item["original_text"] for item in items}, {"海鸥九号", "诸葛玄明"})
        self.assertTrue(all(item["source"] == "blacklist" for item in items))

    def test_blacklist_and_whitelist_mutually_toggle_and_bulk_manage(self):
        wl = self.client.post(
            "/api/redaction-config/whitelist",
            json={"values": ["北京星云创投"], "note": "公开名"},
        )
        self.assertEqual(wl.status_code, 200, wl.text)

        bl = self.client.post(
            "/api/redaction-config/blacklist",
            json={"values": ["北京星云创投"], "entity_type": "ORGANIZATION"},
        )
        self.assertEqual(bl.status_code, 200, bl.text)
        bl_id = bl.json()["items"][0]["id"]

        wl_rows = self.client.get("/api/redaction-config/whitelist").json()["items"]
        self.assertFalse(wl_rows[0]["enabled"])

        redacted = self.client.post(
            "/api/redact-text",
            json={"text": "投资方为北京星云创投。", "entity_types": ["PHONE"], "enable_raner": False},
        )
        self.assertEqual(len(redacted.json()["redaction_map"]["items"]), 1)

        disabled = self.client.put(
            f"/api/redaction-config/blacklist/{bl_id}",
            json={"enabled": False},
        )
        self.assertEqual(disabled.status_code, 200, disabled.text)
        after_disable = self.client.post(
            "/api/redact-text",
            json={"text": "投资方为北京星云创投。", "entity_types": ["PHONE"], "enable_raner": False},
        )
        self.assertEqual(after_disable.json()["redaction_map"]["items"], [])

        deleted = self.client.post(
            "/api/redaction-config/blacklist/bulk",
            json={"ids": [bl_id], "action": "delete"},
        )
        self.assertEqual(deleted.status_code, 200, deleted.text)
        self.assertEqual(self.client.get("/api/redaction-config/blacklist").json()["items"], [])

    def test_reject_conflict_and_put_enable_mutual_exclusion_and_wrapped_matching(self):
        # 1. Add to blacklist
        bl = self.client.post(
            "/api/redaction-config/blacklist",
            json={"values": ["北京大成（昆明）律师事务所"], "entity_type": "ORGANIZATION"},
        )
        self.assertEqual(bl.status_code, 200, bl.text)
        bl_id = bl.json()["items"][0]["id"]

        # 2. Page action with reject_conflict=True must be rejected with 409 when already in blacklist
        wl_rejected = self.client.post(
            "/api/redaction-config/whitelist",
            json={
                "values": ["北京大成(昆明)律师事务所"],
                "entity_type": "ORGANIZATION",
                "reject_conflict": True,
            },
        )
        self.assertEqual(wl_rejected.status_code, 409, wl_rejected.text)

        # 3. Wrapped text and half-width brackets in document are detected by blacklist
        redacted = self.client.post(
            "/api/redact-text",
            json={
                "text": "代理机构为北京大成\n(昆明)律师事务所。",
                "entity_types": ["PHONE"],
                "enable_raner": False,
            },
        )
        self.assertEqual(redacted.status_code, 200, redacted.text)
        items = redacted.json()["redaction_map"]["items"]
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["source"], "blacklist")

        # 4. Adding to whitelist without remove_conflict disables blacklist; re-enabling blacklist via PUT disables whitelist
        wl = self.client.post(
            "/api/redaction-config/whitelist",
            json={"values": ["北京大成（昆明）律师事务所"], "entity_type": "ORGANIZATION"},
        )
        self.assertEqual(wl.status_code, 200, wl.text)
        self.assertFalse(self.client.get("/api/redaction-config/blacklist").json()["items"][0]["enabled"])

        re_enabled_bl = self.client.put(
            f"/api/redaction-config/blacklist/{bl_id}",
            json={"enabled": True},
        )
        self.assertEqual(re_enabled_bl.status_code, 200, re_enabled_bl.text)
        self.assertFalse(self.client.get("/api/redaction-config/whitelist").json()["items"][0]["enabled"])

        # 5. Re-enabling whitelist via bulk action disables blacklist
        wl_id = wl.json()["items"][0]["id"]
        bulk_wl = self.client.post(
            "/api/redaction-config/whitelist/bulk",
            json={"ids": [wl_id], "action": "enable"},
        )
        self.assertEqual(bulk_wl.status_code, 200, bulk_wl.text)
        self.assertFalse(self.client.get("/api/redaction-config/blacklist").json()["items"][0]["enabled"])

    def test_same_value_with_different_entity_types_can_coexist_across_whitelist_and_blacklist(self):
        # Blacklist has 刘子旗 as PERSON
        bl = self.client.post(
            "/api/redaction-config/blacklist",
            json={"values": ["刘子旗"], "entity_type": "PERSON"},
        )
        self.assertEqual(bl.status_code, 200, bl.text)

        # Same value + same type (PERSON) with reject_conflict=True is rejected
        same_type_conflict = self.client.post(
            "/api/redaction-config/whitelist",
            json={"values": ["刘子旗"], "entity_type": "PERSON", "reject_conflict": True},
        )
        self.assertEqual(same_type_conflict.status_code, 409, same_type_conflict.text)

        # Same value + different type (ORGANIZATION_ABBR) can coexist without disabling PERSON in blacklist!
        diff_type_wl = self.client.post(
            "/api/redaction-config/whitelist",
            json={"values": ["刘子旗"], "entity_type": "ORGANIZATION_ABBR"},
        )
        self.assertEqual(diff_type_wl.status_code, 200, diff_type_wl.text)

        bl_items = self.client.get("/api/redaction-config/blacklist").json()["items"]
        wl_items = self.client.get("/api/redaction-config/whitelist").json()["items"]
        self.assertEqual(len(bl_items), 1)
        self.assertTrue(bl_items[0]["enabled"])
        self.assertEqual(bl_items[0]["entity_type"], "PERSON")
        self.assertEqual(len(wl_items), 1)
        self.assertTrue(wl_items[0]["enabled"])
        self.assertEqual(wl_items[0]["entity_type"], "ORGANIZATION_ABBR")


if __name__ == "__main__":
    unittest.main()
