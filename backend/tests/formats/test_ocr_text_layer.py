"""A scan plus an OCR text layer must behave like a born-digital PDF."""
import tempfile
import unittest
from pathlib import Path

import fitz

from app.formats.pdf.ocr_text_layer import embed_ocr_text_layer
from app.formats.pdf.pdf_redact import export_redacted_pdf, extract_pdf_plain
from app.domain.models import EntityItem, RedactionMap


def scan_pdf(path: Path, width: float = 595, height: float = 842) -> None:
    """A page with ink but no text layer, like a scan."""
    doc = fitz.open()
    try:
        page = doc.new_page(width=width, height=height)
        page.draw_rect(fitz.Rect(80, 100, 520, 130), color=(0.2, 0.2, 0.2), fill=(0.9, 0.9, 0.9))
        doc.save(path)
    finally:
        doc.close()


# Box heights match a real PP-OCRv6 line: about one character tall.
OCR_PAGE = {
    "width": 1190,
    "height": 1684,
    "lines": [
        {"text": "法律审查服务，乙方指派隆婕妤、唐艺铭律师担任。", "bbox": [160, 200, 1040, 240]},
        {"text": "联系电话13800138000，邮箱 a@b.com", "bbox": [160, 300, 800, 340]},
    ],
}


class OcrTextLayerTest(unittest.TestCase):
    def test_a_scan_becomes_searchable_at_the_reported_positions(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "scan.pdf"
            output = Path(tmp) / "searchable.pdf"
            scan_pdf(source)

            self.assertEqual(extract_pdf_plain(source).strip(), "")
            stats = embed_ocr_text_layer(source, output, [OCR_PAGE])
            self.assertEqual(stats["lines_written"], 2)
            self.assertEqual(stats["skipped"], [])

            doc = fitz.open(output)
            try:
                page = doc[0]
                hits = page.search_for("隆婕妤")
                self.assertEqual(len(hits), 1)
                rect = hits[0]
                # The OCR line sat at y 200..240 of a 1684 tall render, so on an
                # 842pt page the ink band is y 100..120. A glyph box may run a
                # little past it — over-covering is the safe direction here —
                # but it must not drift onto a neighbouring line.
                self.assertLessEqual(rect.y0, 102)
                self.assertGreaterEqual(rect.y1, 119)
                self.assertGreater(rect.y0, 92)
                self.assertLess(rect.y1, 132)
                # Eleven characters into a line that spans x 80..520.
                self.assertGreater(rect.x0, 80)
                self.assertLess(rect.x1, 520)
                # A three character name must not swallow the whole line.
                self.assertLess(rect.width, (520 - 80) * 0.25)
            finally:
                doc.close()

    def test_the_added_text_is_invisible(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "scan.pdf"
            output = Path(tmp) / "searchable.pdf"
            scan_pdf(source)
            embed_ocr_text_layer(source, output, [OCR_PAGE])

            before = fitz.open(source)[0].get_pixmap(dpi=72).samples
            after = fitz.open(output)[0].get_pixmap(dpi=72).samples

            self.assertEqual(before, after, "an OCR layer must not change the page")

    def test_redaction_then_runs_through_the_ordinary_text_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "scan.pdf"
            searchable = Path(tmp) / "searchable.pdf"
            redacted = Path(tmp) / "redacted.pdf"
            scan_pdf(source)
            embed_ocr_text_layer(source, searchable, [OCR_PAGE])

            text = extract_pdf_plain(searchable)
            self.assertIn("隆婕妤", text)
            start = text.index("13800138000")
            mapping = RedactionMap(
                source_file="scan.pdf",
                items=[
                    EntityItem(
                        id="PHONE_0001",
                        original_text="13800138000",
                        redacted_text="{{电话_0001}}",
                        entity_type="PHONE",
                        source="regex",
                        confidence=1.0,
                        start=start,
                        end=start + len("13800138000"),
                    )
                ],
            )

            stats = export_redacted_pdf(searchable, redacted, mapping, mode="black_box")

            self.assertEqual(stats["applied"], 1)
            self.assertEqual(stats["missed"], [])
            self.assertNotIn("13800138000", extract_pdf_plain(redacted))
            # The rest of the line survives: the mask is not paragraph wide.
            self.assertIn("隆婕妤", extract_pdf_plain(redacted))

    def test_a_page_without_ocr_dimensions_is_reported_not_guessed(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "scan.pdf"
            output = Path(tmp) / "searchable.pdf"
            scan_pdf(source)

            stats = embed_ocr_text_layer(
                source, output, [{"width": 0, "height": 0, "lines": OCR_PAGE["lines"]}]
            )

            self.assertEqual(stats["lines_written"], 0)
            self.assertEqual(stats["skipped"], ["第1页缺少 OCR 页面尺寸"])


if __name__ == "__main__":
    unittest.main()
