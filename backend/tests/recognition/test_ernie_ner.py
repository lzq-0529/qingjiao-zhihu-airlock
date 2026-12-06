import tempfile
import unittest
from unittest import mock

from app.recognition.ner import ernie_ner, pipeline
from app.ocr import parse_settings
from app.domain.models import EntityItem
from app.recognition.redactor import _source_priority


class SentencePiecesTest(unittest.TestCase):
    def test_pieces_cover_text_and_respect_limit(self):
        text = "甲公司。乙公司；丙\n丁" + "很长的句子，" * 100 + "结束。尾巴"
        pieces = ernie_ner.sentence_pieces(text, 50)
        spans = sorted((offset, offset + len(piece)) for piece, offset in pieces)
        self.assertEqual(spans[0][0], 0)
        self.assertEqual(spans[-1][1], len(text))
        self.assertTrue(all(a[1] == b[0] for a, b in zip(spans, spans[1:])))
        self.assertTrue(all(len(piece) <= 50 for piece, _ in pieces))
        self.assertTrue(all(text[o : o + len(p)] == p for p, o in pieces))

    def test_blank_lines_split_but_wrapped_lines_stay_together(self):
        pieces = ernie_ner.sentence_pieces("联系人李\n四光负责交付\n\n第二段", 450)
        self.assertEqual([p for p, _ in pieces], ["联系人李\n四光负责交付\n\n", "第二段"])


class DecodeAndRulesTest(unittest.TestCase):
    def test_decode_joins_b_and_i_tokens(self):
        labels = ernie_ner.LABELS
        ids = [0, labels.index("B-PERSON"), labels.index("I-PERSON"), 0]
        spans = ernie_ner.decode(ids, [1.0, 0.9, 0.7, 1.0], [(0, 0), (0, 1), (1, 2), (0, 0)])
        self.assertEqual([(s, e, k) for s, e, k, _ in spans], [(0, 2, "PERSON")])
        self.assertAlmostEqual(spans[0][3], 0.8)

    def test_rules_drop_single_char_person_and_retype_org_suffix(self):
        text = "税合肥某某产业园运营中心浙江省杭州市文三路90号"
        spans = [(0, 1, "PERSON", 0.9), (1, 12, "LOCATION", 0.5), (12, len(text), "ADDRESS", 0.99)]
        out = ernie_ner.postprocess(text, spans)
        self.assertEqual([(s, e, k) for s, e, k, _ in out], [(1, 12, "ORGANIZATION"), (12, len(text), "LOCATION")])

    def test_short_organisations_need_high_confidence(self):
        text = "技术偏差表由华为提供，C轮"
        spans = [(0, 2, "ORGANIZATION", 0.53), (6, 8, "ORGANIZATION", 0.97), (11, 12, "ORGANIZATION", 0.99)]
        out = ernie_ner.postprocess(text, spans)
        self.assertEqual([text[s:e] for s, e, _, _ in out], ["华为"])

    def test_unsure_spans_drop_unless_organisation_has_suffix(self):
        text = "左江花山岩画由某某产业园运营中心拱宸桥"
        spans = [(0, 3, "PERSON", 0.52), (7, 16, "ORGANIZATION", 0.4), (16, 19, "ORGANIZATION", 0.33)]
        out = ernie_ner.postprocess(text, spans)
        self.assertEqual([text[s:e] for s, e, _, _ in out], ["某某产业园运营中心"])

    def test_short_organisation_is_judged_on_its_document_average(self):
        texts = ["长城脚下", "长城", "长城"]
        raw = [[(0, 2, "ORGANIZATION", 0.88)], [(0, 2, "ORGANIZATION", 0.5)], [(0, 2, "ORGANIZATION", 0.47)]]
        votes = ernie_ner.short_org_votes(texts, raw)
        self.assertEqual(ernie_ner.postprocess(texts[0], raw[0], votes), [])
        self.assertEqual(len(ernie_ner.postprocess(texts[0], raw[0])), 1)

    def test_nation_prefix_joins_organisation(self):
        text = "受中国证监会监管"
        out = ernie_ner.postprocess(text, [(2, 6, "ORGANIZATION", 0.55)])
        self.assertEqual([text[s:e] for s, e, _, _ in out], ["中国证监会"])

    def test_model_view_marks_table_cells_without_moving_offsets(self):
        text = "终审。\n干与同\t32301202\t三星堆\n李\n四光"
        view = ernie_ner.model_view(text)
        self.assertEqual(len(view), len(text))
        self.assertEqual(view, "终审。。干与同，32301202，三星堆。李\n四光")
        self.assertEqual(ernie_ner.model_view("李\n四光"), "李\n四光")

    def test_layout_view_marks_every_break_without_moving_offsets(self):
        text = "大成DENTONS\n7\t干与同\t32301202"
        view = ernie_ner.layout_view(text)
        self.assertEqual(len(view), len(text))
        self.assertEqual(view, "大成DENTONS¶7|干与同|32301202")

    def test_two_char_name_in_table_cell_gets_its_last_char(self):
        text = "陈子约\t32410052\n张三说，好"
        out = ernie_ner.postprocess(text, [(0, 2, "PERSON", 0.98), (13, 15, "PERSON", 0.98)])
        self.assertEqual([text[s:e] for s, e, _, _ in out], ["陈子约", "张三"])

    def test_markup_punctuation_and_single_char_address_are_dropped(self):
        text = "庆td。文三路90号"
        spans = [(0, 1, "ADDRESS", 0.99), (1, 3, "ORGANIZATION", 0.99), (3, 4, "LOCATION", 0.99), (4, len(text), "ADDRESS", 0.99)]
        out = ernie_ner.postprocess(text, spans)
        self.assertEqual([text[s:e] for s, e, _, _ in out], ["文三路90号"])

    def test_wrapped_address_pieces_join(self):
        text = "地址：文三路\n90号东部软件园"
        spans = [(3, 6, "ADDRESS", 0.9), (7, 16, "ADDRESS", 0.8)]
        out = ernie_ner.postprocess(text, spans)
        self.assertEqual([(text[s:e], k) for s, e, k, _ in out], [("文三路\n90号东部软件园", "LOCATION")])

    def test_address_pieces_with_a_word_between_stay_apart(self):
        text = "文三路和90号"
        spans = [(0, 3, "ADDRESS", 0.9), (4, 7, "ADDRESS", 0.9)]
        out = ernie_ner.postprocess(text, spans)
        self.assertEqual([text[s:e] for s, e, _, _ in out], ["文三路", "90号"])

    def test_wrapped_name_stays_whole_and_name_list_splits(self):
        text = "联系人李\n四光；名单：张三丰\n王小明"
        out = ernie_ner.postprocess(text, [(3, 7, "PERSON", 0.9), (11, 18, "PERSON", 0.9)])
        self.assertEqual([text[s:e] for s, e, _, _ in out], ["李\n四光", "张三丰", "王小明"])


class BackendSwitchTest(unittest.TestCase):
    def setUp(self):
        self._path = mock.patch.object(parse_settings, "settings_path", return_value=parse_settings._MEMORY)
        self._path.start()
        parse_settings._memory_settings.clear()

    def tearDown(self):
        parse_settings._memory_settings.clear()
        self._path.stop()

    def test_ernie_is_the_fixed_recognizer(self):
        parse_settings.save_settings({"ner_engine": "raner"})
        with mock.patch.dict("os.environ", {"SZZZ_NER_BACKEND": "", "SZZZ_NER": ""}):
            self.assertEqual(parse_settings.load_settings().ner_engine, "ernie")
        token_model = tempfile.mkdtemp()  # no span.json: a token-classification checkpoint
        with mock.patch.dict("os.environ", {"SZZZ_NER_BACKEND": "", "SZZZ_NER": "", "SZZZ_ERNIE_NER_MODEL": token_model}):
            self.assertEqual(pipeline.configured_ner_backend(), "ernie")
            fake = object()
            with mock.patch.object(ernie_ner.ErnieNERRecognizer, "_load", return_value=(fake, fake, "cpu")):
                ernie_ner.ErnieNERRecognizer._loaded.clear()
                recognizer = pipeline.ConfiguredNERRecognizer(enable_raner=True)
                ernie_ner.ErnieNERRecognizer._loaded.clear()
            self.assertIsInstance(recognizer.recognizer, ernie_ner.ErnieNERRecognizer)
            self.assertEqual(recognizer.supported_types(), {"PERSON", "ORGANIZATION", "LOCATION"})

    def test_pure_model_mode_keeps_model_entities_and_number_rules_only(self):
        from app.recognition.redactor import detect_entities, finalize_entities

        text = "甲方：北京示范科技有限公司，联系人张三，电话13800138000。"
        model = [EntityItem("", "张三", "", "PERSON", ernie_ner.RAW_SOURCE, 0.9, 19, 21)]
        with mock.patch.dict("os.environ", {"SZZZ_NER_BACKEND": "ernie-raw", "SZZZ_NER": ""}):
            self.assertEqual(pipeline.configured_ner_backend(), "ernie-raw")
            final = finalize_entities(detect_entities(text) + model, text=text)
        found = {(item.entity_type, item.original_text, item.source) for item in final}
        self.assertIn(("PERSON", "张三", ernie_ner.RAW_SOURCE), found)
        self.assertIn("PHONE", {kind for kind, _, _ in found})
        self.assertNotIn("ORGANIZATION", {kind for kind, _, _ in found})

    def test_raw_spans_mask_addresses_not_place_names(self):
        text = "杭州 文三路90号 张三\n"
        spans = [
            (0, 2, "LOCATION", 0.9),
            (3, 9, "ADDRESS", 0.9),
            (9, 12, "PERSON", 0.9),
            (12, 13, "ORGANIZATION", 0.6),
            (3, 4, "ADDRESS", 0.99),
        ]
        self.assertEqual(ernie_ner.raw_spans(text, spans), [(3, 9, "LOCATION", 0.9), (10, 12, "PERSON", 0.9)])

    def test_ernie_output_gets_trusted_model_priority(self):
        item = EntityItem("", "北京示范科技有限公司", "", "ORGANIZATION", "ernie-ner", 0.9, 0, 10)
        raner = EntityItem("", "北京示范科技有限公司", "", "ORGANIZATION", "modelscope-raner", 0.9, 0, 10)
        self.assertEqual(_source_priority(item), _source_priority(raner))


if __name__ == "__main__":
    unittest.main()
