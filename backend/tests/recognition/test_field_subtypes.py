import os
import unittest
from unittest import mock

from app.recognition.rules.any_rules import catalog_payload
from app.recognition.rules.field_subtypes import SUBTYPE_IDS, classify
from app.domain.recognition_snapshot import incompatibility_reason, project_existing_map
from app.recognition.redactor import detect_entities, redact_text, redact_text_with_items
from app.domain.review_state import source_digest


class FieldSubtypesTest(unittest.TestCase):
    def setUp(self) -> None:
        self.env = mock.patch.dict(os.environ, {"SZZZ_NER_BACKEND": "raner"})
        self.env.start()

    def tearDown(self) -> None:
        self.env.stop()

    def test_classification(self) -> None:
        cases = [
            ("PHONE", "400-123-4567", "PHONE.service"),
            ("PHONE", "+852 2345 6789", "PHONE.international"),
            ("PHONE", "0086-13812345678", "PHONE.mobile"),
            ("PHONE", "010-12345678-8001", "PHONE.landline"),
            ("MONEY", "500元/小时", "MONEY.unit_price"),
            ("MONEY", "120万-150万元", "MONEY.range"),
            ("MONEY", "HK$5,000", "MONEY.foreign"),
            ("MONEY", "人民币壹佰贰拾万元整（¥1,200,000.00）", "MONEY.upper"),
            ("MONEY", "人民币120万元", "MONEY.amount"),
            ("DATE", "2025 年10 月", "DATE.year_month"),
            ("DATE", "5月12日", "DATE.month_day"),
            ("DATE", "May 1, 2026", "DATE.english"),
            ("STOCK_CODE", "00700.HK", "STOCK_CODE.hk"),
            ("STOCK_CODE", "127072", "STOCK_CODE.bond"),
            ("OTHER_NUMBER", "临2025-051", "OTHER_NUMBER.announcement"),
            ("TIME", "上午9时30分至12时15分", "TIME.range"),
        ]
        for kind, value, expected in cases:
            self.assertEqual(classify(kind, value), expected, value)
            self.assertIn(expected, SUBTYPE_IDS)

    def test_switched_off_subtype_is_not_masked(self) -> None:
        text = "律师费500元/小时，总价120万元。"
        all_money = {i.original_text for i in redact_text(text, entity_types=["MONEY"])[1].items}
        self.assertEqual(all_money, {"500元/小时", "120万元"})
        narrowed = redact_text(text, entity_types=["MONEY", "-MONEY.unit_price"])[1].items
        self.assertEqual([(i.original_text, i.subtype) for i in narrowed], [("120万元", "MONEY.amount")])

    def test_items_carry_their_subtype(self) -> None:
        text = "联系电话：400-123-4567，证券代码：300224.SZ"
        _, mapping = redact_text_with_items(text, detect_entities(text), entity_types=["PHONE", "STOCK_CODE"])
        self.assertEqual({(i.entity_type, i.subtype) for i in mapping.items}, {("PHONE", "PHONE.service"), ("STOCK_CODE", "STOCK_CODE.a_share")})

    def test_existing_map_projection_drops_switched_off_subtype(self) -> None:
        text = "律师费500元/小时，总价120万元。"
        _, mapping = redact_text(text, entity_types=["MONEY"])
        current = {**mapping.to_dict(), "source_digest": source_digest(text)}
        _, projected = project_existing_map(current, source_text=text, entity_types=["MONEY", "-MONEY.unit_price"], extra_rule_ids=[])
        self.assertEqual([i["original_text"] for i in projected["items"]], ["120万元"])

    def test_subtype_tokens_do_not_invalidate_a_snapshot(self) -> None:
        text = "总价120万元。"
        snapshot = {"version": 2, "source_digest": source_digest(text), "entity_types": ["MONEY"], "extra_rule_ids": [],
                    "enable_raner": False, "enable_ocr": False, "config_signature": "x"}
        reason = incompatibility_reason(snapshot, source_text=text, entity_types=["MONEY", "-MONEY.unit_price"],
                                        extra_rule_ids=[], enable_raner=False, enable_ocr=False, config_signature="x")
        self.assertIsNone(reason)

    def test_catalog_lists_subtypes_and_no_extension_rules(self) -> None:
        payload = catalog_payload()
        money = next(t for t in payload["types"] if t["id"] == "MONEY")
        self.assertIn("MONEY.unit_price", {s["id"] for s in money["subtypes"]})
        self.assertEqual(payload["rules"], [])


if __name__ == "__main__":
    unittest.main()
