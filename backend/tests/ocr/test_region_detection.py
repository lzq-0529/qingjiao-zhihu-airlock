import math
import tempfile
import unittest
from pathlib import Path

try:
    import fitz
    import numpy  # noqa: F401
    from PIL import Image  # noqa: F401
except ImportError:
    fitz = None


@unittest.skipUnless(fitz is not None, "PyMuPDF, Pillow and NumPy required")
class SealRegionDetectionTest(unittest.TestCase):
    def _write_pdf(self, path: Path, *, red: bool) -> None:
        doc = fitz.open()
        page = doc.new_page(width=600, height=800)
        color = (0.9, 0.05, 0.05) if red else (0.05, 0.05, 0.05)
        page.draw_circle((420, 610), 52, color=color, width=8)
        page.draw_line((382, 610), (458, 610), color=color, width=7)
        page.draw_line((420, 572), (420, 648), color=color, width=7)
        doc.save(path)
        doc.close()

    def test_red_seal_is_returned_as_an_applied_redaction(self):
        from app.ocr.region_detection import detect_seal_regions

        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "red-seal.pdf"
            self._write_pdf(source, red=True)
            result = detect_seal_regions(source)

        self.assertFalse(result["requires_confirmation"])
        self.assertEqual(result["pages_scanned"], 1)
        self.assertTrue(result["regions"])
        region = result["regions"][0]
        self.assertTrue(region["confirmed"])
        self.assertEqual(region["entity_type"], "SEAL")
        self.assertEqual(region["coordinate_space"], "normalized")
        self.assertTrue(all(0 <= value <= 1 for value in region["bbox"]))

    def _write_black_seal_pdf(self, path: Path) -> None:
        doc = fitz.open()
        page = doc.new_page(width=600, height=800)
        color = (0.05, 0.05, 0.05)
        center = (420, 610)
        page.draw_circle(center, 52, color=color, width=4)
        font = fitz.Font("cjk")
        for index, char in enumerate("北京示范科技有限公司"):
            angle = math.radians(-205 + index * 23)
            writer = fitz.TextWriter(page.rect, color=color)
            writer.append(
                (center[0] + 38 * math.cos(angle) - 5, center[1] + 38 * math.sin(angle) + 4),
                char,
                font=font,
                fontsize=10,
            )
            writer.write_text(page)
        doc.save(path)
        doc.close()

    def test_black_seal_is_found_by_its_ring_and_inner_text(self):
        from app.ocr.region_detection import detect_seal_regions

        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "black-seal.pdf"
            self._write_black_seal_pdf(source)
            result = detect_seal_regions(source)

        self.assertEqual(len(result["regions"]), 1)
        region = result["regions"][0]
        self.assertEqual(region["source"], "seal-ring-candidate")
        self.assertTrue(region["confirmed"])
        x0, y0, x1, y1 = region["bbox"]
        self.assertTrue(x0 < 420 / 600 < x1 and y0 < 610 / 800 < y1)

    def test_black_cross_graphic_is_not_a_seal(self):
        from app.ocr.region_detection import detect_seal_regions

        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "black-graphic.pdf"
            self._write_pdf(source, red=False)
            result = detect_seal_regions(source)

        self.assertEqual(result["regions"], [])

    def test_detected_seal_is_blackened_in_exported_pdf(self):
        from app.domain.models import RedactionMap
        from app.formats.pdf.pdf_redact import export_redacted_pdf
        from app.ocr.region_detection import detect_seal_regions

        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "red-seal.pdf"
            output = Path(tmp) / "redacted.pdf"
            self._write_pdf(source, red=True)
            detected = detect_seal_regions(source)
            redaction_map = RedactionMap.from_dict(
                {
                    "source_file": source.name,
                    "source_binary_digest": detected["source_binary_digest"],
                    "redaction_mode": "black_box",
                    "items": [],
                    "regions": detected["regions"],
                }
            )

            stats = export_redacted_pdf(
                source,
                output,
                redaction_map,
                mode="black_box",
            )
            rendered = fitz.open(output)
            try:
                pixmap = rendered[0].get_pixmap(alpha=False)
                region = detected["regions"][0]
                x0, y0, x1, y1 = region["bbox"]
                center_x = round(((x0 + x1) / 2) * pixmap.width)
                center_y = round(((y0 + y1) / 2) * pixmap.height)
                offset = (center_y * pixmap.width + center_x) * pixmap.n
                pixel = pixmap.samples[offset : offset + 3]
            finally:
                rendered.close()

        self.assertEqual(stats["region_applied"], 1)
        self.assertEqual(pixel, b"\x00\x00\x00")

    def test_red_logos_and_ui_diagrams_are_rejected(self):
        from app.ocr.region_detection import detect_seal_regions

        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "red-logos-and-ui.pdf"
            doc = fitz.open()
            page = doc.new_page(width=800, height=600)
            red = (0.85, 0.15, 0.15)
            white = (1.0, 1.0, 1.0)
            # 1) Top-left solid red circular logo with white vertical cutouts (CITIC-style emblem)
            page.draw_circle((80, 60), 28, color=red, fill=red)
            for dx in (-12, 0, 12):
                page.draw_line((80 + dx, 36), (80 + dx, 84), color=white, width=4)
            # 2) Solid red UI diagram box with rounded corners
            page.draw_rect(fitz.Rect(120, 320, 260, 410), color=red, fill=red)
            # 3) Hollow red plus sign outline (no central ink)
            page.draw_rect(fitz.Rect(290, 345, 340, 385), color=red, width=2)
            # 4) Empty dashed red frame
            page.draw_rect(fitz.Rect(120, 430, 260, 500), color=red, width=2)
            doc.save(source)
            doc.close()

            result = detect_seal_regions(source)

        self.assertEqual(result["regions"], [])

    def test_square_personal_seal_and_circular_seal_have_distinct_labels(self):
        from app.ocr.region_detection import detect_seal_regions

        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "contract-seals.pdf"
            doc = fitz.open()
            page = doc.new_page(width=600, height=800)
            red = (0.88, 0.08, 0.08)
            # Circular official seal
            page.draw_circle((220, 520), 54, color=red, width=6)
            page.draw_line((182, 520), (258, 520), color=red, width=6)
            page.draw_line((220, 482), (220, 558), color=red, width=6)
            # Square personal seal (法人章) next to it
            rect = fitz.Rect(340, 560, 396, 616)
            page.draw_rect(rect, color=red, width=4)
            font = fitz.Font("cjk")
            for pos, ch in (((348, 582), "张"), ((372, 582), "三"), ((348, 608), "之"), ((372, 608), "印")):
                writer = fitz.TextWriter(page.rect, color=red)
                writer.append(pos, ch, font=font, fontsize=16)
                writer.write_text(page)
            doc.save(source)
            doc.close()

            result = detect_seal_regions(source)

        labels = {region["recognized_text"] for region in result["regions"]}
        self.assertIn("圆形公章", labels)
        self.assertIn("方形印章", labels)

    def test_overlapping_signature_on_seal_and_overlapping_square_chop_are_all_detected(self):
        from app.ocr.region_detection import detect_seal_regions

        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "overlap-seal-sig-chop.pdf"
            doc = fitz.open()
            page = doc.new_page(width=600, height=800)
            red = (0.88, 0.08, 0.08)
            black = (0.08, 0.08, 0.08)
            font = fitz.Font("cjk")

            # 1) Cursive black signature stamped over by a circular red seal
            sig_pts = [(205, 572), (222, 544), (235, 576), (252, 546), (268, 574), (288, 550), (302, 568)]
            for idx in range(len(sig_pts) - 1):
                page.draw_line(sig_pts[idx], sig_pts[idx + 1], color=black, width=2.8)
            page.draw_circle((240, 560), 54, color=red, width=5)
            page.draw_line((200, 560), (280, 560), color=red, width=5)
            page.draw_line((240, 520), (240, 600), color=red, width=5)

            # 2) Square personal chop overlapping the right edge of another circular official seal
            page.draw_circle((420, 560), 54, color=red, width=5)
            page.draw_line((380, 560), (460, 560), color=red, width=5)
            page.draw_line((420, 520), (420, 600), color=red, width=5)
            rect = fitz.Rect(450, 570, 504, 624)
            page.draw_rect(rect, color=red, width=4)
            for pos, ch in (((458, 592), "李"), ((482, 592), "四"), ((458, 616), "之"), ((482, 616), "印")):
                writer = fitz.TextWriter(page.rect, color=red)
                writer.append(pos, ch, font=font, fontsize=15)
                writer.write_text(page)

            doc.save(source)
            doc.close()

            result = detect_seal_regions(source)

        labels = [region["recognized_text"] for region in result["regions"]]
        self.assertEqual(labels.count("圆形公章"), 2)
        self.assertNotIn("方形印章", labels)
        self.assertNotIn("椭圆印章", labels)
        self.assertIn("手写签名", labels)

    def test_qrcode_detection_and_cross_page_similar_logo_matching(self):
        from app.ocr.region_detection import detect_seal_regions, match_similar_regions

        def draw_finder(page, x, y, size=18):
            black = (0.05, 0.05, 0.05)
            white = (1.0, 1.0, 1.0)
            page.draw_rect(fitz.Rect(x, y, x + size, y + size), color=black, fill=black)
            inset1 = size * 0.18
            page.draw_rect(fitz.Rect(x + inset1, y + inset1, x + size - inset1, y + size - inset1), color=white, fill=white)
            inset2 = size * 0.34
            page.draw_rect(fitz.Rect(x + inset2, y + inset2, x + size - inset2, y + size - inset2), color=black, fill=black)

        def draw_logo(page, x, y):
            blue = (0.12, 0.35, 0.82)
            gold = (0.92, 0.65, 0.10)
            page.draw_rect(fitz.Rect(x, y, x + 48, y + 32), color=blue, fill=blue)
            page.draw_circle((x + 16, y + 16), 9, color=gold, fill=gold)
            page.draw_line((x + 30, y + 8), (x + 42, y + 24), color=(1, 1, 1), width=3)

        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "qr-and-logo.pdf"
            doc = fitz.open()
            for page_idx in range(3):
                p = doc.new_page(width=600, height=800)
                # Repeating header Logo on all 3 pages
                draw_logo(p, 48, 36)
                if page_idx == 0:
                    # Also a second Logo on page 1 footer, plus a QR code on page 1 top-right
                    draw_logo(p, 480, 720)
                    draw_finder(p, 460, 40, 18)
                    draw_finder(p, 504, 40, 18)
                    draw_finder(p, 460, 84, 18)
            doc.save(source)
            doc.close()

            detected = detect_seal_regions(source)
            qr_regions = [r for r in detected["regions"] if r["recognized_text"] == "二维码"]
            self.assertEqual(len(qr_regions), 1)
            self.assertEqual(qr_regions[0]["page"], 1)

            matched = match_similar_regions(
                source,
                page=1,
                bbox=[44 / 600, 32 / 800, 100 / 600, 72 / 800],
                label="Logo/图形",
            )
            self.assertEqual(matched["count"], 4)
            pages_hit = [r["page"] for r in matched["regions"]]
            self.assertEqual(pages_hit.count(1), 2)
            self.assertIn(2, pages_hit)
            self.assertIn(3, pages_hit)

    def test_colored_header_text_is_not_flagged_as_logo_candidate(self):
        from app.ocr.region_detection import detect_seal_regions

        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "colored-header-text.pdf"
            doc = fitz.open()
            font = fitz.Font("cjk")
            for page_idx in range(3):
                p = doc.new_page(width=600, height=800)
                for text, x, color in (
                    ("模块二 方案", 36, (0.05, 0.35, 0.85)),
                    ("项目重点", 470, (0.85, 0.12, 0.12)),
                ):
                    writer = fitz.TextWriter(p.rect, color=color)
                    writer.append((x, 42), text, font=font, fontsize=16)
                    writer.write_text(p)
                body = fitz.TextWriter(p.rect, color=(0.1, 0.1, 0.1))
                body.append((60, 160), f"第{page_idx + 1}页正文内容", font=font, fontsize=12)
                body.write_text(p)
            doc.save(source)
            doc.close()

            detected = detect_seal_regions(source)

        logo_regions = [
            r for r in detected["regions"] if r["source"] == "seal-logo-candidate"
        ]
        self.assertEqual(logo_regions, [])

    def test_embedded_corner_image_logo_across_pages_is_still_detected(self):
        import io
        from app.ocr.region_detection import detect_seal_regions

        img = Image.new("RGB", (80, 48), color=(18, 86, 178))
        for x in range(40, 80):
            for y in range(48):
                img.putpixel((x, y), (242, 180, 32))
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        png_bytes = buf.getvalue()

        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "embedded-logo.pdf"
            doc = fitz.open()
            for _ in range(2):
                p = doc.new_page(width=600, height=800)
                p.insert_image(fitz.Rect(36, 24, 120, 72), stream=png_bytes)
            doc.save(source)
            doc.close()

            detected = detect_seal_regions(source)

        logo_regions = [
            r for r in detected["regions"] if r["source"] == "seal-logo-candidate"
        ]
        self.assertEqual(len(logo_regions), 2)
        self.assertEqual([r["page"] for r in logo_regions], [1, 2])


if __name__ == "__main__":
    unittest.main()
