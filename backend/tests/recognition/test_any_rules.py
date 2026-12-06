import unittest

from app.recognition.rules.any_rules import (
    COMPILED_RULES,
    catalog_payload,
    extra_rules_enabled,
    normalize_extra_rule_ids,
)
from app.recognition.redactor import detect_entities, redact_text


class ExtraRulesTest(unittest.TestCase):
    def test_catalog_compiles(self):
        self.assertGreaterEqual(len(COMPILED_RULES), 50)
        self.assertIn("plate-all", COMPILED_RULES)
        self.assertIn("date-zh-month-day", COMPILED_RULES)

    def test_high_confidence_plate_is_enabled_by_its_field_type(self):
        text = "车牌京A00599，签署于2026年5月，活动日5月1日。"
        found = {
            (item.entity_type, item.original_text)
            for item in detect_entities(text, entity_types=["LICENSE_PLATE"])
        }
        self.assertEqual(found, {("LICENSE_PLATE", "京A00599")})

    def test_selected_plate_and_chinese_dates(self):
        text = "车牌京A00599，签署于2026年5月，活动日5月1日。"
        with extra_rules_enabled(["date-zh-year-month", "date-zh-month-day"]):
            items = detect_entities(text)
        found = {(item.entity_type, item.original_text) for item in items}
        self.assertIn(("LICENSE_PLATE", "京A00599"), found)
        self.assertTrue(any(item.entity_type == "DATE" and "2026年5月" in item.original_text for item in items))
        self.assertTrue(any(item.entity_type == "DATE" and item.original_text == "5月1日" for item in items))

    def test_redact_keeps_unselected_extras_out(self):
        text = "联系电话13800138000，车牌京A00599。"
        redacted, redaction_map = redact_text(text, entity_types=["PHONE"])
        self.assertNotIn("13800138000", redacted)
        self.assertIn("京A00599", redacted)
        self.assertNotIn("LICENSE_PLATE", {item.entity_type for item in redaction_map.items})

    def test_url_with_port_includes_path_without_trailing_chinese_punctuation(self):
        url = "https://vault.example.cn:9443/case/a?download=1"
        with extra_rules_enabled(["url-with-port"]):
            items = detect_entities(f"链接为{url}，请勿外传。")
        urls = [item.original_text for item in items if item.entity_type == "URL"]
        self.assertEqual(urls, [url])

    def test_risky_generic_rules_cannot_be_enabled(self):
        rejected = {"bank-card", "cn-name", "domain", "qq", "wechat", "plate-all"}
        self.assertEqual(normalize_extra_rule_ids(sorted(rejected)), ())
        self.assertEqual(catalog_payload()["rules"], [])

    def test_generic_other_type_is_not_exposed(self):
        type_ids = {item["id"] for item in catalog_payload()["types"]}
        self.assertNotIn("OTHER", type_ids)

    def test_catalog_and_field_format_regexes_resist_10k_adversarial_backtracking(self):
        import re
        import time
        from app.recognition.redactor import _FIELD_VALUE_FORMATS

        payloads = (
            ("北京上海深圳广州科技有限公司集团" * 625)[:10000],
            ("123,456.7890" * 834)[:10000],
            "https://example.com" + ("/seg1234" * 1250)[:9981],
        )
        targets = [
            _FIELD_VALUE_FORMATS["EMAIL"],
            _FIELD_VALUE_FORMATS["PHONE"],
            COMPILED_RULES["url"].pattern,
            COMPILED_RULES["video-url"].pattern,
            COMPILED_RULES["image-url"].pattern,
            COMPILED_RULES["password-strong"].pattern,
            COMPILED_RULES["linux-hidden"].pattern,
        ]
        for pat in targets:
            # The stdlib regex engine runs synchronously in this thread. CPU time
            # detects expensive backtracking without charging CI scheduling pauses;
            # this budget intentionally does not bound waiting or wall latency.
            self.assertIsInstance(pat, re.Pattern)
            for payload in payloads:
                t0 = time.thread_time_ns()
                pat.search(payload)
                elapsed_ms = (time.thread_time_ns() - t0) / 1_000_000
                self.assertLess(elapsed_ms, 50.0, f"Slow regex {pat.pattern[:60]} used {elapsed_ms:.1f}ms CPU")
