from __future__ import annotations

import io
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

import fitz
from PIL import Image
from docx import Document
from docx.shared import Inches
from pptx import Presentation
from pptx.util import Inches as PptxInches


def _png_bytes(color: tuple[int, int, int], size: tuple[int, int] = (120, 60)) -> bytes:
    img = Image.new("RGB", size, color=color)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _preview_pdf_with_image(
    img_bytes: bytes,
    img_rect: fitz.Rect,
    *,
    page_width: float = 600.0,
    page_height: float = 800.0,
    extra_text: str = "",
) -> bytes:
    doc = fitz.open()
    try:
        page = doc.new_page(width=page_width, height=page_height)
        if extra_text:
            page.insert_text((36, 48), extra_text, fontname="china-ss", fontsize=14)
        page.insert_image(img_rect, stream=img_bytes)
        return doc.tobytes()
    finally:
        doc.close()


class OfficeRegionMediaTest(unittest.TestCase):
    def test_docx_text_only_region_does_not_corrupt_unrelated_image(self) -> None:
        from app.domain.models import RedactionMap, RegionItem
        from app.formats.docx.docx_io import export_redacted_docx
        from app.formats.office import office_preview_pdf

        img_bytes = _png_bytes((22, 118, 210))
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            source = tmp_dir / "body-image.docx"
            target = tmp_dir / "body-image_redacted.docx"

            doc = Document()
            doc.add_paragraph("顶部标题纯文字区域")
            doc.add_picture(io.BytesIO(img_bytes), width=Inches(2.5))
            doc.save(source)

            with zipfile.ZipFile(source, "r") as zin:
                orig_media = zin.read("word/media/image1.png")

            # Preview PDF shows page 1 WAS evaluated, and its image is only in the
            # bottom half (y=0.50..0.75), far away from the region box (y=0.02..0.12).
            fake_pdf = _preview_pdf_with_image(
                orig_media,
                fitz.Rect(120, 400, 360, 600),
                extra_text="顶部标题纯文字区域",
            )
            rmap = RedactionMap(
                source_file="body-image.docx",
                items=[],
                regions=[
                    RegionItem(
                        id="SEAL_1",
                        page=1,
                        bbox=(0.04, 0.02, 0.30, 0.12),
                        entity_type="SEAL",
                        source="seal-logo-candidate",
                        confidence=0.9,
                        confirmed=True,
                        recognized_text="Logo/图形",
                        coordinate_space="normalized",
                    )
                ],
                redaction_mode="placeholder",
            )

            with (
                patch.object(office_preview_pdf, "available", return_value=True),
                patch.object(office_preview_pdf, "preview_pdf", return_value=fake_pdf),
            ):
                export_redacted_docx(source, target, rmap)

            with zipfile.ZipFile(target, "r") as zout:
                self.assertEqual(zout.read("word/media/image1.png"), orig_media)
                self.assertNotIn("word/media/.szzz_media_map.json", zout.namelist())

    def test_pptx_region_masks_matched_slide_image_and_leaves_unmatched_untouched(self) -> None:
        from app.domain.models import RedactionMap, RegionItem
        from app.formats.office import office_preview_pdf
        from app.formats.pptx.pptx_io import export_pptx

        img_bytes = _png_bytes((220, 40, 40), size=(140, 90))
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            source = tmp_dir / "deck.pptx"
            masked = tmp_dir / "deck_masked.pptx"
            clean = tmp_dir / "deck_clean.pptx"

            prs = Presentation()
            slide = prs.slides.add_slide(prs.slide_layouts[6])
            slide.shapes.add_picture(
                io.BytesIO(img_bytes),
                PptxInches(1.0),
                PptxInches(1.0),
                width=PptxInches(2.5),
            )
            prs.save(source)

            with zipfile.ZipFile(source, "r") as zin:
                orig_media = zin.read("ppt/media/image1.png")

            fake_pdf = _preview_pdf_with_image(
                orig_media,
                fitz.Rect(72, 72, 252, 188),
                page_width=720.0,
                page_height=540.0,
            )
            rmap = RedactionMap(
                source_file="deck.pptx",
                items=[],
                regions=[
                    RegionItem(
                        id="LOGO_1",
                        page=1,
                        bbox=(0.08, 0.12, 0.36, 0.36),
                        entity_type="SEAL",
                        source="manual-region",
                        confidence=1.0,
                        confirmed=True,
                        recognized_text="Logo/图形",
                        coordinate_space="normalized",
                    )
                ],
                redaction_mode="black_box",
            )

            with (
                patch.object(office_preview_pdf, "available", return_value=True),
                patch.object(office_preview_pdf, "preview_pdf", return_value=fake_pdf),
            ):
                export_pptx(source, masked, rmap)

            with zipfile.ZipFile(masked, "r") as zmasked:
                self.assertNotEqual(zmasked.read("ppt/media/image1.png"), orig_media)
                self.assertFalse(
                    any(name.endswith(".szzz_media_map.json") for name in zmasked.namelist())
                )

            empty_map = RedactionMap(source_file="deck.pptx", items=[], regions=[])
            export_pptx(source, clean, empty_map)
            with zipfile.ZipFile(clean, "r") as zclean:
                self.assertEqual(zclean.read("ppt/media/image1.png"), orig_media)


if __name__ == "__main__":
    unittest.main()
