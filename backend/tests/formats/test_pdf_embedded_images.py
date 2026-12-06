"""Pictures inside text pages are read, and exported with their pixels removed."""
import importlib.util
import os
import tempfile
import unittest
from pathlib import Path

from app.domain.models import EntityItem, RedactionMap

try:
    import fitz
except ImportError:  # pragma: no cover
    fitz = None  # type: ignore[assignment]

HAS_OCR = fitz is not None and importlib.util.find_spec("rapidocr") is not None
PHONE = "13812345678"


def _picture_of_text(text: str) -> bytes:
    doc = fitz.open()
    page = doc.new_page(width=420, height=90)
    page.insert_text((20, 55), text, fontname="china-ss", fontsize=26)
    png = page.get_pixmap(dpi=150).tobytes("png")
    doc.close()
    return png


def _mixed_pdf(path: Path) -> None:
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 80), "附件：身份证复印件如下，请核对本人信息。", fontname="china-ss", fontsize=12)
    page.insert_image(fitz.Rect(72, 120, 492, 210), stream=_picture_of_text(f"联系电话 {PHONE}"))
    page.insert_image(fitz.Rect(500, 20, 530, 40), stream=_picture_of_text("LOGO"))
    doc.save(str(path))
    doc.close()


@unittest.skipUnless(HAS_OCR, "RapidOCR not installed")
class EmbeddedImageOcrTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.previous = {key: os.environ.get(key) for key in ("SZZZ_PARSE_CONFIG", "SZZZ_PARSE_ENGINE")}
        os.environ["SZZZ_PARSE_CONFIG"] = str(Path(self.tmp.name) / "parse.json")
        os.environ.pop("SZZZ_PARSE_ENGINE", None)
        from app.ocr.parse_settings import save_settings

        save_settings({"ocr_engine": "rapidocr"})

    def tearDown(self) -> None:
        for key, value in self.previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self.tmp.cleanup()

    def test_picture_text_is_extracted_and_blacked_out(self) -> None:
        import numpy as np

        from app.formats.pdf.pdf_io import extract_pdf_text
        from app.formats.pdf.pdf_redact import export_redacted_pdf
        from app.ocr.engines.rapidocr_client import _engine

        source = Path(self.tmp.name) / "mixed.pdf"
        output = Path(self.tmp.name) / "out.pdf"
        _mixed_pdf(source)

        text, meta = extract_pdf_text(source, enable_ocr=True)
        self.assertIn("身份证复印件", text)
        self.assertIn(PHONE, text)
        self.assertNotIn("intentionally omitted", text)
        self.assertEqual(meta["pages_using_ocr"], [])
        self.assertEqual(meta["pages_with_image_text"], [1])
        entry = meta["remote_ocr_pages"][0]
        self.assertEqual(len(entry["chars"]), len(entry["text"]))
        self.assertNotIn("LOGO", entry["text"])

        start = text.index(PHONE)
        item = EntityItem(
            id="p1", original_text=PHONE, redacted_text="【电话1】", entity_type="PHONE",
            source="regex", confidence=1.0, start=start, end=start + len(PHONE),
        )
        stats = export_redacted_pdf(
            source, output, RedactionMap(source_file="mixed.pdf", items=[item]),
            enable_ocr=True, remote_ocr_pages=meta["remote_ocr_pages"],
            source_text=text, mode="black_box",
        )
        self.assertEqual(stats["missed"], [])

        doc = fitz.open(output)
        try:
            pixmap = doc[0].get_pixmap(dpi=200, clip=fitz.Rect(72, 120, 492, 210))
        finally:
            doc.close()
        image = np.frombuffer(pixmap.samples, dtype=np.uint8).reshape(pixmap.height, pixmap.width, pixmap.n)[:, :, :3]
        seen = "".join(str(text) for text in (_engine()(image).txts or ()))
        self.assertIn("联系电话", seen)
        self.assertNotIn(PHONE, seen.replace(" ", ""))


if __name__ == "__main__":
    unittest.main()
