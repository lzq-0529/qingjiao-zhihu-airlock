"""OCR of a scan returns Markdown; fields must not inherit its markup."""
import unittest

import fitz

from app.domain.models import EntityItem
from app.ocr.engines.paddleocr_client import _ocr_pages_from_jsonl
from app.formats.pdf.pdf_redact import _hits_from_remote_ocr
from app.recognition.redactor import finalize_entities


def model_item(text: str, start: int, entity_type: str = "PERSON") -> EntityItem:
    return EntityItem(
        id="",
        original_text=text,
        redacted_text="",
        entity_type=entity_type,
        source="modelscope-raner",
        confidence=0.9,
        start=start,
        end=start + len(text),
    )


class MarkdownSpanTest(unittest.TestCase):
    def test_a_latex_underlined_name_keeps_only_the_name(self):
        text = "乙方接受甲方的聘请，指派 $ \\underline{\\text{隆婕妤}} $ 律师担任。"
        marked = "$ \\underline{\\text{隆婕妤}} $"
        start = text.index(marked)

        items = finalize_entities([model_item(marked, start)], text=text)

        self.assertEqual([item.original_text for item in items], ["隆婕妤"])
        found = items[0]
        self.assertEqual(text[found.start : found.end], "隆婕妤")

    def test_a_table_markup_span_is_dropped_rather_than_masked(self):
        cell = '</td></tr><tr><td colspan="2">服务时间：</td></tr>'
        text = f"附表{cell}结束"

        items = finalize_entities(
            [model_item(cell, text.index(cell), "ORGANIZATION")], text=text
        )

        self.assertEqual(items, [])

    def test_a_dollar_amount_is_left_alone(self):
        text = "合同总价 $1,200.00 元整。"
        items = finalize_entities(
            [model_item("$1,200.00", text.index("$1,200.00"), "MONEY")], text=text
        )

        self.assertEqual([item.original_text for item in items], ["$1,200.00"])


class RemoteOcrLineTest(unittest.TestCase):
    def _page(self):
        return fitz.open()  # caller adds the page

    def test_recognition_lines_are_kept_alongside_paragraph_blocks(self):
        raw = (
            '{"result": {"layoutParsingResults": [{"prunedResult": {'
            '"page_size": [1190, 1684],'
            '"parsing_res_list": [{"block_content": "甲方：张三\\n乙方：李四",'
            ' "block_bbox": [100, 200, 500, 300]}],'
            '"rec_texts": ["甲方：张三", "乙方：李四"],'
            '"rec_boxes": [[100, 200, 500, 250], [100, 250, 500, 300]]'
            "}}]}}"
        )

        pages = _ocr_pages_from_jsonl(raw)

        self.assertEqual(len(pages), 1)
        self.assertEqual(len(pages[0]["blocks"]), 1)
        self.assertEqual(
            [line["text"] for line in pages[0]["lines"]], ["甲方：张三", "乙方：李四"]
        )

    def test_a_field_is_boxed_from_its_own_line_not_the_paragraph(self):
        remote_page = {
            "width": 1190,
            "height": 1684,
            "blocks": [
                {"text": "甲方：张三\n乙方：李四", "bbox": [100, 200, 500, 300]}
            ],
            "lines": [
                {"text": "甲方：张三", "bbox": [100, 200, 500, 250]},
                {"text": "乙方：李四", "bbox": [100, 250, 500, 300]},
            ],
        }
        doc = fitz.open()
        try:
            page = doc.new_page(width=595, height=842)
            hits = _hits_from_remote_ocr(page, [("李四", "{{人名_0001}}")], remote_page)
        finally:
            doc.close()

        self.assertEqual(len(hits), 1)
        rect = hits[0].rects[0]
        # Second line only: 250..300 remote maps to 125..150 on the page.
        self.assertAlmostEqual(rect.y0, 125, delta=1)
        self.assertAlmostEqual(rect.y1, 150, delta=1)
        # Last two of five characters, not the whole line.
        self.assertGreater(rect.x0, 50 + 200 * 0.5)
        self.assertAlmostEqual(rect.x1, 250, delta=1)


if __name__ == "__main__":
    unittest.main()
