"""Gaps found by running the pipeline over real contracts, certificates and product
brochures (eval/pdf-study). Values below are synthetic look-alikes of those cases."""

import re
import time
import unittest

from app.domain.models import EntityItem
from app.recognition.redactor import _EN_BRAND_ORG_PATTERN, detect_entities, redact_text_with_items

LOCATION_TYPES = ["PERSON", "ORGANIZATION", "LOCATION", "PHONE"]


def model_location(text: str, value: str, occurrence: int = 0, confidence: float = 0.7) -> EntityItem:
    start = -1
    for _ in range(occurrence + 1):
        start = text.index(value, start + 1)
    return EntityItem(
        id="",
        original_text=value,
        redacted_text="",
        entity_type="LOCATION",
        source="modelscope-raner",
        confidence=confidence,
        start=start,
        end=start + len(value),
    )


def originals(items, entity_type):
    return [item.original_text for item in items if item.entity_type == entity_type]


class ModelLocationTest(unittest.TestCase):
    def test_model_address_fragments_are_joined_with_their_floor(self):
        text = "示范律所\n万象·示范双塔-北塔5楼\n电话：0871-60000000"
        fragments = [
            model_location(text, "万象·", confidence=0.06),
            model_location(text, "示范双塔"),
            model_location(text, "北塔"),
        ]
        _, redaction_map = redact_text_with_items(text, detect_entities(text) + fragments, entity_types=LOCATION_TYPES)
        self.assertEqual(originals(redaction_map.items, "LOCATION"), ["万象·示范双塔-北塔5楼"])

    def test_bare_region_from_model_is_not_redacted(self):
        text = "云南省昆明市西山区\nXishan District,"
        fragments = [
            model_location(text, "云南省"),
            model_location(text, "昆明市"),
            model_location(text, "西山区"),
        ]
        _, redaction_map = redact_text_with_items(text, detect_entities(text) + fragments, entity_types=LOCATION_TYPES)
        self.assertEqual(originals(redaction_map.items, "LOCATION"), [])

    def test_markdown_bold_is_not_part_of_the_span(self):
        text = "**北京示范财富中心**\n北京朝阳区示范南路8号示范大厦12层"
        start = text.index("北京示范财富中心")
        fragment = EntityItem("", "北京示范财富中心**", "", "LOCATION", "modelscope-raner", 0.8, start, start + len("北京示范财富中心**"))
        _, redaction_map = redact_text_with_items(text, detect_entities(text) + [fragment], entity_types=LOCATION_TYPES)
        self.assertIn("北京示范财富中心", originals(redaction_map.items, "LOCATION"))
        self.assertFalse(any("*" in item.original_text for item in redaction_map.items))

    def test_model_location_outside_governing_law_clause_survives(self):
        text = "项目现场：浦东新区示范石桥路88号示范集团大厦1606室。"
        fragments = [model_location(text, "浦东新区"), model_location(text, "示范石桥路88号"), model_location(text, "示范集团大厦1606室")]
        _, redaction_map = redact_text_with_items(text, detect_entities(text) + fragments, entity_types=LOCATION_TYPES)
        self.assertIn("浦东新区示范石桥路88号示范集团大厦1606室", originals(redaction_map.items, "LOCATION"))


class PackedModelCallTest(unittest.TestCase):
    """Short blocks share one model call; offsets map back and never cross a block."""

    def recognizer(self, joined_calls):
        from app.recognition.ner.pipeline import ModelScopeRaNERRecognizer

        def fake_pipeline(chunk):
            joined_calls.append(chunk)
            output = []
            # The last pattern mimics a model span that runs across a block boundary.
            for pattern, kind in (("张三", "PER"), ("北京示例科技有限公司", "ORG"), (r"李四\s+王五", "PER")):
                match = re.search(pattern, chunk)
                if match:
                    output.append({"type": kind, "start": match.start(), "end": match.end(), "prob": 0.9})
            return {"output": output}

        recognizer = object.__new__(ModelScopeRaNERRecognizer)
        recognizer.threshold = 0.05
        recognizer.max_chunk_size = 60
        recognizer.pipeline = fake_pipeline
        return recognizer

    def test_short_paragraphs_share_calls_and_keep_source_offsets(self):
        paragraphs = ["第一条 甲方联系人张三。", "第二条 乙方为北京示例科技有限公司。", "第三条 签字：李四", "王五负责验收。"]
        text = "\n\n".join(paragraphs) + "\n\n" + "其他约定。" * 12
        calls = []
        items = self.recognizer(calls).detect(text)
        self.assertLess(len(calls), 5)
        found = {(item.original_text, text[item.start:item.end]) for item in items}
        self.assertIn(("张三", "张三"), found)
        self.assertIn(("北京示例科技有限公司", "北京示例科技有限公司"), found)
        self.assertIn(("李四", "李四"), found)
        self.assertIn(("王五", "王五"), found)
        self.assertFalse(any("\n" in item.original_text for item in items))


class ModelOrganizationNoiseTest(unittest.TestCase):
    def test_department_and_index_prefix_from_model_are_dropped(self):
        text = "报销需人事部审批；挂钩上证50、沪深300；甲方为北京示范私募基金管理有限公司。"

        def model_org(value):
            start = text.index(value)
            return EntityItem("", value, "", "ORGANIZATION", "modelscope-raner", 0.8, start, start + len(value))

        fragments = [model_org("人事部"), model_org("上证"), model_org("沪深"), model_org("北京示范私募基金管理有限公司")]
        _, redaction_map = redact_text_with_items(text, detect_entities(text) + fragments, entity_types=LOCATION_TYPES)
        self.assertEqual(originals(redaction_map.items, "ORGANIZATION"), ["北京示范私募基金管理有限公司"])

    def test_generic_word_and_noisy_department_are_dropped_and_not_repeated(self):
        text = "投资范围：固收类投资。\n- n固定收益部负责投资决策，投资经理另行通知。"

        def model_org(value):
            start = text.index(value)
            return EntityItem("", value, "", "ORGANIZATION", "modelscope-raner", 0.8, start, start + len(value))

        fragments = [model_org("投资"), model_org("- n固定收益部")]
        _, redaction_map = redact_text_with_items(text, detect_entities(text) + fragments, entity_types=LOCATION_TYPES)
        self.assertEqual(originals(redaction_map.items, "ORGANIZATION"), [])

    def test_app_names_and_generic_units_are_dropped(self):
        text = "加微信联系；勘察队与参观团到场；租赁办公室对接欧盟客户；集团公司委员会审议；示范集团出资。"

        def model_org(value):
            start = text.index(value)
            return EntityItem("", value, "", "ORGANIZATION", "modelscope-raner", 0.8, start, start + len(value))

        values = ["微信", "勘察队", "参观团", "租赁办公室", "欧盟", "集团公司", "委员会", "示范集团"]
        fragments = [model_org(value) for value in values]
        _, redaction_map = redact_text_with_items(text, detect_entities(text) + fragments, entity_types=LOCATION_TYPES)
        self.assertEqual(originals(redaction_map.items, "ORGANIZATION"), ["示范集团"])

    def test_branch_center_with_place_survives_but_bare_center_does_not(self):
        text = "联系上海财富中心或风控中心。"

        def model_org(value):
            start = text.index(value)
            return EntityItem("", value, "", "ORGANIZATION", "modelscope-raner", 0.8, start, start + len(value))

        _, redaction_map = redact_text_with_items(
            text, detect_entities(text) + [model_org("上海财富中心"), model_org("风控中心")], entity_types=LOCATION_TYPES
        )
        self.assertEqual(originals(redaction_map.items, "ORGANIZATION"), ["上海财富中心"])


class LetterheadEnglishOrganizationTest(unittest.TestCase):
    def orgs(self, text):
        return originals(detect_entities(text, entity_types=["ORGANIZATION"]), "ORGANIZATION")

    def test_firm_trust_group_and_company_suffixes(self):
        text = (
            "示范律所\nACME LAW FIRM\n示范信托 ORION TRUST\n"
            "签署：Nimbus Group、Shanghai Fenghe Law Offices,LLP\n"
            "HUAXIA MEASURING & TOOLS GROUP COMPANY"
        )
        orgs = self.orgs(text)
        for name in (
            "ACME LAW FIRM",
            "ORION TRUST",
            "Nimbus Group",
            "Shanghai Fenghe Law Offices,LLP",
            "HUAXIA MEASURING & TOOLS GROUP COMPANY",
        ):
            self.assertIn(name, orgs)

    def test_ocr_glued_all_caps_suffix(self):
        orgs = self.orgs("页眉：ACMELAW FIRM　ORIONTRUST")
        self.assertIn("ACMELAW FIRM", orgs)
        self.assertIn("ORIONTRUST", orgs)

    def test_code_identifiers_and_generic_phrases_are_not_names(self):
        text = "使用 sync.WaitGroup 等待；见 Preferred Law Firm 名单；the Company shall; The Bank agrees."
        self.assertEqual(self.orgs(text), [])

    def test_long_capitalized_runs_do_not_backtrack(self):
        text = "ABCDEFGHIJ KLMNOP " * 3000 + "\n" + "QWERTYUIOPASDFGHJKL" * 500 + "\n" + "Alpha Beta " * 3000
        started = time.perf_counter()
        self.assertEqual(list(_EN_BRAND_ORG_PATTERN.finditer(text)), [])
        self.assertLess(time.perf_counter() - started, 1.0)


class AddressChainTest(unittest.TestCase):
    def test_contact_block_address_without_trigger_word(self):
        text = "北京朝阳区示范南路8号示范大厦12层服务电话：59900000"
        self.assertEqual(originals(detect_entities(text), "LOCATION"), ["北京朝阳区示范南路8号示范大厦12层"])

    def test_address_with_annex_number_building_and_room(self):
        text = "成都市武侯区示范南路四段18号附1号示范国际2栋1201号\n服务电话：83300000"
        self.assertEqual(
            originals(detect_entities(text), "LOCATION"),
            ["成都市武侯区示范南路四段18号附1号示范国际2栋1201号"],
        )

    def test_region_mention_without_road_and_number_is_not_address(self):
        self.assertEqual(originals(detect_entities("甲方办公室位于上海市，乙方在重庆。"), "LOCATION"), [])


class RuleGapTest(unittest.TestCase):
    def test_chinese_numeral_dates(self):
        text = "某某，女，一九九七年十月十二日生，二〇一九年九月至二〇二二年七月在校学习。"
        self.assertEqual(
            originals(detect_entities(text, entity_types=["DATE"]), "DATE"),
            ["一九九七年十月十二日", "二〇一九年九月", "二〇二二年七月"],
        )

    def test_numeric_dates_must_be_valid_calendar_dates(self):
        text = "签订于2024-01-05，续签2019/2/28，到期2020.12.31，注32004-12-01；零件号0245-91-45、1632-02-10、0122-06-00。"
        self.assertEqual(
            originals(detect_entities(text, entity_types=["DATE"]), "DATE"),
            ["2024-01-05", "2019/2/28", "2020.12.31", "2004-12-01"],
        )

    def test_landline_with_country_code_and_hotline(self):
        text = "电话：0871-60000000\nTel: 86871-60000000\n客服热线：40012-34567"
        phones = originals(detect_entities(text, entity_types=["PHONE"]), "PHONE")
        self.assertIn("86871-60000000", phones)
        self.assertIn("40012-34567", phones)

    def test_money_after_full_width_colon_and_wan_yi(self):
        text = "律师服务费人民币叁万元整（¥：30000.00），受托资产规模2.62万亿元。"
        money = originals(detect_entities(text, entity_types=["MONEY"]), "MONEY")
        self.assertTrue(any("30000.00" in value for value in money))
        self.assertIn("2.62万亿元", money)

    def test_policy_number_with_round_brackets(self):
        text = "依据（昆政发\n(2016)11号)、（昆政办（2016）34号）等法规"
        numbers = originals(detect_entities(text, entity_types=["POLICY_DOCUMENT_NUMBER"]), "POLICY_DOCUMENT_NUMBER")
        self.assertIn("昆政发\n(2016)11号", numbers)
        self.assertIn("昆政办（2016）34号", numbers)

    def test_generic_firm_reference_is_not_organization(self):
        text = "乙方指派律师的工作不包括甲方委托事务所派生的仲裁事务，也可转委托其他律师事务所律师处理。"
        orgs = originals(detect_entities(text, entity_types=["ORGANIZATION"]), "ORGANIZATION")
        self.assertEqual(orgs, [])


if __name__ == "__main__":
    unittest.main()
