"""A redacted PDF must not keep originals in metadata, comments, forms or links."""
import tempfile
import unittest
from pathlib import Path

from app.domain.models import EntityItem, RedactionMap

try:
    import fitz
except ImportError:  # pragma: no cover
    fitz = None  # type: ignore[assignment]


def _item(original: str, token: str, kind: str) -> EntityItem:
    return EntityItem(
        id=token, original_text=original, redacted_text=token, entity_type=kind,
        source="regex", confidence=1.0, start=0, end=len(original),
    )


def _source(path: Path) -> None:
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 120), "甲方张三", fontname="china-ss", fontsize=12)
    page.add_text_annot((300, 100), "张三的电话13800138000").set_info(title="李编辑")
    page.insert_link({"kind": fitz.LINK_URI, "from": fitz.Rect(72, 200, 200, 220), "uri": "mailto:zhangsan@example.com"})
    widget = fitz.Widget()
    widget.field_name = "contact"
    widget.field_type = fitz.PDF_WIDGET_TYPE_TEXT
    widget.rect = fitz.Rect(72, 300, 300, 320)
    widget.field_value = "张三 13800138000"
    page.add_widget(widget)
    doc.set_metadata({"author": "王律师", "title": "张三案卷", "creator": "Word 李编辑"})
    doc.set_xml_metadata("<x:xmpmeta xmlns:x='adobe:ns:meta/'><dc>张三</dc></x:xmpmeta>")
    doc.set_toc([[1, "张三证据目录", 1]])
    doc.embfile_add("evidence.txt", "张三身份证".encode(), filename="evidence.txt")
    doc.save(str(path))
    doc.close()


@unittest.skipUnless(fitz is not None, "PDF bundle not installed")
class PdfScrubTest(unittest.TestCase):
    def test_export_cleans_side_channels(self) -> None:
        from app.formats.pdf.pdf_redact import export_redacted_pdf

        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "in.pdf"
            output = Path(tmp) / "out.pdf"
            _source(source)
            redaction_map = RedactionMap(source_file="in.pdf", items=[_item("张三", "【姓名1】", "PERSON")])
            stats = export_redacted_pdf(source, output, redaction_map, mode="black_box")

            doc = fitz.open(output)
            try:
                metadata = doc.metadata
                page = doc[0]
                widgets = list(page.widgets())
                self.assertEqual(metadata["author"], "")
                self.assertNotIn("李编辑", metadata["creator"])
                self.assertEqual(metadata["title"], "【姓名1】案卷")
                self.assertEqual(doc.get_xml_metadata(), "")
                self.assertEqual(doc.get_toc(), [[1, "【姓名1】证据目录", 1]])
                self.assertEqual(doc.embfile_count(), 0)
                self.assertEqual(list(page.annots()), [])
                self.assertEqual(len(widgets), 1)
                self.assertEqual(widgets[0].field_value, "【姓名1】 【电话】")
                self.assertEqual([link["uri"] for link in page.get_links()], ["mailto:【邮箱】"])
            finally:
                doc.close()
            raw = output.read_bytes()
        self.assertEqual(stats["side_channels"]["annotations"], 1)
        self.assertEqual(stats["side_channels"]["attachments"], 1)
        self.assertNotIn("王律师".encode("utf-16-be"), raw)

    def test_stamp_annotations_are_baked_instead_of_stripped(self) -> None:
        from app.formats.pdf.pdf_redact import export_redacted_pdf

        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "invoice.pdf"
            output = Path(tmp) / "out.pdf"
            doc = fitz.open()
            page = doc.new_page(width=400, height=300)
            page.insert_text((72, 120), "甲方张三", fontname="china-ss", fontsize=12)
            # Create a red stamp image and attach it as a PDF Stamp annotation (like 电子发票 SWStamp)
            stamp_doc = fitz.open()
            sp = stamp_doc.new_page(width=80, height=50)
            sp.draw_oval(fitz.Rect(4, 4, 76, 46), color=(0.95, 0.1, 0.1), width=4)
            stamp_pix = sp.get_pixmap(alpha=True)
            stamp_doc.close()
            annot = page.add_stamp_annot(fitz.Rect(160, 20, 240, 70), stamp=stamp_pix)
            annot.update()
            doc.save(str(source))
            doc.close()

            redaction_map = RedactionMap(source_file="invoice.pdf", items=[_item("张三", "【姓名1】", "PERSON")])
            export_redacted_pdf(source, output, redaction_map, mode="black_box")

            out_doc = fitz.open(output)
            try:
                out_page = out_doc[0]
                self.assertEqual(list(out_page.annots()), [])
                pix = out_page.get_pixmap(alpha=False)
                # The top of the oval stamp at (200, 24) remains visibly red on the page!
                r, g, _b = pix.pixel(200, 24)
                self.assertGreater(r - g, 80)
            finally:
                out_doc.close()


if __name__ == "__main__":
    unittest.main()
