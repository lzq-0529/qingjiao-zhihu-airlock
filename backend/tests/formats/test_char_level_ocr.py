"""Per-character OCR geometry: offsets become pixels by slicing, not guessing."""
import tempfile
import unittest
from pathlib import Path

import fitz

from app.domain.models import EntityItem, RedactionMap
from app.formats.pdf.ocr_text_layer import embed_ocr_text_layer
from app.formats.pdf.pdf_redact import _hits_from_remote_ocr, export_redacted_pdf, extract_pdf_plain


def char_page(text: str, *, left=100.0, top=200.0, cell=40.0, width=1190.0, height=1684.0):
    """One horizontal line where every character occupies its own cell."""
    chars = [
        {
            "c": char,
            "bbox": [left + cell * index, top, left + cell * (index + 1), top + cell],
            "line": 0,
        }
        for index, char in enumerate(text)
    ]
    return {
        "width": width,
        "height": height,
        "text": text,
        "lines": [{"text": text, "bbox": [left, top, left + cell * len(text), top + cell]}],
        "chars": chars,
    }


def blank_scan(path: Path) -> None:
    doc = fitz.open()
    try:
        doc.new_page(width=595, height=842)
        doc.save(path)
    finally:
        doc.close()


class CharacterGeometryTest(unittest.TestCase):
    def test_a_field_is_boxed_from_its_own_characters(self):
        page_data = char_page("甲方联系人张三乙方联系人李四")
        doc = fitz.open()
        try:
            page = doc.new_page(width=595, height=842)
            hits = _hits_from_remote_ocr(page, [("张三", "{{人名_0001}}")], page_data)
        finally:
            doc.close()

        self.assertEqual(len(hits), 1)
        rect = hits[0].rects[0]
        # Characters 5 and 6 of the line: remote x 300..380, page scale 0.5.
        self.assertAlmostEqual(rect.x0, 150, delta=0.5)
        self.assertAlmostEqual(rect.x1, 190, delta=0.5)
        self.assertAlmostEqual(rect.y0, 100, delta=0.5)
        self.assertAlmostEqual(rect.y1, 120, delta=0.5)

    def test_two_occurrences_get_two_separate_boxes(self):
        page_data = char_page("张三与李四与张三")
        doc = fitz.open()
        try:
            page = doc.new_page(width=595, height=842)
            hits = _hits_from_remote_ocr(page, [("张三", "{{人名_0001}}")], page_data)
        finally:
            doc.close()

        self.assertEqual(len(hits), 2)
        self.assertLess(hits[0].rects[0].x1, hits[1].rects[0].x0)

    def test_a_field_spanning_two_lines_yields_one_box_per_line(self):
        page_data = char_page("甲方张")
        page_data["chars"].append(
            {"c": "三", "bbox": [100.0, 300.0, 140.0, 340.0], "line": 1}
        )
        page_data["lines"].append({"text": "三", "bbox": [100.0, 300.0, 140.0, 340.0]})
        doc = fitz.open()
        try:
            page = doc.new_page(width=595, height=842)
            hits = _hits_from_remote_ocr(page, [("张三", "{{人名_0001}}")], page_data)
        finally:
            doc.close()

        self.assertEqual(len(hits), 1)
        self.assertEqual(len(hits[0].rects), 2, "one rect per OCR line, never a sliver")

    def test_character_boxes_drive_the_invisible_layer_and_the_blackout(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "scan.pdf"
            searchable = Path(tmp) / "searchable.pdf"
            redacted = Path(tmp) / "redacted.pdf"
            blank_scan(source)
            page_data = char_page("甲方联系人张三签署本合同")

            stats = embed_ocr_text_layer(source, searchable, [page_data])
            self.assertEqual(stats["skipped"], [])
            self.assertEqual(stats["lines_written"], len(page_data["chars"]))

            text = extract_pdf_plain(searchable)
            self.assertIn("张三", text)
            start = text.index("张三")
            mapping = RedactionMap(
                source_file="scan.pdf",
                items=[
                    EntityItem(
                        id="PERSON_0001",
                        original_text="张三",
                        redacted_text="{{人名_0001}}",
                        entity_type="PERSON",
                        source="probe",
                        confidence=1.0,
                        start=start,
                        end=start + 2,
                    )
                ],
            )

            result = export_redacted_pdf(
                searchable, redacted, mapping, source_text=text, mode="black_box"
            )

            self.assertEqual(result["missed"], [])
            after = extract_pdf_plain(redacted)
            self.assertNotIn("张三", after)
            self.assertIn("甲方联系人", after)
            self.assertIn("签署本合同", after)


if __name__ == "__main__":
    unittest.main()
