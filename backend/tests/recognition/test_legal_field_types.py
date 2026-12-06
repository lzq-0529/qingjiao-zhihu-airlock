from __future__ import annotations

import unittest

from app.recognition.rules.any_rules import catalog_payload
from app.domain.models import RedactionMap
from app.recognition.redactor import detect_entities, normalize_entity_types, redact_text
from app.domain.restorer import restore_text

def originals(text: str, entity_type: str) -> list[str]:
    return [
        item.original_text
        for item in detect_entities(text)
        if item.entity_type == entity_type
    ]


class LegalFieldTypesTest(unittest.TestCase):
    def test_detects_lawyer_license_numbers_without_confusing_other_credentials(self):
        positives = [
            "律师执业证号：11101202410001238",
            "兼职律师执业证编号：13101201821000002",
            "公职律师工作证号：13101202160001235",
            "执业证号：１１１０１２０２４１０００１２３８",
        ]
        for text in positives:
            with self.subTest(text=text):
                self.assertEqual(len(originals(text, "LAWYER_LICENSE_NUMBER")), 1)

        negatives = [
            "律师事务所许可证号：21101201010000001",
            "法律职业资格证号：A20191234567890",
            "身份证号：110101199001011234",
        ]
        for text in negatives:
            with self.subTest(text=text):
                self.assertEqual(originals(text, "LAWYER_LICENSE_NUMBER"), [])

    def test_detects_policy_document_numbers_separately_from_case_numbers(self):
        positives = {
            "依据国发〔2025〕11号执行": "国发〔2025〕11号",
            "本通知依据国办发〔2025〕1号执行": "国办发〔2025〕1号",
            "见人社部发〔2024〕75号": "人社部发〔2024〕75号",
            "文号：京政办发[2024]19号": "京政办发[2024]19号",
            "依据司法部令第143号办理": "司法部令第143号",
            "财政部 税务总局公告2023年第43号": "财政部 税务总局公告2023年第43号",
        }
        for text, expected in positives.items():
            with self.subTest(text=text):
                self.assertIn(expected, originals(text, "POLICY_DOCUMENT_NUMBER"))

        case = "案号（2024）京0101民初123号"
        self.assertEqual(originals(case, "POLICY_DOCUMENT_NUMBER"), [])
        self.assertIn("（2024）京0101民初123号", originals(case, "CASE_NUMBER"))

    def test_other_number_is_label_bound_and_specific_identifiers_win(self):
        positives = {
            "合同编号：HT-2024-001": "HT-2024-001",
            "招标编号：TC249A01B": "TC249A01B",
            "工单号：WO_20250915_0042": "WO_20250915_0042",
            "档案号：沪司档-2023-0186": "沪司档-2023-0186",
        }
        for text, expected in positives.items():
            with self.subTest(text=text):
                self.assertIn(expected, originals(text, "OTHER_NUMBER"))

        self.assertEqual(
            originals("统一社会信用代码：91110108772551611J", "OTHER_NUMBER"),
            [],
        )
        self.assertEqual(
            originals("银行账号：6222026006705354217", "OTHER_NUMBER"),
            [],
        )

    def test_time_is_a_separate_type_and_rejects_ratios(self):
        positives = {
            "开庭时间：09:30": "09:30",
            "会议于下午3:20开始": "下午3:20",
            "审理时间为9:00—11:30": "9:00—11:30",
            "系统记录时间23:59:59": "23:59:59",
        }
        for text, expected in positives.items():
            with self.subTest(text=text):
                self.assertIn(expected, originals(text, "TIME"))
                self.assertNotIn(expected, originals(text, "DATE"))

        for text in ("按1:2比例分配", "比分为9:30", "版本12:34:56"):
            with self.subTest(text=text):
                self.assertEqual(originals(text, "TIME"), [])

    def test_detects_structured_project_file_title_and_legal_fields(self):
        cases = [
            ("项目名称：中国移动（宁夏中卫）数据中心", "PROJECT_NAME", "中国移动（宁夏中卫）数据中心"),
            ("招标项目名称：智慧法院建设项目", "PROJECT_NAME", "智慧法院建设项目"),
            ("附件：劳动合同.pdf", "FILE_NAME", "劳动合同.pdf"),
            ("文件名：“民事起诉状.docx”", "FILE_NAME", "民事起诉状.docx"),
            ("称谓：女士", "JOB_TITLE", "女士"),
            ("张三先生已签收", "JOB_TITLE", "先生"),
            ("职务：高级合伙人", "JOB_TITLE", "高级合伙人"),
            ("李四担任项目经理", "JOB_TITLE", "项目经理"),
            ("依据《中华人民共和国民法典》处理", "LEGAL_REGULATION", "《中华人民共和国民法典》"),
            ("适用《公司法》及相关司法解释", "LEGAL_REGULATION", "《公司法》"),
            (
                "按照《政府采购货物和服务招标投标管理办法》审查",
                "LEGAL_REGULATION",
                "《政府采购货物和服务招标投标管理办法》",
            ),
        ]
        for text, entity_type, expected in cases:
            with self.subTest(text=text, entity_type=entity_type):
                self.assertIn(expected, originals(text, entity_type))

        self.assertEqual(
            originals("依据《员工考勤管理办法》处理", "LEGAL_REGULATION"),
            [],
        )
        self.assertEqual(
            originals("出具《审查意见书》", "LEGAL_REGULATION"),
            [],
        )
        self.assertEqual(
            originals("项目名称：\n合同金额：\n验收金额：", "PROJECT_NAME"),
            [],
        )
        # Local gov notices / opinions, including OCR Latin noise inside the title.
        self.assertIn(
            "《昆明市人民政府办公厅关于推进政府购买服务的实施意见》",
            originals(
                "依据《昆明市人民政府办公厅关于推进政府购买服务的实施意见》办理",
                "LEGAL_REGULATION",
            ),
        )
        self.assertTrue(
            any(
                "行政机关法律顾问制度实施办法的通知" in item.replace("\n", "").replace("/", "").replace("L", "")
                for item in originals(
                    "依据《昆/L/明市人民政府关于印发昆明市行政机关法律顾问制度实施办法的通知》办理",
                    "LEGAL_REGULATION",
                )
            )
        )
        # OCR often wraps inside the book-title marks.
        wrapped = "按照《中华人民共和国政府采购\n法实施条例》、《政府采购非招标采购方式管理\n办法》审查"
        wrapped_hits = originals(wrapped, "LEGAL_REGULATION")
        self.assertTrue(any("政府采购法实施条例" in item.replace("\n", "") for item in wrapped_hits))
        self.assertTrue(any("非招标采购方式管理" in item.replace("\n", "") for item in wrapped_hits))
        # OCR may also swap 《》 for look-alike brackets.
        lookalike = "依据〈中华人民共和国政府采购法〉和<<政府采购框架协议采购方式管理暂行办法>>办理"
        lookalike_hits = originals(lookalike, "LEGAL_REGULATION")
        self.assertEqual(len(lookalike_hits), 2)
        self.assertEqual(
            originals("访问https://example.cn/files/judgment.pdf", "FILE_NAME"),
            [],
        )

    def test_project_name_stops_before_the_next_inline_field(self):
        text = "项目名称：智慧法院建设项目，项目编号：P-2026-01，项目地点：北京市朝阳区。"
        self.assertEqual(originals(text, "PROJECT_NAME"), ["智慧法院建设项目"])

    def test_declared_organization_aliases_get_distinct_reversible_tokens(self):
        text = "北京星河科技有限公司（以下简称“星河科技”）与星河科技签约。"
        items = detect_entities(text)
        self.assertIn(
            "北京星河科技有限公司",
            [item.original_text for item in items if item.entity_type == "ORGANIZATION"],
        )
        self.assertEqual(
            [item.original_text for item in items if item.entity_type == "ORGANIZATION_ABBR"],
            ["星河科技", "星河科技"],
        )

        redacted, redaction_map = redact_text(
            text,
            entity_types=["ORGANIZATION", "ORGANIZATION_ABBR"],
        )
        organization_items = [
            item
            for item in redaction_map.items
            if item.entity_type in {"ORGANIZATION", "ORGANIZATION_ABBR"}
        ]
        tokens_by_original = {
            item.original_text: item.redacted_text for item in organization_items
        }
        self.assertEqual(tokens_by_original["北京星河科技有限公司"], "{{机构_0001}}")
        self.assertEqual(tokens_by_original["星河科技"], "{{机构_0002}}")
        self.assertEqual(redacted.count("{{机构_0001}}"), 1)
        self.assertEqual(redacted.count("{{机构_0002}}"), 2)
        self.assertEqual(restore_text(redacted, redaction_map), text)

    def test_legacy_organization_selection_still_includes_declared_aliases(self):
        text = "北京星河科技有限公司（以下简称“星河科技”）签约。"
        redacted, redaction_map = redact_text(text, entity_types=["ORGANIZATION"])
        self.assertNotIn("北京星河科技有限公司", redacted)
        self.assertNotIn("星河科技", redacted)
        self.assertIn(
            "ORGANIZATION_ABBR",
            {item.entity_type for item in redaction_map.items},
        )

    def test_catalog_exposes_benchmark_groups_and_address(self):
        types = {item["id"]: item for item in catalog_payload()["types"]}
        expected_groups = {
            "LAWYER_LICENSE_NUMBER": "number",
            "POLICY_DOCUMENT_NUMBER": "number",
            "OTHER_NUMBER": "number",
            "ORGANIZATION_ABBR": "proper_noun",
            "PROJECT_NAME": "proper_noun",
            "JOB_TITLE": "proper_noun",
            "FILE_NAME": "proper_noun",
            "LEGAL_REGULATION": "proper_noun",
            "LOCATION": "geo_time",
            "TIME": "geo_time",
        }
        for entity_type, group in expected_groups.items():
            with self.subTest(entity_type=entity_type):
                self.assertEqual(types[entity_type]["group"], group)
        self.assertNotIn("HONORIFIC", types)

    def test_honorifics_and_job_titles_are_one_type(self):
        text = "职务：律师。王五律师出庭。张三先生到场。"
        redacted, redaction_map = redact_text(text, entity_types=normalize_entity_types(["HONORIFIC"]))
        titles = [item for item in redaction_map.items if item.original_text in {"律师", "先生"}]
        self.assertTrue(titles)
        self.assertEqual({item.entity_type for item in titles}, {"JOB_TITLE"})
        self.assertEqual(len({item.redacted_text for item in titles if item.original_text == "律师"}), 1)
        self.assertEqual(restore_text(redacted, redaction_map), text)

    def test_older_maps_with_honorifics_load_as_job_titles(self):
        legacy = RedactionMap.from_dict({"source_file": "a.txt", "items": [{
            "id": "HONORIFIC_0001", "original_text": "先生", "redacted_text": "{{称谓_0001}}",
            "entity_type": "HONORIFIC", "source": "honorific", "confidence": 0.92, "start": 2, "end": 4,
        }]})
        self.assertEqual(legacy.items[0].entity_type, "JOB_TITLE")
        self.assertEqual(legacy.items[0].redacted_text, "{{称谓_0001}}")

    def test_new_types_redact_and_restore_exactly(self):
        text = (
            "律师执业证号11101202410001238；"
            "文号国发〔2025〕11号；"
            "项目名称：智慧法院建设项目；"
            "职务：高级合伙人；"
            "依据《中华人民共和国民法典》；"
            "开庭时间09:30。"
        )
        selected = [
            "LAWYER_LICENSE_NUMBER",
            "POLICY_DOCUMENT_NUMBER",
            "PROJECT_NAME",
            "JOB_TITLE",
            "LEGAL_REGULATION",
            "TIME",
        ]
        redacted, redaction_map = redact_text(text, entity_types=selected)
        self.assertNotEqual(redacted, text)
        self.assertEqual({item.entity_type for item in redaction_map.items}, set(selected))
        self.assertEqual(restore_text(redacted, redaction_map), text)


if __name__ == "__main__":
    unittest.main()
