import unittest
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from app.formats.docx.docx_io import (
    detect_docx_empty_field_hints,
    export_redacted_docx,
    extract_docx_markdown,
    extract_docx_redaction_text,
    extract_docx_text,
    highlight_docx,
    redact_docx,
    restore_docx,
)
from app.domain.models import EntityItem, RedactionMap
from app.formats.xlsx.xlsx_io import (
    export_redacted_xlsx,
    extract_xlsx_markdown,
    extract_xlsx_preview_html,
    extract_xlsx_redaction_text,
    extract_xlsx_text,
    extract_xlsx_workbook,
    redact_xlsx,
    restore_xlsx,
)
from app.formats.office.office_convert import convert_to_pdf, find_soffice
from app.domain.lexicon import LocalLexicon
from app.recognition.redactor import detect_entities, redact_text
from app.domain.restorer import restore_text
from app.services.batch import BatchOptions, _build_shared_mapping_items, run_batch_process


class TextRedactionTest(unittest.TestCase):
    def test_detects_basic_regex_entities(self):
        text = (
            "张三手机号13800138000，邮箱test@example.com，"
            "身份证号110101199001011234，案号（2024）京0101民初123号。"
        )

        entity_types = {item.entity_type for item in detect_entities(text)}

        self.assertIn("PHONE", entity_types)
        self.assertIn("EMAIL", entity_types)
        self.assertIn("ID_CARD", entity_types)
        self.assertIn("CASE_NUMBER", entity_types)

    def test_redacts_and_restores_text(self):
        text = "联系人：李四，电话13800138000，金额人民币12,000.50元，日期2026年5月1日。"

        redacted_text, redaction_map = redact_text(text)
        restored_text = restore_text(redacted_text, redaction_map)

        self.assertNotIn("13800138000", redacted_text)
        self.assertIn("{{电话_0001}}", redacted_text)
        self.assertEqual(text, restored_text)

    def test_contract_review_profile_redacts_parties_but_keeps_review_clues(self):
        text = (
            "管理人：兴证证券资产管理有限公司\n"
            "托管人：恒丰银行股份有限公司\n"
            "登记结算机构：中国证券登记结算有限责任公司\n"
            "监管机构：中国证监会\n"
            "指导意见由中国人民银行、国家外汇管理局联合印发。\n"
            "本条所称国务院金融监管部门规定的其他职责。\n"
            "估值采用中证指数有限公司和中债金融估值中心有限公司价格。\n"
            "税务规则依据财政部和国家税务总局文件。\n"
            "争议提交上海国际经济贸易仲裁委员会仲裁。\n"
            "合同金额人民币12,000.50元，签署日期2026年5月1日，电话13800138000。"
        )

        redacted_text, redaction_map = redact_text(text, profile="contract_review")
        entity_types = {item.entity_type for item in redaction_map.items}

        self.assertNotIn("兴证证券资产管理有限公司", redacted_text)
        self.assertNotIn("恒丰银行股份有限公司", redacted_text)
        self.assertIn("中国证券登记结算有限责任公司", redacted_text)
        self.assertIn("中国证监会", redacted_text)
        self.assertIn("中国人民银行", redacted_text)
        self.assertIn("国家外汇管理局", redacted_text)
        self.assertIn("国务院金融监管部门", redacted_text)
        self.assertIn("中证指数有限公司", redacted_text)
        self.assertIn("中债金融估值中心有限公司", redacted_text)
        self.assertIn("财政部", redacted_text)
        self.assertIn("国家税务总局", redacted_text)
        self.assertIn("上海国际经济贸易仲裁委员会", redacted_text)
        self.assertIn("人民币12,000.50元", redacted_text)
        self.assertIn("2026年5月1日", redacted_text)
        self.assertNotIn("13800138000", redacted_text)
        self.assertIn("ORGANIZATION", entity_types)
        self.assertIn("PHONE", entity_types)
        self.assertNotIn("MONEY", entity_types)
        self.assertNotIn("DATE", entity_types)

    def test_org_suffix_match_drops_the_clause_before_it(self):
        cases = {
            "本项目建议由北京市海淀区招标评审委员会审核。": "北京市海淀区招标评审委员会",
            "报告提及联合国教科文组织世界遗产委员会的决议。": "联合国教科文组织世界遗产委员会",
            "上海自由贸易试验区管理委员会发布通知。": "上海自由贸易试验区管理委员会",
            "联合国儿童基金会发布报告。": "联合国儿童基金会",
        }
        for text, expected in cases.items():
            orgs = [item.original_text for item in detect_entities(text) if item.entity_type == "ORGANIZATION"]
            self.assertEqual(orgs, [expected], text)

    def test_bare_trade_name_of_a_named_firm_is_masked_apart_from_prose(self):
        text = "大成DENTONS\n乙方：北京大成（昆明）律师事务所\n本所集思广益，大成若缺。"

        redacted_text, redaction_map = redact_text(text)

        self.assertTrue(redacted_text.startswith("{{"), redacted_text)
        self.assertIn("大成若缺", redacted_text)
        self.assertEqual(restore_text(redacted_text, redaction_map), text)

    def test_definition_prefix_before_wrapped_org_is_preserved(self):
        text = "本合同所称托管人，指【恒丰银行股份有限公司】。"

        redacted_text, redaction_map = redact_text(text)

        self.assertIn("指", redacted_text)
        self.assertIn("指【{{机构_0001}}】", redacted_text)
        self.assertNotIn("{{机构_0001}}】", redacted_text.replace("指【{{机构_0001}}】", ""))
        self.assertEqual(
            [
                item.original_text
                for item in redaction_map.items
                if item.entity_type == "ORGANIZATION"
            ],
            ["恒丰银行股份有限公司"],
        )

    def test_same_original_uses_same_token(self):
        text = "电话13800138000，再次确认电话13800138000。"

        redacted_text, redaction_map = redact_text(text)

        self.assertEqual(redacted_text.count("{{电话_0001}}"), 2)
        self.assertEqual(len(redaction_map.items), 2)

    def test_distinct_alias_forms_sharing_a_token_restore_by_occurrence(self):
        text = "中信信托与信智协同"
        redaction_map = RedactionMap(
            source_file="alias.docx",
            items=[
                EntityItem("a", "中信信托", "{{机构_0014}}", "ORGANIZATION", "test", 1, 0, 4),
                EntityItem("b", "信智协同", "{{机构_0014}}", "ORGANIZATION", "test", 1, 5, 9),
            ]
        )

        self.assertEqual(
            restore_text("{{机构_0014}}与{{机构_0014}}", redaction_map),
            text,
        )

    def test_redacts_and_restores_docx(self):
        with TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir)
            source = tmp_path / "source.docx"
            redacted = tmp_path / "redacted.docx"
            restored = tmp_path / "restored.docx"
            _write_minimal_docx(source, "联系人张三，电话13800138000，邮箱test@example.com。")

            redaction_map = redact_docx(source, redacted)
            restore_docx(redacted, restored, redaction_map)

            self.assertIn("{{电话_0001}}", extract_docx_text(redacted))
            self.assertIn("{{邮箱_0001}}", extract_docx_text(redacted))
            self.assertEqual(extract_docx_text(source), extract_docx_text(restored))

    def test_redacts_and_restores_xlsx(self):
        with TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir)
            source = tmp_path / "source.xlsx"
            redacted = tmp_path / "redacted.xlsx"
            restored = tmp_path / "restored.xlsx"
            _write_minimal_xlsx(
                source,
                [["联系人", "电话", "邮箱"], ["张三", "13800138000", "test@example.com"]],
            )

            redaction_map = redact_xlsx(source, redacted)
            restore_xlsx(redacted, restored, redaction_map)

            redacted_text = extract_xlsx_text(redacted)
            self.assertIn("{{电话_0001}}", redacted_text)
            self.assertIn("{{邮箱_0001}}", redacted_text)
            self.assertNotIn("13800138000", redacted_text)
            self.assertEqual(extract_xlsx_text(source), extract_xlsx_text(restored))

    def test_exports_xlsx_by_current_mapping(self):
        with TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir)
            source = tmp_path / "source.xlsx"
            first_redacted = tmp_path / "first_redacted.xlsx"
            exported = tmp_path / "exported.xlsx"
            _write_minimal_xlsx(
                source,
                [["姓名", "电话"], ["张三", "13800138000"]],
            )

            redaction_map = redact_xlsx(source, first_redacted)
            export_redacted_xlsx(source, exported, redaction_map)

            exported_text = extract_xlsx_redaction_text(exported)
            self.assertIn("{{电话_0001}}", exported_text)
            self.assertNotIn("13800138000", exported_text)

    def test_exports_xlsx_applies_manual_unredacted_cell(self):
        with TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir)
            source = tmp_path / "source.xlsx"
            exported = tmp_path / "exported.xlsx"
            value = "中国平安财产保险股份有限公司湖北分公司"
            _write_minimal_xlsx(
                source,
                [["机构", "备注"], [value, "已盖章"]],
            )

            source_text = extract_xlsx_text(source)
            start = source_text.index(value)
            redaction_map = RedactionMap(
                source_file=str(source),
                items=[
                    EntityItem(
                        id="ORGANIZATION_MANUAL_1",
                        original_text=value,
                        redacted_text="{{机构_0001}}",
                        entity_type="ORGANIZATION",
                        source="manual",
                        confidence=1,
                        start=start,
                        end=start + len(value),
                        confirmed=True,
                    )
                ],
            )

            export_redacted_xlsx(source, exported, redaction_map)
            exported_text = extract_xlsx_redaction_text(exported)

            self.assertIn("{{机构_0001}}", exported_text)
            self.assertNotIn(value, exported_text)
            self.assertIn("已盖章", exported_text)

    @patch("app.formats.xlsx.xlsx_io.detect_entities", wraps=detect_entities)
    def test_xlsx_redaction_detects_by_cells_and_reuses_org_token(self, mock_detect):
        with TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir)
            source = tmp_path / "source.xlsx"
            redacted = tmp_path / "redacted.xlsx"
            org = "北京星河科技有限公司"
            _write_minimal_xlsx(
                source,
                [["甲方", "客户名称"], [org, org]],
            )

            redaction_map = redact_xlsx(source, redacted)

            self.assertLessEqual(mock_detect.call_count, 4)  # explicit headers skip redundant model passes
            org_tokens = {
                item.redacted_text
                for item in redaction_map.items
                if item.entity_type == "ORGANIZATION" and item.original_text == org
            }
            self.assertEqual(org_tokens, {"{{机构_0001}}"})

    def test_xlsx_keeps_empty_columns_aligned(self):
        with TemporaryDirectory() as tmp_dir:
            source = Path(tmp_dir) / "sparse.xlsx"
            _write_sparse_xlsx(source)

            text = extract_xlsx_redaction_text(source)
            first_row, second_row = [line for line in text.splitlines() if line][:2]

            self.assertEqual(first_row.split("\t"), ["姓名", "", "电话"])
            self.assertEqual(second_row.split("\t"), ["张三", "", "13800138000"])

    def test_extract_xlsx_markdown_preserves_table(self):
        with TemporaryDirectory() as tmp_dir:
            source = Path(tmp_dir) / "source.xlsx"
            _write_minimal_xlsx(source, [["字段", "值"], ["电话", "13800138000"]])

            markdown = extract_xlsx_markdown(source)

            self.assertIn("| 字段 | 值 |", markdown)
            self.assertIn("| 电话 | 13800138000 |", markdown)

    def test_xlsx_workbook_keeps_merges_styles_and_wrapped_cells(self):
        with TemporaryDirectory() as tmp_dir:
            source = Path(tmp_dir) / "styled.xlsx"
            _write_styled_registration_xlsx(source)

            workbook = extract_xlsx_workbook(source)
            sheet = workbook["sheets"][0]
            title = sheet["rows"][0]["cells"][0]
            group = next(cell for cell in sheet["rows"][2]["cells"] if cell["c"] == 4)
            wrapped = next(cell for cell in sheet["rows"][4]["cells"] if cell["c"] == 6)

            self.assertEqual(title["text"], "日常业务管理利冲登记表")
            self.assertEqual(title["colspan"], 7)
            self.assertEqual(title["rowspan"], 1)
            self.assertEqual(title["style"].get("background"), "#CCFFFF")
            self.assertTrue(title["style"].get("bold"))
            self.assertEqual(title["style"].get("textRotation"), 255)
            self.assertEqual(group["text"], "冲突案件情况")
            self.assertEqual(group["colspan"], 3)
            self.assertEqual(wrapped["text"], "典当纠纷案件\nM2025 HF0254")
            self.assertEqual(len(sheet["rows"][4]["cells"]), 7)

            text = extract_xlsx_redaction_text(source)
            self.assertIn("典当纠纷案件\nM2025 HF0254", text)

    def test_xlsx_workbook_uses_excel_theme_color_indices(self):
        from openpyxl import Workbook
        from openpyxl.styles import Color, Font, PatternFill

        with TemporaryDirectory() as tmp_dir:
            source = Path(tmp_dir) / "theme.xlsx"
            workbook = Workbook()
            sheet = workbook.active
            sheet["A1"] = "Header"
            sheet["A1"].font = Font(color=Color(theme=1))
            sheet["A1"].fill = PatternFill("solid", fgColor="FFFFFF00")
            sheet["A2"] = 0
            sheet["A2"].font = Font(color=Color(theme=1))
            sheet["B2"] = "Secondary colors"
            sheet["B2"].font = Font(color=Color(theme=3))
            sheet["B2"].fill = PatternFill("solid", fgColor=Color(theme=2))
            workbook.save(source)

            rows = extract_xlsx_workbook(source)["sheets"][0]["rows"]
            header = rows[0]["cells"][0]
            number, secondary = rows[1]["cells"]
            self.assertEqual(header["style"]["color"], "#000000")
            self.assertEqual(header["style"]["background"], "#FFFF00")
            self.assertEqual(number["text"], "0")
            self.assertEqual(number["style"]["color"], "#000000")
            self.assertEqual(secondary["style"]["color"], "#1F497D")
            self.assertEqual(secondary["style"]["background"], "#EEECE1")

    def test_xlsx_preview_html_keeps_merges_styles_and_wrapped_cells(self):
        with TemporaryDirectory() as tmp_dir:
            source = Path(tmp_dir) / "styled.xlsx"
            _write_styled_registration_xlsx(source)

            html = extract_xlsx_preview_html(source)

            self.assertIn("日常业务管理利冲登记表", html)
            self.assertIn('colspan="7"', html)
            self.assertIn("#CCFFFF", html)
            self.assertIn("冲突案件情况", html)
            self.assertIn("典当纠纷案件", html)
            self.assertIn("M2025 HF0254", html)

    def test_xlsx_converts_to_pdf_when_soffice_available(self):
        if not find_soffice():
            self.skipTest("LibreOffice soffice is not installed")
        with TemporaryDirectory() as tmp_dir:
            source = Path(tmp_dir) / "styled.xlsx"
            _write_styled_registration_xlsx(source)
            pdf_path = convert_to_pdf(source, Path(tmp_dir) / "pdf")
            self.assertTrue(pdf_path.exists())
            self.assertGreater(pdf_path.stat().st_size, 100)
            self.assertTrue(pdf_path.read_bytes().startswith(b"%PDF"))

    def test_export_xlsx_keeps_original_merges_and_styles(self):
        with TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir)
            source = tmp_path / "source.xlsx"
            exported = tmp_path / "exported.xlsx"
            _write_styled_registration_xlsx(source)
            first = tmp_path / "first.xlsx"
            redaction_map = redact_xlsx(source, first)
            export_redacted_xlsx(source, exported, redaction_map)

            with zipfile.ZipFile(exported) as archive:
                names = set(archive.namelist())
                sheet_xml = archive.read("xl/worksheets/sheet1.xml").decode("utf-8")
                self.assertIn("xl/styles.xml", names)
                self.assertIn('ref="A1:G1"', sheet_xml)
                self.assertIn('ref="E3:G3"', sheet_xml)

    def test_word_table_form_controls_preserve_saved_offsets(self):
        from docx import Document
        from docx.oxml import OxmlElement

        with TemporaryDirectory() as directory:
            source = Path(directory) / "form.docx"
            exported = Path(directory) / "redacted.docx"
            restored = Path(directory) / "restored.docx"
            doc = Document()
            cell = doc.add_table(rows=1, cols=1).cell(0, 0)
            paragraph = cell.paragraphs[0]
            paragraph.add_run("form@example.test")
            control = OxmlElement("w:sdt")
            content = OxmlElement("w:sdtContent")
            paragraph._p.addprevious(control)
            control.append(content)
            content.append(paragraph._p)
            doc.add_paragraph("saved@example.test")
            doc.save(source)

            # The old reader indexed the empty table row, then the ordinary paragraph.
            saved = "\n\nsaved@example.test\n"
            text = extract_docx_redaction_text(source)
            self.assertTrue(text.startswith(saved))
            self.assertEqual(text.count("form@example.test"), 1)
            self.assertIn("form@example.test", extract_docx_markdown(source))
            mapping = redact_docx(source, exported, entity_types=["EMAIL"])
            self.assertEqual({item.original_text for item in mapping.items},
                             {"form@example.test", "saved@example.test"})
            self.assertNotIn("@example.test", extract_docx_redaction_text(exported))
            restore_docx(exported, restored, mapping)
            self.assertEqual(extract_docx_redaction_text(restored), text)

    def test_exports_docx_by_replacing_text_across_word_parts(self):
        with TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir)
            source = tmp_path / "source.docx"
            first_redacted = tmp_path / "first_redacted.docx"
            exported = tmp_path / "exported.docx"
            _write_header_footer_docx(source)

            redaction_map = redact_docx(source, first_redacted)
            export_redacted_docx(source, exported, redaction_map)

            redacted_text = extract_docx_redaction_text(exported)
            self.assertIn("{{电话_0001}}", redacted_text)
            self.assertIn("{{电话_0002}}", redacted_text)
            self.assertIn("{{邮箱_0001}}", redacted_text)
            self.assertNotIn("13800138000", redacted_text)
            self.assertNotIn("13900139000", redacted_text)
            self.assertNotIn("test@example.com", redacted_text)

            with zipfile.ZipFile(exported) as archive:
                names = set(archive.namelist())
                self.assertIn("word/header1.xml", names)
                self.assertIn("word/footer1.xml", names)
                header_xml = archive.read("word/header1.xml").decode("utf-8")
                footer_xml = archive.read("word/footer1.xml").decode("utf-8")
            self.assertIn("{{电话_0001}}", header_xml)
            self.assertIn("{{电话_0002}}", footer_xml)

    def test_docx_header_alternate_content_deduplicates_and_syncs_fallback(self):
        with TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir)
            source = tmp_path / "source.docx"
            redacted = tmp_path / "redacted.docx"
            restored = tmp_path / "restored.docx"
            _write_header_footer_docx(source)
            alt_header = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:hdr xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"
       xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006">
  <w:p>
    <w:r>
      <mc:AlternateContent>
        <mc:Choice Requires="wps">
          <w:t>海润天睿律师事务所 13800138000</w:t>
        </mc:Choice>
        <mc:Fallback>
          <w:t>海润天睿律师事务所 13800138000</w:t>
        </mc:Fallback>
      </mc:AlternateContent>
    </w:r>
  </w:p>
</w:hdr>"""
            with zipfile.ZipFile(source, "r") as zin:
                other_docx = {n: zin.read(n) for n in zin.namelist() if n != "word/header1.xml"}
            with zipfile.ZipFile(source, "w") as archive:
                for n, data in other_docx.items():
                    archive.writestr(n, data)
                archive.writestr("word/header1.xml", alt_header)

            extracted = extract_docx_redaction_text(source)
            self.assertEqual(extracted.count("海润天睿律师事务所"), 1)
            redaction_map = redact_docx(source, redacted)
            with zipfile.ZipFile(redacted) as archive:
                hdr_xml = archive.read("word/header1.xml").decode("utf-8")
            self.assertNotIn("海润天睿律师事务所", hdr_xml)
            self.assertNotIn("13800138000", hdr_xml)
            self.assertEqual(hdr_xml.count("{{电话_0001}}"), 2)

            restore_docx(redacted, restored, redaction_map)
            with zipfile.ZipFile(restored) as archive:
                restored_hdr_xml = archive.read("word/header1.xml").decode("utf-8")
            self.assertEqual(restored_hdr_xml.count("海润天睿律师事务所 13800138000"), 2)

    def test_xlsx_header_footer_recognised_redacted_and_restored(self):
        with TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir)
            source = tmp_path / "source.xlsx"
            redacted = tmp_path / "redacted.xlsx"
            restored = tmp_path / "restored.xlsx"
            _write_minimal_xlsx(source, [["姓名", "电话"], ["李四", "13800138000"]])
            with zipfile.ZipFile(source, "r") as zin:
                sheet_xml = zin.read("xl/worksheets/sheet1.xml").decode("utf-8")
                other_parts = {n: zin.read(n) for n in zin.namelist() if n != "xl/worksheets/sheet1.xml"}
            sheet_xml = sheet_xml.replace(
                "</worksheet>",
                "<headerFooter><oddHeader>&amp;L海润天睿律师事务所&amp;R13912345678</oddHeader></headerFooter></worksheet>",
            )
            with zipfile.ZipFile(source, "w") as zout:
                for n, data in other_parts.items():
                    zout.writestr(n, data)
                zout.writestr("xl/worksheets/sheet1.xml", sheet_xml)

            redaction_map = redact_xlsx(source, redacted)
            with zipfile.ZipFile(redacted) as zred:
                red_sheet_xml = zred.read("xl/worksheets/sheet1.xml").decode("utf-8")
            self.assertNotIn("海润天睿律师事务所", red_sheet_xml)
            self.assertNotIn("13912345678", red_sheet_xml)
            self.assertIn("&amp;L{{机构_", red_sheet_xml)

            restore_xlsx(redacted, restored, redaction_map)
            self.assertEqual(extract_xlsx_text(source), extract_xlsx_text(restored))

    def test_highlight_docx_marks_only_applied_replacements(self):
        with TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir)
            source = tmp_path / "source.docx"
            redacted = tmp_path / "redacted.docx"
            highlighted = tmp_path / "highlighted.docx"
            text = "联系人张三，电话13800138000。"
            _write_minimal_docx(source, text)
            person_start = text.index("张三")
            phone_start = text.index("13800138000")
            redaction_map = RedactionMap(
                source_file="source.docx",
                items=[
                    EntityItem("p", "张三", "{{人名_0001}}", "PERSON", "manual", 1, person_start, person_start + 2),
                    EntityItem("t", "13800138000", "{{电话_0001}}", "PHONE", "manual", 1, phone_start, phone_start + 11),
                ],
            )
            export_redacted_docx(source, redacted, redaction_map)
            highlight_docx(source, highlighted, redaction_map.items, side="original")

            with zipfile.ZipFile(highlighted) as archive:
                xml = archive.read("word/document.xml").decode("utf-8")
            self.assertNotIn("w:highlight", xml)
            self.assertIn("w:shd", xml)
            self.assertIn('w:fill="FFF3BF"', xml)
            self.assertIn('w:fill="D1FAE5"', xml)
            self.assertIn("13800138000", xml)

            highlight_docx(redacted, highlighted, redaction_map.items, side="redacted")
            with zipfile.ZipFile(highlighted) as archive:
                redacted_xml = archive.read("word/document.xml").decode("utf-8")
            self.assertIn("w:shd", redacted_xml)
            self.assertIn('w:fill="FFF3BF"', redacted_xml)
            self.assertIn('w:fill="D1FAE5"', redacted_xml)
            self.assertIn("{{", redacted_xml)

    def test_restores_repeated_docx_tokens_once_per_position(self):
        with TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir)
            source = tmp_path / "source.docx"
            redacted = tmp_path / "redacted.docx"
            restored = tmp_path / "restored.docx"
            _write_minimal_docx(source, "电话13800138000，再次确认电话13800138000。")

            redaction_map = redact_docx(source, redacted)
            restore_docx(redacted, restored, redaction_map)

            self.assertEqual(extract_docx_text(redacted).count("{{电话_0001}}"), 2)
            self.assertEqual(extract_docx_text(source), extract_docx_text(restored))

    def test_restores_docx_tokens_split_across_runs_by_paragraph(self):
        with TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir)
            redacted = tmp_path / "redacted.docx"
            restored = tmp_path / "restored.docx"
            _write_split_run_docx(redacted, ["电话", "{{电话_0001}}", "，日期", "{{日期_0001}}", "。"])

            redaction_map = redact_text(
                "电话13800138000，日期2026年5月1日。",
                entity_types=["PHONE", "DATE"],
            )[1]
            restore_docx(redacted, restored, redaction_map)

            self.assertEqual(extract_docx_text(restored), "电话13800138000，日期2026年5月1日。")

    def test_redacts_two_column_contract_table_without_crossing_cells(self):
        with TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir)
            source = tmp_path / "source.docx"
            redacted = tmp_path / "redacted.docx"
            _write_party_table_docx(source)

            redaction_map = redact_docx(source, redacted)

            addresses = [
                item for item in redaction_map.items if item.entity_type == "LOCATION"
            ]
            persons = [
                item for item in redaction_map.items if item.entity_type == "PERSON"
            ]
            phones = [
                item for item in redaction_map.items if item.entity_type == "PHONE"
            ]
            self.assertEqual(len(addresses), 2)
            self.assertEqual(len(persons), 2)
            self.assertEqual(len(phones), 2)
            self.assertEqual(
                {
                    item.original_text: item.role
                    for item in addresses + persons + phones
                },
                {
                    "北京市朝阳区示例路1号": "甲方",
                    "上海市浦东新区样例路2号": "乙方",
                    "张三": "甲方",
                    "李四": "乙方",
                    "13800138000": "甲方",
                    "13900139000": "乙方",
                },
            )

            redacted_text = extract_docx_text(redacted)
            self.assertIn("{{地址_0001}}", redacted_text)
            self.assertIn("{{地址_0002}}", redacted_text)
            self.assertNotIn("上海市浦东新区样例路2号", redacted_text)
            with zipfile.ZipFile(redacted) as archive:
                document_xml = archive.read("word/document.xml").decode("utf-8")
            self.assertEqual(document_xml.count("<w:tc>"), 8)

    @patch("app.formats.docx.docx_io.detect_entities", wraps=detect_entities)
    def test_docx_redaction_detects_by_blocks_and_reuses_org_token(self, mock_detect):
        with TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir)
            source = tmp_path / "source.docx"
            redacted = tmp_path / "redacted.docx"
            org = "北京星河科技有限公司"
            _write_paragraph_and_table_docx(
                source,
                paragraph=f"甲方：{org}",
                table_cell=f"客户名称：{org}",
            )

            redaction_map = redact_docx(source, redacted)

            self.assertEqual(mock_detect.call_count, 2)
            org_tokens = {
                item.redacted_text
                for item in redaction_map.items
                if item.entity_type == "ORGANIZATION" and item.original_text == org
            }
            self.assertEqual(org_tokens, {"{{机构_0001}}"})

    def test_docx_empty_template_fields_are_hints_not_mapping_items(self):
        with TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir)
            source = tmp_path / "template.docx"
            redacted = tmp_path / "redacted.docx"
            _write_empty_template_docx(source)

            redaction_map = redact_docx(source, redacted)
            hints = detect_docx_empty_field_hints(source)

            self.assertEqual(redaction_map.items, [])
            self.assertEqual({hint.entity_type for hint in hints}, {"EMPTY_FIELD"})
            self.assertEqual(
                {hint.field_name for hint in hints},
                {"地址", "法定代表人", "电话"},
            )
            self.assertEqual(extract_docx_text(source), extract_docx_text(redacted))

    def test_extract_docx_markdown_preserves_common_formatting(self):
        with TemporaryDirectory() as tmp_dir:
            source = Path(tmp_dir) / "source.docx"
            _write_formatted_docx(source)

            markdown = extract_docx_markdown(source)

            self.assertIn("# 合同标题", markdown)
            self.assertIn("甲方为**北京公司**。", markdown)
            self.assertIn("第一段正文。\n\n第二段正文。", markdown)
            self.assertIn("| 字段 | 值 |", markdown)

    def test_batch_process_outputs_redacted_md_docx_and_map(self):
        with TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir)
            (tmp_path / "a.txt").write_text("电话13800138000。", encoding="utf-8")
            (tmp_path / "b.md").write_text("邮箱test@example.com。", encoding="utf-8")

            result = run_batch_process(
                tmp_path,
                BatchOptions(
                    redact=True,
                    output_md=True,
                    output_docx=True,
                    enable_ocr=False,
                    enable_raner=False,
                ),
            )

            output_dir = Path(result["output_dir"])
            self.assertEqual(result["success"], 2)
            self.assertTrue((output_dir / "a_脱敏.md").is_file())
            self.assertTrue((output_dir / "a_脱敏.docx").is_file())
            self.assertTrue((output_dir / "a_映射.json").is_file())
            self.assertTrue((output_dir / "batch_report.md").is_file())
            self.assertIn("{{电话_0001}}", (output_dir / "a_脱敏.md").read_text(encoding="utf-8"))
            self.assertIn("{{邮箱_0001}}", (output_dir / "b_脱敏.md").read_text(encoding="utf-8"))

    def test_shared_batch_renumbers_colliding_per_file_tokens(self):
        first = EntityItem("a", "13800138000", "{{电话_0001}}", "PHONE", "regex", 1, 0, 11)
        second = EntityItem("b", "13900139000", "{{电话_0001}}", "PHONE", "regex", 1, 0, 11)
        records = [{"items": [first]}, {"items": [second]}]

        with patch("app.services.batch.get_lexicon", return_value=LocalLexicon(Path(":memory:"))):
            shared = _build_shared_mapping_items(records)

        self.assertEqual(len({item.redacted_text for item in shared}), 2)
        self.assertEqual(
            len({(item.redacted_text, item.original_text) for item in shared}),
            2,
        )

    def test_batch_process_can_convert_without_redaction(self):
        with TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir)
            (tmp_path / "plain.md").write_text("电话13800138000。", encoding="utf-8")

            result = run_batch_process(
                tmp_path,
                BatchOptions(
                    redact=False,
                    output_md=True,
                    output_docx=False,
                    enable_ocr=False,
                    enable_raner=False,
                ),
            )

            output_dir = Path(result["output_dir"])
            self.assertEqual(result["success"], 1)
            self.assertTrue((output_dir / "plain_转写.md").is_file())
            self.assertFalse((output_dir / "plain_映射.json").exists())
            self.assertIn("13800138000", (output_dir / "plain_转写.md").read_text(encoding="utf-8"))

    def test_batch_word_form_controls_follow_visible_row_and_cell_order(self):
        from docx import Document
        from docx.oxml import OxmlElement

        def wrap_control(element):
            control = OxmlElement("w:sdt")
            content = OxmlElement("w:sdtContent")
            element.addprevious(control)
            control.append(content)
            content.append(element)

        with TemporaryDirectory() as tmp_dir:
            directory = Path(tmp_dir)
            source = directory / "form.docx"
            doc = Document()
            doc.add_paragraph("开头")
            table = doc.add_table(rows=2, cols=2)
            cells = ["段落控件", "普通单元格", "行内首列", "单元格控件"]
            for cell, text in zip(table._cells, cells):
                cell.text = text
            wrap_control(table.cell(0, 0).paragraphs[0]._p)
            wrap_control(table.cell(1, 1)._tc)
            wrap_control(table.rows[1]._tr)
            doc.add_paragraph("结尾")
            doc.save(source)

            result = run_batch_process(directory, BatchOptions(
                redact=False, output_md=True, output_docx=True, enable_ocr=False, enable_raner=False,
            ))
            self.assertEqual(result["success"], 1)
            output_dir = Path(result["output_dir"])
            expected = "\n".join(["开头", *cells, "结尾"])
            outputs = {Path(name).suffix: output_dir / name for name in result["items"][0]["outputs"]}
            self.assertEqual(extract_docx_text(outputs[".docx"]), expected)
            markdown = outputs[".md"].read_text(encoding="utf-8").strip()
            self.assertEqual(markdown, "开头\n\n| 段落控件 | 普通单元格 |\n| --- | --- |\n| 行内首列 | 单元格控件 |\n\n结尾")

    def test_word_batch_markdown_keeps_wrapped_blocks_and_nested_tables(self):
        from docx import Document
        from docx.oxml import OxmlElement

        def wrap(element):
            control = OxmlElement("w:sdt")
            content = OxmlElement("w:sdtContent")
            element.addprevious(control)
            control.append(content)
            content.append(element)
            return control

        with TemporaryDirectory() as tmp:
            directory = Path(tmp)
            doc = Document()
            doc.add_paragraph("开始")
            paragraph = doc.add_paragraph("段前")
            inline = paragraph.add_run("行内")
            inline.bold = True
            wrap(wrap(inline._r))
            paragraph.add_run("段后")
            wrap(paragraph._p)
            table = doc.add_table(rows=1, cols=1)
            cell = table.cell(0, 0)
            cell.text = "表前"
            nested = cell.add_table(rows=2, cols=2)
            nested.cell(0, 0).text = "甲|乙"
            nested.cell(0, 1).text = "次列"
            nested.cell(1, 0).text = "深层前"
            deep = nested.cell(1, 0).add_table(rows=1, cols=1)
            deep.cell(0, 0).text = "深|层"
            nested.cell(1, 0).add_paragraph("深层后")
            nested.cell(1, 1).text = "末列"
            wrap(nested._tbl)
            cell.add_paragraph("表后")
            wrap(wrap(table._tbl))
            doc.add_paragraph("结束")
            doc.save(directory / "wrapped.docx")
            result = run_batch_process(directory, BatchOptions(
                redact=False, output_md=True, output_docx=False, enable_ocr=False, enable_raner=False,
            ))
            self.assertEqual(result["success"], 1)
            filename = next(name for name in result["items"][0]["outputs"] if name.endswith(".md"))
            markdown = (Path(result["output_dir"]) / filename).read_text(encoding="utf-8").strip()
            self.assertEqual(markdown, (
                "开始\n\n段前**行内**段后\n\n"
                r"| 表前<br>甲\|乙 / 次列<br>深层前<br>深\|层<br>深层后 / 末列<br>表后 |"
                "\n| --- |\n\n结束"
            ))

    def test_batch_process_converts_docx_to_formatted_markdown(self):
        with TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir)
            source = tmp_path / "contract.docx"
            _write_formatted_docx(source)

            result = run_batch_process(
                tmp_path,
                BatchOptions(
                    redact=False,
                    output_md=True,
                    output_docx=False,
                    enable_ocr=False,
                    enable_raner=False,
                ),
            )

            output_dir = Path(result["output_dir"])
            markdown = (output_dir / "contract_转写.md").read_text(encoding="utf-8")
            self.assertIn("# 合同标题", markdown)
            self.assertIn("甲方为**北京公司**。", markdown)
            self.assertIn("第一段正文。\n\n第二段正文。", markdown)

    def test_batch_process_finds_nested_files(self):
        with TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir)
            nested = tmp_path / "nested"
            nested.mkdir()
            (nested / "inner.txt").write_text("电话13800138000。", encoding="utf-8")

            result = run_batch_process(
                tmp_path,
                BatchOptions(
                    redact=True,
                    output_md=True,
                    output_docx=False,
                    enable_ocr=False,
                    enable_raner=False,
                ),
            )

            output_dir = Path(result["output_dir"])
            self.assertEqual(result["success"], 1)
            self.assertTrue((output_dir / "inner_脱敏.md").is_file())

    def test_batch_process_reports_empty_supported_files(self):
        with TemporaryDirectory() as tmp_dir:
            with self.assertRaises(ValueError) as ctx:
                run_batch_process(
                    Path(tmp_dir),
                    BatchOptions(
                        redact=True,
                        output_md=True,
                        output_docx=False,
                        enable_ocr=False,
                        enable_raner=False,
                    ),
                )

            self.assertIn("未找到可处理文件", str(ctx.exception))

def _write_sparse_xlsx(path: Path) -> None:
    _write_xlsx_parts(
        path,
        shared_strings=["姓名", "电话", "张三", "13800138000"],
        sheet_rows=[
            '<row r="1"><c r="A1" t="s"><v>0</v></c><c r="C1" t="s"><v>1</v></c></row>',
            '<row r="2"><c r="A2" t="s"><v>2</v></c><c r="C2" t="s"><v>3</v></c></row>',
        ],
    )


def _write_minimal_xlsx(path: Path, rows: list[list[str]]) -> None:
    strings: list[str] = []
    sheet_rows: list[str] = []
    for row_index, row in enumerate(rows, start=1):
        cells: list[str] = []
        for col_index, value in enumerate(row):
            strings.append(value)
            col = chr(ord("A") + col_index)
            cells.append(
                f'<c r="{col}{row_index}" t="s"><v>{len(strings) - 1}</v></c>'
            )
        sheet_rows.append(f'<row r="{row_index}">{"".join(cells)}</row>')

    _write_xlsx_parts(path, shared_strings=strings, sheet_rows=sheet_rows)


def _write_styled_registration_xlsx(path: Path) -> None:
    styles = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
  <numFmts count="1">
    <numFmt numFmtId="176" formatCode="yyyy&quot;年&quot;m&quot;月&quot;d&quot;日&quot;"/>
  </numFmts>
  <fonts count="2">
    <font><sz val="11"/><name val="等线"/></font>
    <font><b/><sz val="12"/><color rgb="FFFF0000"/><name val="微软雅黑"/></font>
  </fonts>
  <fills count="3">
    <fill><patternFill patternType="none"/></fill>
    <fill><patternFill patternType="gray125"/></fill>
    <fill><patternFill patternType="solid"><fgColor rgb="FFCCFFFF"/></patternFill></fill>
  </fills>
  <borders count="1">
    <border><left style="thin"><color rgb="FF000000"/></left><right style="thin"><color rgb="FF000000"/></right><top style="thin"><color rgb="FF000000"/></top><bottom style="thin"><color rgb="FF000000"/></bottom></border>
  </borders>
  <cellXfs count="3">
    <xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>
    <xf numFmtId="0" fontId="1" fillId="2" borderId="0" xfId="0" applyFont="1" applyFill="1" applyAlignment="1">
      <alignment horizontal="center" vertical="center" wrapText="1" textRotation="255"/>
    </xf>
    <xf numFmtId="176" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>
  </cellXfs>
</styleSheet>"""
    _write_xlsx_parts(
        path,
        shared_strings=[
            "日常业务管理利冲登记表",
            "* 本表用于日常业务管理过程中各类利冲事项的记录与跟踪",
            "序号",
            "发现日期",
            "涉及办公室",
            "利冲主体",
            "冲突案件情况",
            "律师团队",
            "客户名称",
            "案件名称",
            "典当纠纷案件\nM2025 HF0254",
        ],
        sheet_rows=[
            '<row r="1" ht="24" customHeight="1"><c r="A1" s="1" t="s"><v>0</v></c></row>',
            '<row r="2"><c r="A2" t="s"><v>1</v></c></row>',
            '<row r="3" ht="20"><c r="A3" s="1" t="s"><v>2</v></c><c r="B3" s="1" t="s"><v>3</v></c><c r="C3" s="1" t="s"><v>4</v></c><c r="D3" s="1" t="s"><v>5</v></c><c r="E3" s="1" t="s"><v>6</v></c></row>',
            '<row r="4"><c r="E4" s="1" t="s"><v>7</v></c><c r="F4" s="1" t="s"><v>8</v></c><c r="G4" s="1" t="s"><v>9</v></c></row>',
            '<row r="5"><c r="A5"><v>1</v></c><c r="B5" s="2"><v>45908</v></c><c r="C5" t="inlineStr"><is><t>合肥</t></is></c><c r="G5" t="s"><v>10</v></c></row>',
        ],
        sheet_extra="""<cols>
  <col min="1" max="1" width="8" customWidth="1"/>
  <col min="2" max="2" width="14" customWidth="1"/>
  <col min="7" max="7" width="22" customWidth="1"/>
</cols>""",
        merges=['A1:G1', 'A2:G2', 'A3:A4', 'B3:B4', 'C3:C4', 'D3:D4', 'E3:G3'],
        styles_xml=styles,
    )


def _write_xlsx_parts(
    path: Path,
    *,
    shared_strings: list[str],
    sheet_rows: list[str],
    sheet_extra: str = "",
    merges: list[str] | None = None,
    styles_xml: str | None = None,
) -> None:
    def _xml_text(value: str) -> str:
        escaped = (
            value.replace("&", "&amp;")
            .replace("<", "&lt;")
            .replace(">", "&gt;")
        )
        if "\n" in value or value != value.strip():
            return f'<t xml:space="preserve">{escaped}</t>'
        return f"<t>{escaped}</t>"

    si_xml = "".join(f"<si>{_xml_text(value)}</si>" for value in shared_strings)
    style_override = (
        '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
        if styles_xml
        else ""
    )
    content_types = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
  <Default Extension="xml" ContentType="application/xml"/>
  <Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>
  <Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>
  <Override PartName="/xl/sharedStrings.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sharedStrings+xml"/>
  {style_override}
</Types>"""
    rels = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>
</Relationships>"""
    workbook = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">
  <sheets>
    <sheet name="Sheet1" sheetId="1" r:id="rId1"/>
  </sheets>
</workbook>"""
    style_rel = (
        '<Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
        if styles_xml
        else ""
    )
    workbook_rels = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>
  <Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/sharedStrings" Target="sharedStrings.xml"/>
  {style_rel}
</Relationships>"""
    shared = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" count="{len(shared_strings)}" uniqueCount="{len(shared_strings)}">{si_xml}</sst>"""
    merge_xml = ""
    if merges:
        refs = "".join(f'<mergeCell ref="{ref}"/>' for ref in merges)
        merge_xml = f'<mergeCells count="{len(merges)}">{refs}</mergeCells>'
    worksheet = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
  {sheet_extra}
  <sheetData>{"".join(sheet_rows)}</sheetData>
  {merge_xml}
</worksheet>"""

    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", content_types)
        archive.writestr("_rels/.rels", rels)
        archive.writestr("xl/workbook.xml", workbook)
        archive.writestr("xl/_rels/workbook.xml.rels", workbook_rels)
        archive.writestr("xl/sharedStrings.xml", shared)
        archive.writestr("xl/worksheets/sheet1.xml", worksheet)
        if styles_xml:
            archive.writestr("xl/styles.xml", styles_xml)


def _write_minimal_docx(path: Path, text: str) -> None:
    content_types = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
  <Default Extension="xml" ContentType="application/xml"/>
  <Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
</Types>"""
    rels = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>
</Relationships>"""
    document = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
  <w:body>
    <w:p><w:r><w:t>{text}</w:t></w:r></w:p>
  </w:body>
</w:document>"""

    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", content_types)
        archive.writestr("_rels/.rels", rels)
        archive.writestr("word/document.xml", document)


def _write_header_footer_docx(path: Path) -> None:
    content_types = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
  <Default Extension="xml" ContentType="application/xml"/>
  <Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
  <Override PartName="/word/header1.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.header+xml"/>
  <Override PartName="/word/footer1.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.footer+xml"/>
</Types>"""
    rels = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>
</Relationships>"""
    document_rels = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rIdHeader1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/header" Target="header1.xml"/>
  <Relationship Id="rIdFooter1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/footer" Target="footer1.xml"/>
</Relationships>"""
    document = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">
  <w:body>
    <w:p>
      <w:pPr>
        <w:sectPr>
          <w:headerReference w:type="default" r:id="rIdHeader1"/>
          <w:footerReference w:type="default" r:id="rIdFooter1"/>
        </w:sectPr>
      </w:pPr>
      <w:r><w:rPr><w:b/></w:rPr><w:t>正文邮箱test@example.com。</w:t></w:r>
    </w:p>
  </w:body>
</w:document>"""
    header = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:hdr xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
  <w:p><w:r><w:t>页眉电话13800138000。</w:t></w:r></w:p>
</w:hdr>"""
    footer = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:ftr xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
  <w:p><w:r><w:t>页脚电话13900139000。</w:t></w:r></w:p>
</w:ftr>"""

    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", content_types)
        archive.writestr("_rels/.rels", rels)
        archive.writestr("word/_rels/document.xml.rels", document_rels)
        archive.writestr("word/document.xml", document)
        archive.writestr("word/header1.xml", header)
        archive.writestr("word/footer1.xml", footer)


def _write_split_run_docx(path: Path, runs: list[str]) -> None:
    content_types = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
  <Default Extension="xml" ContentType="application/xml"/>
  <Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
</Types>"""
    rels = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>
</Relationships>"""
    run_xml = "".join(f"<w:r><w:t>{text}</w:t></w:r>" for text in runs)
    document = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
  <w:body>
    <w:p>{run_xml}</w:p>
  </w:body>
</w:document>"""

    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", content_types)
        archive.writestr("_rels/.rels", rels)
        archive.writestr("word/document.xml", document)


def _write_formatted_docx(path: Path) -> None:
    content_types = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
  <Default Extension="xml" ContentType="application/xml"/>
  <Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
</Types>"""
    rels = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>
</Relationships>"""
    document = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
  <w:body>
    <w:p>
      <w:pPr><w:pStyle w:val="Heading1"/></w:pPr>
      <w:r><w:t>合同标题</w:t></w:r>
    </w:p>
    <w:p>
      <w:r><w:t>甲方为</w:t></w:r>
      <w:r><w:rPr><w:b/></w:rPr><w:t>北京公司</w:t></w:r>
      <w:r><w:t>。</w:t></w:r>
    </w:p>
    <w:p><w:r><w:t>第一段正文。</w:t></w:r></w:p>
    <w:p><w:r><w:t>第二段正文。</w:t></w:r></w:p>
    <w:tbl>
      <w:tr>
        <w:tc><w:p><w:r><w:t>字段</w:t></w:r></w:p></w:tc>
        <w:tc><w:p><w:r><w:t>值</w:t></w:r></w:p></w:tc>
      </w:tr>
      <w:tr>
        <w:tc><w:p><w:r><w:t>电话</w:t></w:r></w:p></w:tc>
        <w:tc><w:p><w:r><w:t>13800138000</w:t></w:r></w:p></w:tc>
      </w:tr>
    </w:tbl>
  </w:body>
</w:document>"""

    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", content_types)
        archive.writestr("_rels/.rels", rels)
        archive.writestr("word/document.xml", document)


def _write_party_table_docx(path: Path) -> None:
    rows = [
        ["甲方", "乙方"],
        ["地址：北京市朝阳区示例路1号", "地址：上海市浦东新区样例路2号"],
        ["法定代表人：张三", "法定代表人：李四"],
        ["电话：13800138000", "电话：13900139000"],
    ]
    _write_table_docx(path, rows)


def _write_paragraph_and_table_docx(
    path: Path,
    *,
    paragraph: str,
    table_cell: str,
) -> None:
    table_xml = _table_xml([[table_cell]])
    document = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
  <w:body>
    <w:p><w:r><w:t>{paragraph}</w:t></w:r></w:p>
    {table_xml}
  </w:body>
</w:document>"""
    _write_docx_document(path, document)


def _write_empty_template_docx(path: Path) -> None:
    rows = [
        ["地址：", "法定代表人："],
        ["电话：", "备注：请人工补齐后再签署"],
    ]
    _write_table_docx(path, rows)


def _write_table_docx(path: Path, rows: list[list[str]]) -> None:
    document = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
  <w:body>
    {_table_xml(rows)}
  </w:body>
</w:document>"""
    _write_docx_document(path, document)


def _table_xml(rows: list[list[str]]) -> str:
    row_xml = []
    for row in rows:
        cells = "".join(
            f"<w:tc><w:p><w:r><w:t>{cell}</w:t></w:r></w:p></w:tc>"
            for cell in row
        )
        row_xml.append(f"<w:tr>{cells}</w:tr>")
    return f"<w:tbl>{''.join(row_xml)}</w:tbl>"


def _write_docx_document(path: Path, document: str) -> None:
    content_types = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
  <Default Extension="xml" ContentType="application/xml"/>
  <Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
</Types>"""
    rels = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>
</Relationships>"""

    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", content_types)
        archive.writestr("_rels/.rels", rels)
        archive.writestr("word/document.xml", document)


if __name__ == "__main__":
    unittest.main()
