import json
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from app.domain.lexicon import LocalLexicon, get_lexicon, token_style_scope
from app.domain.models import EntityItem, RedactionMap
from app.recognition.redactor import redact_text
from app.domain.restorer import applied_restore_map, restore_text


class LexiconPersistenceTest(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.path = Path(self.tmp.name) / "lexicon.json"
        self.previous_path = os.environ.get("SZZZ_LEXICON_PATH")
        self.previous_isolate = os.environ.get("SZZZ_LEXICON_ISOLATE")
        os.environ["SZZZ_LEXICON_PATH"] = str(self.path)
        os.environ["SZZZ_LEXICON_ISOLATE"] = "0"
        import app.domain.lexicon as lexicon_mod

        lexicon_mod._cached = None
        lexicon_mod._cached_path = None

    def tearDown(self):
        import app.domain.lexicon as lexicon_mod

        lexicon_mod._cached = None
        lexicon_mod._cached_path = None
        if self.previous_path is None:
            os.environ.pop("SZZZ_LEXICON_PATH", None)
        else:
            os.environ["SZZZ_LEXICON_PATH"] = self.previous_path
        if self.previous_isolate is None:
            os.environ.pop("SZZZ_LEXICON_ISOLATE", None)
        else:
            os.environ["SZZZ_LEXICON_ISOLATE"] = self.previous_isolate
        self.tmp.cleanup()

    def test_same_word_reuses_existing_number(self):
        first, first_map = redact_text("联系人：李四，电话13800138000。", source_file="a.txt")
        second, second_map = redact_text("联系人：李四，电话13800138000。", source_file="b.txt")
        first_tokens = {item.original_text: item.redacted_text for item in first_map.items}
        second_tokens = {item.original_text: item.redacted_text for item in second_map.items}
        self.assertEqual(first_tokens["李四"], second_tokens["李四"])
        self.assertEqual(first_tokens["13800138000"], second_tokens["13800138000"])
        self.assertIn(first_tokens["李四"], first)
        self.assertIn(second_tokens["李四"], second)

    def test_new_word_gets_next_number(self):
        redact_text("联系人：李四。", source_file="a.txt")
        _, next_map = redact_text("联系人：王五。", source_file="b.txt")
        tokens = {item.original_text: item.redacted_text for item in next_map.items}
        self.assertEqual(tokens["王五"], "{{人名_0002}}")

    def test_whitespace_variants_get_distinct_reversible_tokens(self):
        lexicon = get_lexicon()
        inline = lexicon.assign("ORGANIZATION", "甲方 科技")
        wrapped = lexicon.assign("ORGANIZATION", "甲方\n科技")
        self.assertNotEqual(inline, wrapped)

    def test_restore_with_map_ignores_other_lexicon_tokens(self):
        get_lexicon().assign("ORGANIZATION", "甲公司")
        current = RedactionMap(
            source_file="销售合同.docx",
            items=[
                EntityItem(
                    id="org-1",
                    original_text="乙公司",
                    redacted_text="【机构1】",
                    entity_type="ORGANIZATION",
                    source="manual",
                    confidence=1.0,
                    start=0,
                    end=3,
                    confirmed=True,
                )
            ],
        )
        restored = restore_text("签约【机构1】。", current)
        self.assertIn("乙公司", restored)
        self.assertNotIn("甲公司", restored)
        self.assertEqual(restore_text("签约{{机构_0001}}。", current), "签约乙公司。")
        applied = applied_restore_map("销售合同.docx", "签约{{机构_0001}}。", current)
        self.assertEqual(applied.items[0].redacted_text, "{{机构_0001}}")

    def test_restore_without_map_uses_local_lexicon(self):
        redacted, _ = redact_text("电话13800138000。", source_file="a.txt")
        import app.domain.lexicon as lexicon_mod

        lexicon_mod._cached = None
        lexicon_mod._cached_path = None
        restored = restore_text(redacted, None)
        self.assertIn("13800138000", restored)
        self.assertNotIn("{{电话_", restored)

    def test_items_in_lists_tokens_found_in_text(self):
        redacted, _ = redact_text("联系人：李四，电话13800138000。", source_file="a.txt")
        items = get_lexicon().items_in(redacted)
        tokens = {item.redacted_text: item.original_text for item in items}
        self.assertEqual(tokens.get("{{人名_0001}}"), "李四")
        self.assertEqual(tokens.get("{{电话_0001}}"), "13800138000")

    def test_mapping_has_unique_keys_and_values(self):
        lexicon = get_lexicon()
        first = lexicon.assign("PERSON", "李四")
        again = lexicon.assign("ORGANIZATION", "李四")
        self.assertEqual(first, again)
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
        self.assertEqual(lexicon.lookup("PERSON", "李四"), first)
        self.assertNotEqual(lexicon.lookup("PERSON", "王五"), first)
        self.assertEqual(len(set(lexicon._by_key.values())), len(lexicon._by_key))
        self.assertEqual(len(lexicon._by_token), len(set(lexicon._by_token)))

    def test_file_is_kept_on_disk(self):
        redact_text("联系人：李四。", source_file="a.txt")
        self.assertTrue(self.path.exists())
        reloaded = LocalLexicon(self.path)
        self.assertEqual(reloaded.lookup("PERSON", "李四"), "{{人名_0001}}")
        self.assertGreaterEqual(reloaded.count, 1)

    def test_deferred_assignments_flush_the_lexicon_once(self):
        lexicon = LocalLexicon(self.path)
        with patch.object(lexicon, "_save_unlocked", wraps=lexicon._save_unlocked) as save:
            for index in range(100):
                lexicon.assign("PERSON", f"测试姓名{index}", persist=False)
            self.assertEqual(save.call_count, 0)
            lexicon.remember_items([])
            self.assertEqual(save.call_count, 1)

        reloaded = LocalLexicon(self.path)
        self.assertEqual(reloaded.count, 100)
        self.assertEqual(reloaded.lookup("ORGANIZATION", "测试姓名99"), "{{人名_0100}}")

    def test_legacy_persisted_token_restores_from_new_brace_alias(self):
        self.path.write_text(
            json.dumps(
                {
                    "entries": [
                        {
                            "entity_type": "PERSON",
                            "original_text": "李四",
                            "redacted_text": "【人名1】",
                        }
                    ]
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        legacy = LocalLexicon(self.path)
        mapping = legacy.token_to_original()
        self.assertEqual(mapping["【人名1】"], "李四")
        self.assertEqual(mapping["{{人名_0001}}"], "李四")

    def test_legacy_style_request_cannot_reenable_bracket_generation(self):
        lexicon = LocalLexicon(self.path)
        with token_style_scope("legacy"):
            token = lexicon.assign("PERSON", "李四")
        self.assertEqual(token, "{{人名_0001}}")
