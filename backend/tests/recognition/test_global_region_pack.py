"""Tests for SZZZ_REGION=global swappable model/language/rules pack on the unified backend."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

from app.core import config
from app.core.messages_en import localize, to_english
from app.recognition.rules.format_rules import detect_format_fields
from app.recognition.rules.intl_rules import detect_intl_fields

BACKEND_DIR = Path(__file__).resolve().parents[2]


def _run_global_snippet(code: str) -> dict:
    env = dict(os.environ)
    env["SZZZ_REGION"] = "global"
    env["SZZZ_LEXICON_ISOLATE"] = "1"
    proc = subprocess.run(
        [sys.executable, "-c", code],
        cwd=str(BACKEND_DIR),
        env=env,
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        raise AssertionError(f"global subprocess failed ({proc.returncode}):\n{proc.stderr}")
    return json.loads(proc.stdout.strip().splitlines()[-1])


class GlobalRulesPackTest(unittest.TestCase):
    def test_english_money_date_time_rules(self) -> None:
        text = (
            "Purchase Price: 50,000. The aggregate price is Five Million United States Dollars ($5,000,000 USD), "
            "or $1.5M to $2.5M ($500/hr), payable on the 27th day of November 2018 at 9:30 AM - 5:00 PM EST. "
            "Filed May 2026. Do not match 500,000 shares, may 2026, or 10 PM2.5."
        )
        found = {(i.entity_type, i.original_text) for i in detect_format_fields(text)}
        self.assertIn(("MONEY", "50,000"), found)
        self.assertIn(("MONEY", "Five Million United States Dollars ($5,000,000 USD)"), found)
        self.assertIn(("MONEY", "$1.5M to $2.5M"), found)
        self.assertIn(("MONEY", "$500/hr"), found)
        self.assertIn(("DATE", "27th day of November 2018"), found)
        self.assertIn(("DATE", "May 2026"), found)
        self.assertIn(("TIME", "9:30 AM - 5:00 PM EST"), found)
        self.assertNotIn(("MONEY", "500,000"), found)
        self.assertNotIn(("DATE", "may 2026"), found)
        self.assertNotIn(("TIME", "10 PM"), found)

    def test_intl_rules_detects_us_eu_identifiers(self) -> None:
        text = "SSN: 123-45-6789, EIN: 12-3456789, IBAN: DE89 3704 0044 0532 0130 00, VAT: DE136695976."
        found = {(i.entity_type, i.original_text) for i in detect_intl_fields(text)}
        self.assertIn(("INTL_ID", "123-45-6789"), found)
        self.assertIn(("INTL_ORG_ID", "12-3456789"), found)
        self.assertIn(("BANK_ACCOUNT", "DE89 3704 0044 0532 0130 00"), found)
        self.assertIn(("INTL_ORG_ID", "DE136695976"), found)

    def test_localize_respects_region(self) -> None:
        self.assertEqual(to_english("排队中"), "Queued.")
        self.assertEqual(to_english("无效的导出类型"), "Invalid export type.")
        if config.is_global_region():
            self.assertEqual(localize("排队中"), "Queued.")
        else:
            self.assertEqual(localize("排队中"), "排队中")

    def test_global_region_switches_registry_subtypes_model_and_redaction(self) -> None:
        result = _run_global_snippet(
            """
import json
from app.core import config
from app.core.messages_en import localize
from app.domain.field_registry import DEFAULT_PERSONAL_ENTITY_TYPES, DISPLAY_LABELS, TOKEN_LABELS
from app.domain.redaction_mode import FILENAME_SUFFIX
from app.recognition.ner import ernie_ner
from app.recognition.redactor import redact_text
from app.domain.restorer import restore_text
from app.recognition.rules.field_subtypes import SUBTYPE_IDS, classify
from app.api.routers.documents import ARCHIVE_NAMES

sample = "John Smith signed for Acme Holdings Inc. (SSN: 123-45-6789) for Five Million Dollars ($5,000,000) on May 1, 2026."
redacted, mapping = redact_text(
    sample,
    source_file="sample.txt",
    entity_types=["PERSON", "ORGANIZATION", "LOCATION", "INTL_ID", "INTL_ORG_ID", "MONEY", "DATE", "TIME"],
)
restored = restore_text(redacted, mapping)
print(json.dumps({
    "is_global": config.is_global_region(),
    "person_token": TOKEN_LABELS["PERSON"],
    "org_token": TOKEN_LABELS["ORGANIZATION"],
    "money_token": TOKEN_LABELS["MONEY"],
    "has_intl_id_default": "INTL_ID" in DEFAULT_PERSONAL_ENTITY_TYPES,
    "has_money_bare": "MONEY.bare" in SUBTYPE_IDS,
    "money_written_subtype": classify("MONEY", "Five Million Dollars ($5,000,000)"),
    "model_name": ernie_ner.model_dir().name,
    "suffix": FILENAME_SUFFIX["placeholder"],
    "archive_both": ARCHIVE_NAMES["both"],
    "localized_queued": localize("排队中"),
    "redacted": redacted,
    "exact_restore": restored == sample,
    "entity_types": sorted({item.entity_type for item in mapping.items}),
}))
"""
        )
        self.assertTrue(result["is_global"])
        self.assertEqual(result["person_token"], "NAME")
        self.assertEqual(result["org_token"], "ORG")
        self.assertEqual(result["money_token"], "AMOUNT")
        self.assertTrue(result["has_intl_id_default"])
        self.assertTrue(result["has_money_bare"])
        self.assertEqual(result["money_written_subtype"], "MONEY.upper")
        self.assertEqual(result["suffix"], "redacted")
        self.assertEqual(result["archive_both"], "originals_and_redacted.zip")
        self.assertEqual(result["localized_queued"], "Queued.")
        self.assertIn("{{AMOUNT_0001}}", result["redacted"])
        self.assertIn("{{INTL_ID_0001}}", result["redacted"])
        self.assertTrue(result["exact_restore"])
        self.assertIn("INTL_ID", result["entity_types"])
        self.assertIn("MONEY", result["entity_types"])
        self.assertIn("DATE", result["entity_types"])
        # When intl-roberta-l12-span exists in .model_cache, model_dir selects it
        intl_cache = Path(os.environ.get("SZZZ_APP_ROOT") or BACKEND_DIR.parents[3]) / ".model_cache" / "ernie-ner" / "intl-roberta-l12-span" / "span.json"
        if intl_cache.is_file():
            self.assertEqual(result["model_name"], "intl-roberta-l12-span")


if __name__ == "__main__":
    unittest.main()
