"""User-drawn PDF boxes resolve to source-text field ranges."""
import tempfile
import unittest
from pathlib import Path

import fitz

from app.formats.pdf.pdf_region_text import text_ranges_at_region


def blank_pdf(path: Path, width=595, height=842) -> None:
    doc = fitz.open()
    try:
        doc.new_page(width=width, height=height)
        doc.save(path)
    finally:
        doc.close()


OCR_PAGE = {
    "width": 1190,
    "height": 1684,
    "text": "甲方联系人张三签署本合同",
    "lines": [
        {
            "text": "甲方联系人张三签署本合同",
            "bbox": [100, 200, 580, 240],
        }
    ],
    "chars": [
        {
            "c": char,
            "bbox": [100 + 40 * index, 200, 140 + 40 * index, 240],
            "line": 0,
        }
        for index, char in enumerate("甲方联系人张三签署本合同")
    ],
}


class PdfRegionTextTest(unittest.TestCase):
    def test_a_box_over_ocr_chars_returns_the_source_span(self):
        source = "前文甲方联系人张三签署本合同后文"
        # Characters 张三 sit at remote x 300..380 of 1190 → ~0.252..0.319
        ranges = text_ranges_at_region(
            page=1,
            bbox=[0.25, 0.11, 0.33, 0.15],
            source_text=source,
            remote_ocr_pages=[OCR_PAGE],
        )
        self.assertEqual(len(ranges), 1)
        self.assertEqual(ranges[0]["original_text"], "张三")
        self.assertEqual(source[ranges[0]["start"] : ranges[0]["end"]], "张三")
        self.assertEqual(ranges[0]["page"], 1)

    def test_a_loose_box_returns_the_ink_position_not_the_drawn_box(self):
        ranges = text_ranges_at_region(
            page=1,
            bbox=[0.24, 0.10, 0.335, 0.16],
            source_text="前文甲方联系人张三签署本合同后文",
            remote_ocr_pages=[OCR_PAGE],
        )
        self.assertEqual(len(ranges), 1)
        x0, y0, x1, y1 = ranges[0]["bbox"]
        self.assertAlmostEqual(x0, 300 / 1190)
        self.assertAlmostEqual(x1, 380 / 1190)
        self.assertAlmostEqual(y0, 200 / 1684)
        self.assertAlmostEqual(y1, 240 / 1684)

    def test_a_repeated_two_character_name_maps_to_every_occurrence(self):
        source = "甲方联系人张三签署本合同。张三负责验收，由张三签字。"
        ranges = text_ranges_at_region(
            page=1,
            bbox=[0.25, 0.11, 0.33, 0.15],
            source_text=source,
            remote_ocr_pages=[OCR_PAGE],
        )
        self.assertEqual([source[item["start"]:item["end"]] for item in ranges], ["张三"] * 3)
        self.assertFalse(any("bbox" in item for item in ranges))

    def test_a_box_with_no_ink_returns_nothing(self):
        ranges = text_ranges_at_region(
            page=1,
            bbox=[0.8, 0.8, 0.9, 0.9],
            source_text="甲方联系人张三签署本合同",
            remote_ocr_pages=[OCR_PAGE],
        )
        self.assertEqual(ranges, [])

    def test_colon_only_snippet_does_not_explode_across_the_document(self):
        source = "名称：张三\n电话：13800138000\n地址：重庆"
        page = {
            "width": 1000,
            "height": 1000,
            "chars": [{"c": "：", "bbox": [100, 100, 120, 130], "line": 0}],
        }
        ranges = text_ranges_at_region(
            page=1,
            bbox=[0.09, 0.09, 0.13, 0.14],
            source_text=source,
            remote_ocr_pages=[page],
        )
        self.assertEqual(ranges, [])

    def test_born_digital_clip_uses_the_pdf_text_layer(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "born.pdf"
            doc = fitz.open()
            try:
                page = doc.new_page(width=595, height=842)
                writer = fitz.TextWriter(page.rect)
                font = fitz.Font("china-ss")
                writer.append(fitz.Point(72, 120), "委托人张三签字", font=font, fontsize=14)
                writer.write_text(page)
                doc.save(path)
            finally:
                doc.close()
            source = "委托人张三签字"
            ranges = text_ranges_at_region(
                pdf_path=path,
                page=1,
                bbox=[0.08, 0.10, 0.45, 0.18],
                source_text=source,
                remote_ocr_pages=[],
            )
            self.assertTrue(ranges)
            self.assertIn("张三", ranges[0]["original_text"])

    def test_cross_line_drag_selects_wrapped_field_in_reading_order(self):
        line1 = "甲方（委托人）：北京星河科技有"
        line2 = "限公司（以下简称甲方）"
        page = {
            "width": 1000,
            "height": 1000,
            "chars": [
                *[
                    {"c": ch, "bbox": [100 + 40 * i, 200, 140 + 40 * i, 230], "line": 0}
                    for i, ch in enumerate(line1)
                ],
                *[
                    {"c": ch, "bbox": [100 + 40 * i, 250, 140 + 40 * i, 280], "line": 1}
                    for i, ch in enumerate(line2)
                ],
            ],
        }
        # Start at "北" on line 1 (x = 100 + 8*40 = 420 -> 0.43), end at "司" on line 2 (x = 100 + 2*40 + 40 = 220 -> 0.21)
        start_pt = [0.43, 0.215]
        end_pt = [0.21, 0.265]
        bbox = [min(start_pt[0], end_pt[0]), start_pt[1], max(start_pt[0], end_pt[0]), end_pt[1]]
        source = "甲方（委托人）：北京星河科技有\n限公司（以下简称甲方）"
        ranges = text_ranges_at_region(
            page=1,
            bbox=bbox,
            source_text=source,
            remote_ocr_pages=[page],
            start_point=start_pt,
            end_point=end_pt,
        )
        self.assertEqual(len(ranges), 1)
        self.assertEqual(ranges[0]["original_text"], "北京星河科技有\n限公司")
        self.assertEqual(len(ranges[0]["bboxes"]), 2)


if __name__ == "__main__":
    unittest.main()
