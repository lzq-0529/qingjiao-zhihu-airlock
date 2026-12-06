import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from app.recognition.ner import ernie_ner, span_ner
from app.domain.models import EntityItem
from app.recognition.redactor import finalize_entities, redact_text_with_items
from app.domain.restorer import restore_text


def _span_checkpoint(root: Path, types: list[str]) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    (root / "span.json").write_text(json.dumps({"types": types, "head_size": 64, "max_span": 64}), encoding="utf-8")
    (root / "span_head.pt").write_bytes(b"")
    return root


class _FakeSpanModel:
    cuts: dict[str, float] = {}

    def __init__(self, spans_by_text: dict[str, list[tuple[int, int, str, float]]]) -> None:
        self.spans_by_text = spans_by_text

    def predict(self, texts, floor=None):
        return [self.spans_by_text.get(text, []) for text in texts]


def _item(text: str, value: str, entity_type: str, source: str, start: int | None = None) -> EntityItem:
    start = text.index(value) if start is None else start
    return EntityItem(
        id="",
        original_text=value,
        redacted_text="",
        entity_type=entity_type,
        source=source,
        confidence=1.0,
        start=start,
        end=start + len(value),
    )


class SpanCheckpointTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = _span_checkpoint(
            Path(self.tmp.name) / "v8",
            ["PERSON", "ORGANIZATION", "LOCATION", "ADDRESS", "POLICY_DOCUMENT", "FILE_NAME"],
        )

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_span_checkpoint_needs_head_and_config(self) -> None:
        self.assertTrue(span_ner.is_span_checkpoint(self.root))
        (self.root / "span_head.pt").unlink()
        self.assertFalse(span_ner.is_span_checkpoint(self.root))

    def test_product_types_drop_place_names_and_map_address(self) -> None:
        self.assertEqual(
            span_ner.product_types(self.root),
            {"PERSON", "ORGANIZATION", "LOCATION", "POLICY_DOCUMENT", "FILE_NAME"},
        )

    def test_configured_types_follow_the_checkpoint(self) -> None:
        with mock.patch.dict(os.environ, {"SZZZ_ERNIE_NER_MODEL": str(self.root)}):
            self.assertIn("POLICY_DOCUMENT", ernie_ner.configured_types())
        with mock.patch.dict(os.environ, {"SZZZ_ERNIE_NER_MODEL": str(Path(self.tmp.name) / "bio")}):
            self.assertEqual(ernie_ner.configured_types(), {"PERSON", "ORGANIZATION", "LOCATION"})


class TitleRepairTest(unittest.TestCase):
    cuts = {"PERSON": 0.4, "JOB_TITLE": 0.5, "HONORIFIC": 0.5}

    def _persons(self, text, spans):
        return sorted(text[s:e] for s, e, k, _ in span_ner.repair_title_mentions(text, spans, self.cuts) if k == "PERSON")

    def test_job_title_over_surname_and_title_becomes_person(self) -> None:
        text = "董教授说明天开会。"
        self.assertEqual(self._persons(text, [(0, 3, "JOB_TITLE", 0.63), (0, 3, "PERSON", 0.08)]), ["董教授"])

    def test_low_scored_person_candidate_is_kept(self) -> None:
        text = "宋老师说明天开会，向律师也同意。"
        self.assertEqual(self._persons(text, [(0, 3, "PERSON", 1.0), (9, 12, "PERSON", 0.31)]), ["向律师", "宋老师"])

    def test_compound_surname_takes_its_title(self) -> None:
        text = "盖老师说明天开会，呼延医生也同意。"
        self.assertEqual(self._persons(text, [(0, 3, "PERSON", 0.97), (9, 11, "PERSON", 1.0)]), ["呼延医生", "盖老师"])

    def test_untagged_compound_surname_with_title(self) -> None:
        self.assertEqual(self._persons("南宫书记说明天开会。", []), ["南宫书记"])
        self.assertEqual(self._persons("濮阳局长说明天开会。", []), [])

    def test_words_that_look_like_surname_and_title_stay(self) -> None:
        text = "车工和高工都到了，原局长也来了。"
        spans = [(0, 2, "JOB_TITLE", 0.9), (3, 5, "JOB_TITLE", 0.9), (9, 12, "JOB_TITLE", 0.9)]
        self.assertEqual(self._persons(text, spans), [])
        self.assertEqual(self._persons("王经理的电话。", []), [])


class BranchRepairTest(unittest.TestCase):
    cuts = {"ORGANIZATION": 0.4}

    def _orgs(self, text, spans):
        return sorted(text[s:e] for s, e, k, _ in span_ner.repair_spans(text, spans, self.cuts) if k == "ORGANIZATION")

    def test_low_scored_branch_extends_the_organisation(self) -> None:
        text = "抄送：中国证监会四川监管局。"
        spans = [(3, 8, "ORGANIZATION", 0.95), (3, 13, "ORGANIZATION", 0.31)]
        self.assertEqual(self._orgs(text, spans), ["中国证监会", "中国证监会四川监管局"])

    def test_department_is_not_a_branch(self) -> None:
        text = "成都叶衡智能装备有限责任公司人力资源部负责招聘。"
        spans = [(0, 14, "ORGANIZATION", 0.99), (0, 19, "ORGANIZATION", 0.2)]
        self.assertEqual(self._orgs(text, spans), ["成都叶衡智能装备有限责任公司"])


class SpanRecognizerTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = _span_checkpoint(
            Path(self.tmp.name) / "v8",
            ["PERSON", "ORGANIZATION", "LOCATION", "ADDRESS", "LEGAL_REGULATION", "POLICY_DOCUMENT"],
        )
        self.env = mock.patch.dict(os.environ, {"SZZZ_ERNIE_NER_MODEL": str(self.root), "SZZZ_NER_BACKEND": "ernie"})
        self.env.start()

    def tearDown(self) -> None:
        self.env.stop()
        ernie_ner.ErnieNERRecognizer._loaded.pop(str(self.root.resolve()), None)
        self.tmp.cleanup()

    def _recognizer(self, spans_by_text) -> ernie_ner.ErnieNERRecognizer:
        ernie_ner.ErnieNERRecognizer._loaded[str(self.root.resolve())] = _FakeSpanModel(spans_by_text)
        return ernie_ner.ErnieNERRecognizer()

    def test_span_checkpoint_runs_as_pure_model(self) -> None:
        recognizer = self._recognizer({})
        self.assertTrue(recognizer.span)
        self.assertEqual(recognizer.name, ernie_ner.RAW_SOURCE)

    def test_all_levels_mapped_to_product_types(self) -> None:
        text = "住所：北京市海淀区清华大学紫荆公寓5号楼，位于北京。"
        address = "北京市海淀区清华大学紫荆公寓5号楼"
        a = text.index(address)
        o = text.index("清华大学")
        p = text.rindex("北京")
        recognizer = self._recognizer({
            text: [
                (a, a + len(address), "ADDRESS", 0.99),
                (o, o + 4, "ORGANIZATION", 0.97),
                (p, p + 2, "LOCATION", 0.95),
                (3, 4, "PERSON", 0.9),
            ]
        })
        found = {(item.original_text, item.entity_type) for item in recognizer.detect(text)}
        self.assertEqual(found, {(address, "LOCATION"), ("清华大学", "ORGANIZATION")})

    def test_model_owns_its_types_over_rules(self) -> None:
        text = "根据《深圳证券交易所股票上市规则》的规定。"
        policy = "深圳证券交易所股票上市规则"
        items = [
            _item(text, policy, "POLICY_DOCUMENT", ernie_ner.RAW_SOURCE),
            _item(text, "《深圳证券交易所股票上市规则》", "LEGAL_REGULATION", "regex"),
        ]
        final = finalize_entities(items, text=text)
        self.assertEqual([(i.original_text, i.entity_type) for i in final], [(policy, "POLICY_DOCUMENT")])

    def test_nested_spans_replace_outermost_and_restore_exactly(self) -> None:
        text = "送达地址：北京市海淀区清华大学紫荆公寓5号楼302室，联系人张伟。"
        address = "北京市海淀区清华大学紫荆公寓5号楼302室"
        items = [
            _item(text, address, "LOCATION", ernie_ner.RAW_SOURCE),
            _item(text, "清华大学", "ORGANIZATION", ernie_ner.RAW_SOURCE),
            _item(text, "张伟", "PERSON", ernie_ner.RAW_SOURCE),
        ]
        redacted, mapping = redact_text_with_items(text, items, source_file="t.txt")
        self.assertEqual({i.original_text for i in mapping.items}, {address, "张伟"})
        self.assertNotIn("清华", redacted)
        self.assertEqual(restore_text(redacted, mapping), text)


if __name__ == "__main__":
    unittest.main()
