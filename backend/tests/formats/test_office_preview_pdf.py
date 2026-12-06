from __future__ import annotations

import threading
import time
import unittest
from io import BytesIO
from unittest import mock

from docx import Document

from app.formats.office import office_preview_pdf as preview


def _docx_bytes(text: str) -> bytes:
    document = Document()
    document.add_paragraph(text)
    buffer = BytesIO()
    document.save(buffer)
    return buffer.getvalue()


class OfficePreviewPdfTest(unittest.TestCase):
    def setUp(self) -> None:
        preview._cache.clear()
        preview._cache_size = 0

    def test_rejects_unsupported_and_empty_files(self) -> None:
        with self.assertRaises(ValueError):
            preview.preview_pdf(b"%PDF-1.7", "a.pdf")
        with self.assertRaises(ValueError):
            preview.preview_pdf(b"", "a.docx")

    def test_reports_missing_libreoffice(self) -> None:
        with mock.patch.object(preview, "find_soffice", return_value=None):
            with self.assertRaises(preview.PreviewUnavailable):
                preview.preview_pdf(b"PK", "a.docx")

    def test_same_bytes_convert_once(self) -> None:
        calls = []

        def convert(raw, suffix, flight):
            calls.append(suffix)
            return b"%PDF-" + raw

        with mock.patch.object(preview, "available", return_value=True), mock.patch.object(preview, "_convert", side_effect=convert):
            first = preview.preview_pdf(b"one", "合同.docx")
            again = preview.preview_pdf(b"one", "另存的名字.docx")
            other = preview.preview_pdf(b"two", "合同.docx")
        self.assertEqual(first, again)
        self.assertNotEqual(first, other)
        self.assertEqual(calls, [".docx", ".docx"])

    def test_concurrent_requests_for_one_file_share_a_conversion(self) -> None:
        calls = []

        def convert(raw, suffix, flight):
            calls.append(suffix)
            time.sleep(0.2)
            return b"%PDF-x"

        results = []
        with mock.patch.object(preview, "available", return_value=True), mock.patch.object(preview, "_convert", side_effect=convert):
            threads = [threading.Thread(target=lambda: results.append(preview.preview_pdf(b"same", "a.pptx"))) for _ in range(4)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
        self.assertEqual(len(calls), 1)
        self.assertEqual(results, [b"%PDF-x"] * 4)

    def test_foreground_promotes_same_waiting_background_conversion(self):
        from concurrent.futures import ThreadPoolExecutor

        queued = threading.Event()
        calls = []
        wait = preview._capacity.wait

        def signal_wait(timeout=None):
            queued.set()
            return wait(timeout)

        def convert(raw, suffix, flight):
            with preview._conversion_slot(flight):
                calls.append(raw)
                return b"%PDF-promoted"

        def background():
            with preview.background_conversions():
                return preview.preview_pdf(b"shared", "batch.docx")

        with mock.patch.object(preview, "CONCURRENCY", 2), mock.patch.object(preview, "_free_slots", [0]), \
                mock.patch.object(preview, "available", return_value=True), \
                mock.patch.object(preview, "_convert", side_effect=convert), \
                mock.patch.object(preview._capacity, "wait", side_effect=signal_wait), ThreadPoolExecutor(2) as pool:
            batch = pool.submit(background)
            try:
                self.assertTrue(queued.wait(3))
                reader = pool.submit(preview.preview_pdf, b"shared", "selected.docx")
                self.assertEqual(reader.result(timeout=3), b"%PDF-promoted")
                self.assertEqual(batch.result(timeout=3), reader.result())
                self.assertEqual(calls, [b"shared"])
            finally:
                with preview._capacity:
                    preview._free_slots.append(1)
                    preview._capacity.notify_all()

    def test_retry_when_a_shared_failure_is_published_starts_a_new_conversion(self):
        retries = []
        def convert(raw, suffix, flight):
            if not retries:
                retries.append(None)
                flight.add_done_callback(lambda _: retries.append(preview.preview_pdf(raw, "retry.docx")))
                raise ValueError("temporary failure")
            return b"%PDF-retry"

        with mock.patch.object(preview, "available", return_value=True), mock.patch.object(preview, "_convert", side_effect=convert):
            with self.assertRaisesRegex(ValueError, "temporary failure"):
                preview.preview_pdf(b"retry-input", "first.docx")
        self.assertEqual(retries, [None, b"%PDF-retry"])

    def test_overlapping_reader_receives_uncacheable_success_from_same_conversion(self):
        results = []
        pdf = b"%PDF-too-large-for-this-cache"

        def convert(raw, suffix, flight):
            flight.add_done_callback(lambda _: results.append(preview.preview_pdf(raw, "same.docx")))
            return pdf

        with mock.patch.object(preview, "CACHE_BYTES", 16), mock.patch.object(preview, "available", return_value=True), \
                mock.patch.object(preview, "_convert", side_effect=convert) as converter:
            self.assertEqual(preview.preview_pdf(b"large", "first.docx"), pdf)
        self.assertEqual(converter.call_count, 1)
        self.assertEqual(results, [pdf])

    def test_cache_evicts_least_recently_used(self) -> None:
        with mock.patch.object(preview, "CACHE_BYTES", 100), mock.patch.object(preview, "available", return_value=True), \
                mock.patch.object(preview, "_convert", side_effect=lambda raw, suffix, flight: raw * 25):
            for name in (b"a", b"b", b"c", b"d", b"a", b"e"):
                preview.preview_pdf(name, "x.docx")
        self.assertLessEqual(preview._cache_size, 100)
        self.assertEqual(
            [key.split(".")[0] for key in preview._cache],
            [preview.hashlib.sha256(name).hexdigest() for name in (b"c", b"d", b"a", b"e")],
        )

    @unittest.skipUnless(preview.available(), "needs LibreOffice")
    def test_converts_a_real_docx(self) -> None:
        pdf = preview.preview_pdf(_docx_bytes("预览测试文本"), "预览.docx")
        self.assertTrue(pdf.startswith(b"%PDF"))


if __name__ == "__main__":
    unittest.main()
