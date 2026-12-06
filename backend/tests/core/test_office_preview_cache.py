"""Office font fixes invalidate derived PDFs and browser URLs, keeping Word bytes intact."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from app.formats.office import office_preview_pdf as preview
from app.services import document_service as docs


class OfficePreviewCacheTest(unittest.TestCase):
    def test_old_preview_is_regenerated_once_without_changing_the_word_file(self):
        with TemporaryDirectory() as work:
            root = Path(work)
            source = root / "sample.docx"
            source.write_bytes(b"original Word file")
            doc = SimpleNamespace(name="sample.docx", workspace_json="{}", user_id="u", id="d")
            old = root / f"cache-officeSourcePdf-{docs.blob_version(source)}.pdf"
            old.write_bytes(b"old preview with missing Chinese glyphs")
            later = old.with_name("cache-officeSourcePdf-added-during-conversion.pdf")
            replaced = old.with_name("cache-officeSourcePdf-replaced-during-conversion.pdf")
            replaced.write_bytes(b"earlier revision")

            def convert_bytes(*args):
                later.write_bytes(b"later publication")
                temp = replaced.with_suffix(".tmp")
                temp.write_bytes(b"published again")
                temp.replace(replaced)
                return b"%PDF-new-preview"

            with patch.object(preview, "available", return_value=True), \
                    patch.object(preview, "preview_pdf", side_effect=convert_bytes) as convert, \
                    patch.object(docs, "_office_source_blob_path", return_value=(source, source.name)), \
                    patch.object(docs.storage, "document_file", side_effect=lambda user, doc, name: root / name):
                first = docs.linked_blob_file(doc, "officeSourcePdf")
                again = docs.linked_blob_file(doc, "officeSourcePdf")
                self.assertEqual(first, again)
                self.assertEqual(first.read_bytes(), b"%PDF-new-preview")
                self.assertEqual(convert.call_count, 1)
                self.assertFalse(old.exists())
                self.assertEqual(later.read_bytes(), b"later publication")
                self.assertEqual(replaced.read_bytes(), b"published again")
                self.assertEqual(source.read_bytes(), b"original Word file")

    def test_unrelated_document_and_variant_can_publish_while_another_key_is_locked(self):
        first = SimpleNamespace(user_id="u", id="one")
        second = SimpleNamespace(user_id="u", id="two")
        with docs._preview_publish_lock(first, "officeSourcePdf"):
            same = docs._preview_publish_lock(first, "officeSourcePdf")
            self.assertFalse(same.acquire(blocking=False))
            for doc, key in ((second, "officeSourcePdf"), (first, "officeRedactedPdf")):
                other = docs._preview_publish_lock(doc, key)
                self.assertTrue(other.acquire(blocking=False))
                other.release()

    def test_renderer_version_updates_both_source_and_redacted_preview_urls(self):
        with TemporaryDirectory() as work:
            source = Path(work) / "sample.docx"
            source.write_bytes(b"Word file")
            doc = SimpleNamespace(name=source.name, id="d")
            with patch.object(preview, "available", return_value=True), \
                    patch.object(docs, "_office_source_blob_path", return_value=(source, source.name)):
                with patch.object(preview, "RENDER_VERSION", "old-renderer"):
                    old = docs._blob_links(doc, {})
                with patch.object(preview, "RENDER_VERSION", "new-renderer"):
                    new = docs._blob_links(doc, {})
                for key in ("officeSourcePdf", "officeRedactedPdf"):
                    self.assertNotEqual(old[key], new[key])
                    self.assertTrue(new[key].endswith("-new-renderer"))


if __name__ == "__main__":
    unittest.main()
