"""Page counters must describe completed work, including the slow last page."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.core.job_progress import reset_progress_sink, set_progress_sink
from app.domain.models import EntityItem, RedactionMap

try:
    import fitz
    from pypdf import PdfReader
except ImportError:
    fitz = None


@unittest.skipUnless(fitz is not None, "Install PDF dependencies")
class PdfProgressTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.source = Path(self.tmp.name) / "input.pdf"
        with fitz.open() as document:
            for _ in range(4):
                document.new_page().insert_text((72, 72), "Call 13800138000")
            document.save(self.source)
        self.events = []
        self.token = set_progress_sink(lambda *event: self.events.append(event))

    def tearDown(self):
        reset_progress_sink(self.token)
        self.tmp.cleanup()

    def test_page_check_does_not_count_the_current_page_before_it_finishes(self):
        from app.formats.pdf import pdf_io

        original = pdf_io._extract_page_text_pypdf

        def extract(reader, index):
            self.assertEqual(self.events[-1][:3], ("pdf_check", index, 4))
            return original(reader, index)

        with patch.object(pdf_io, "_extract_page_text_pypdf", side_effect=extract):
            with fitz.open(self.source) as document:
                actual = pdf_io._classify_pdf_pages(
                    PdfReader(self.source), document, 4, enable_ocr=False,
                    min_chars_per_page=1, rescan_invisible_text=False,
                )
        self.assertEqual(actual, ([0, 1, 2, 3], [], []))
        self.assertEqual(self.events[-1][:3], ("pdf_check", 4, 4))

    def test_export_reports_each_pass_and_file_generation_before_saving(self):
        from app.formats.pdf import pdf_redact

        output = Path(self.tmp.name) / "redacted.pdf"
        original_find = pdf_redact._find_page_hits
        original_apply = pdf_redact._apply_hits
        original_save = fitz.Document.save

        def find(page, *args, **kwargs):
            self.assertEqual(self.events[-1][:3], ("pdf_locate", page.number, 4))
            return original_find(page, *args, **kwargs)

        def apply(page, *args, **kwargs):
            self.assertEqual(self.events[-1][:3], ("pdf_redact", page.number, 4))
            return original_apply(page, *args, **kwargs)

        def save(document, *args, **kwargs):
            self.assertFalse(output.exists())
            self.assertEqual(self.events[-1][:3], ("pdf_write", 4, 4))
            return original_save(document, *args, **kwargs)

        item = EntityItem(id="phone", original_text="13800138000", redacted_text="PHONE_1",
                          entity_type="PHONE", source="regex", confidence=1.0, start=5, end=16)
        with patch.object(pdf_redact, "_find_page_hits", side_effect=find), \
                patch.object(pdf_redact, "_apply_hits", side_effect=apply), \
                patch.object(fitz.Document, "save", new=save):
            pdf_redact.export_redacted_pdf(
                self.source, output, RedactionMap(source_file="input.pdf", items=[item]),
            )
        self.assertTrue(output.read_bytes().startswith(b"%PDF"))
        self.assertNotIn("13800138000", pdf_redact.extract_pdf_plain(output))
        self.assertNotIn("done", [event[0] for event in self.events])

    def test_ocr_subset_counts_completed_pages_instead_of_page_numbers(self):
        from app.ocr.engines import rapidocr_client as ocr

        def recognize(engine, page, dpi):
            self.assertEqual(self.events[-1][:3], ("pdf_ocr", page.number // 2, 2))
            self.assertIn(f"{page.number + 1}/4 页", self.events[-1][3])
            return {"text": f"page {page.number + 1}"}

        with patch.object(ocr, "_engine", return_value=object()), \
                patch.object(ocr, "_recognize_page", side_effect=recognize), \
                patch.object(ocr, "_reclaim_memory"), \
                patch.dict(os.environ, {"SZZZ_BYPASS_MODEL_GATE_FOR_UNITTEST": "1"}):
            result = ocr.extract_local_file(self.source, pages=[2, 4])
        self.assertEqual(self.events[-1][:3], ("pdf_ocr", 2, 2))
        self.assertIn("4/4 页", self.events[-1][3])
        self.assertEqual(len(result["ocr_pages"]), 4)
        self.assertEqual(result["ocr_pages"][0], {})
        self.assertEqual(result["ocr_pages"][2], {})

    def test_mixed_invisible_ocr_scan_with_visible_page_number_still_triggers_ocr(self):
        from app.formats.pdf import pdf_io

        scan_path = Path(self.tmp.name) / "mixed-invisible-scan.pdf"
        with fitz.open() as doc:
            page = doc.new_page(width=595, height=842)
            pixmap = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 20, 20), 0)
            page.insert_image(fitz.Rect(0, 0, 595, 842), pixmap=pixmap)
            for i in range(10):
                page.insert_text((72, 100 + i * 24), f"合同条款第{i}条内容", render_mode=3)
            page.insert_text((500, 800), "5 / 14", render_mode=0)
            doc.save(scan_path)

        with fitz.open(scan_path) as doc:
            self.assertTrue(pdf_io._is_invisible_text_scan(doc, 0))
