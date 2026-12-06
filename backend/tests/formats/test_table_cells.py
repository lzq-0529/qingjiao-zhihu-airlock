import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from app.formats.docx.docx_io import extract_docx_text, redact_docx
from app.formats.xlsx.xlsx_io import extract_xlsx_text, redact_xlsx
from tests.formats.test_text_redaction import _write_table_docx, _write_xlsx_parts

ROWS = [["姓名", "联系电话", "备注"], ["白雪", "13800138000", "联系人：张三"], ["负责人", "江山", "按期交付"]]


def _redacted_docx(rows: list[list[str]]) -> str:
    with TemporaryDirectory() as tmp:
        source, target = Path(tmp) / "a.docx", Path(tmp) / "b.docx"
        _write_table_docx(source, rows)
        redact_docx(source, target, enable_raner=False)
        return extract_docx_text(target)


def _redacted_xlsx(rows: list[list[str]]) -> str:
    strings = sorted({value for row in rows for value in row if value})
    sheet_rows = []
    for r, row in enumerate(rows, 1):
        cells = "".join(
            f'<c r="{chr(65 + c)}{r}" t="s"><v>{strings.index(value)}</v></c>'
            for c, value in enumerate(row)
            if value
        )
        sheet_rows.append(f'<row r="{r}">{cells}</row>')
    with TemporaryDirectory() as tmp:
        source, target = Path(tmp) / "a.xlsx", Path(tmp) / "b.xlsx"
        _write_xlsx_parts(source, shared_strings=strings, sheet_rows=sheet_rows)
        redact_xlsx(source, target, enable_raner=False)
        return extract_xlsx_text(target)


class IndependentCellTest(unittest.TestCase):
    """Neither a column title nor a label to the left decides what a cell holds."""

    def assertCellsStandAlone(self, text):
        for masked in ("13800138000", "张三"):
            self.assertNotIn(masked, text)
        for kept in ("姓名", "白雪", "负责人", "江山", "按期交付"):
            self.assertIn(kept, text)

    def test_docx(self):
        self.assertCellsStandAlone(_redacted_docx(ROWS))

    def test_xlsx(self):
        self.assertCellsStandAlone(_redacted_xlsx(ROWS))

    def test_xlsx_propagates_detected_entity_across_all_cells(self):
        rows = [
            ["客户名称", "备注", "复核说明"],
            ["联系人：张三", "张三已确认", "由张三负责跟进"],
        ]
        redacted = _redacted_xlsx(rows)
        self.assertNotIn("张三", redacted)
        self.assertGreaterEqual(redacted.count("{{人名_"), 3)

    def test_xlsx_and_docx_recognise_unitless_amounts_under_money_columns_without_touching_quantities(self):
        rows = [
            ["序号", "项目名称", "数量", "合同金额", "单价"],
            ["1", "盾构机采购", "15", "50000", "3500.5"],
            ["2", "道岔配件", "200", "128000", "640"],
        ]
        xlsx_out = _redacted_xlsx(rows)
        docx_out = _redacted_docx(rows)
        for out in (xlsx_out, docx_out):
            for amount in ("50000", "3500.5", "128000", "640"):
                self.assertNotIn(amount, out)
            for kept in ("15", "200"):
                self.assertIn(kept, out)


if __name__ == "__main__":
    unittest.main()
