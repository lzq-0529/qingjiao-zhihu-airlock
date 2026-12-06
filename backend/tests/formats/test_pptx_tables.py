import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.sax.saxutils import escape
from zipfile import ZipFile

from app.formats.office.office_scrub import audit_office_package
from app.formats.pptx.pptx_io import A, extract_pptx_text, redact_pptx
from app.recognition.redactor import redact_text_with_items

P = "http://schemas.openxmlformats.org/presentationml/2006/main"


def _paragraph(text: str) -> str:
    return f"<a:p><a:r><a:t>{escape(text)}</a:t></a:r></a:p>"


def _deck(path: Path, rows: list[list[str]], intro: str = "") -> None:
    box = f"<p:sp><p:txBody>{_paragraph(intro)}</p:txBody></p:sp>" if intro else ""
    grid = "".join(
        "<a:tr>" + "".join(f"<a:tc><a:txBody>{_paragraph(value)}</a:txBody></a:tc>" for value in row) + "</a:tr>"
        for row in rows
    )
    slide = (
        f'<p:sld xmlns:p="{P}" xmlns:a="{A}"><p:cSld><p:spTree>{box}'
        f"<p:graphicFrame><a:graphic><a:graphicData><a:tbl>{grid}</a:tbl></a:graphicData></a:graphic></p:graphicFrame>"
        "</p:spTree></p:cSld></p:sld>"
    )
    with ZipFile(path, "w") as archive:
        archive.writestr("ppt/slides/slide1.xml", slide)


class PptxTableTest(unittest.TestCase):
    def test_each_cell_is_recognised_on_its_own(self):
        with TemporaryDirectory() as tmp:
            source, target = Path(tmp) / "a.pptx", Path(tmp) / "b.pptx"
            _deck(source, [["姓名", "联系电话"], ["白雪", "13800138000"], ["负责人", "江山"]])
            mapping = redact_pptx(source, target, enable_raner=False)
            text = extract_pptx_text(target)
            self.assertNotIn("13800138000", text)
            # Neither a column title nor a label to the left decides what a cell holds.
            for kept in ("姓名", "白雪", "负责人", "江山"):
                self.assertIn(kept, text)
            self.assertEqual(audit_office_package(target, mapping)["residual"], [])

    def test_labelled_name_repeats_into_a_table_cell(self):
        with TemporaryDirectory() as tmp:
            source, target = Path(tmp) / "a.pptx", Path(tmp) / "b.pptx"
            _deck(source, [["机构清单", "备注"], ["张三", "首批"]], intro="联系人：张三")
            mapping = redact_pptx(source, target, enable_raner=False)
            self.assertNotIn("张三", extract_pptx_text(target))
            self.assertEqual(audit_office_package(target, mapping)["residual"], [])


class RepeatedFieldValueTest(unittest.TestCase):
    def _masked(self, text: str) -> str:
        from app.recognition.redactor import detect_entities

        redacted, _ = redact_text_with_items(text, detect_entities(text))
        return redacted

    def test_labelled_value_masks_the_same_value_alone_on_a_line(self):
        self.assertNotIn("张三", self._masked("联系人：张三\n名单\n张三\n"))

    def test_labelled_value_leaves_the_same_characters_inside_a_sentence(self):
        redacted = self._masked("联系人：张三\n张三丰是武当派的创始人。\n")
        self.assertIn("张三丰", redacted)


if __name__ == "__main__":
    unittest.main()
