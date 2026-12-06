from __future__ import annotations

import base64
import tempfile
import unittest
import hashlib
from pathlib import Path
from unittest.mock import patch

from app.domain.models import EntityItem, RedactionMap, RegionItem

try:
    import fitz
except ImportError:
    fitz = None  # type: ignore[assignment]


def _pdf_deps_installed() -> bool:
    return fitz is not None  # type: ignore[truthy-function]


def _item(original: str, token: str, entity_type: str = "PHONE") -> EntityItem:
    return EntityItem(
        id=f"{entity_type}-{original}",
        original_text=original,
        redacted_text=token,
        entity_type=entity_type,
        source="regex",
        confidence=1.0,
        start=0,
        end=len(original),
    )


@unittest.skipUnless(_pdf_deps_installed(), "Install PDF deps: pip install -r requirements-pdf.txt")
class PdfInPlaceRedactionTest(unittest.TestCase):
    def _write_text_pdf(self, path: Path, text: str) -> None:
        doc = fitz.open()
        try:
            page = doc.new_page()
            page.insert_text((72, 120), text, fontname="china-ss", fontsize=12)
            doc.save(str(path))
        finally:
            doc.close()

    def test_pdf_payload_defaults_to_the_shared_restorable_placeholder(self) -> None:
        from app.services.engine import redact_pdf_payload

        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "默认方式.pdf"
            self._write_text_pdf(source, "电话13800138000")
            result = redact_pdf_payload(
                {
                    "filename": source.name,
                    "file_base64": base64.b64encode(source.read_bytes()).decode(),
                    "enable_raner": False,
                    "enable_ocr": False,
                    "entity_types": ["PHONE"],
                }
            )

            self.assertEqual(
                result["redaction_map"]["redaction_mode"],
                "placeholder",
            )
            self.assertTrue(result["restorable"])
            self.assertTrue(result["filename"].endswith("_脱敏.pdf"))

    def test_replaces_text_on_original_pdf_and_keeps_pdf_suffix(self) -> None:
        from app.formats.pdf.pdf_redact import export_redacted_pdf, extract_pdf_plain, restore_pdf

        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "推介.pdf"
            redacted = Path(tmp) / "推介_脱敏.pdf"
            restored = Path(tmp) / "推介_还原.pdf"
            self._write_text_pdf(source, "联系人李四，电话13800138000。")
            redaction_map = RedactionMap(
                source_file="推介.pdf",
                items=[
                    _item("李四", "【人名1】", "PERSON"),
                    _item("13800138000", "【电话1】", "PHONE"),
                ],
            )

            stats = export_redacted_pdf(source, redacted, redaction_map)
            text = extract_pdf_plain(redacted)

            self.assertGreaterEqual(stats["applied"], 1)
            self.assertTrue(redacted.read_bytes().startswith(b"%PDF"))
            self.assertIn("【电话1】", text)
            self.assertNotIn("13800138000", text)
            self.assertIn("【人名1】", text)
            self.assertNotIn("李四", text)

            restore_pdf(redacted, restored, redaction_map)
            restored_text = extract_pdf_plain(restored)
            self.assertIn("13800138000", restored_text)
            self.assertIn("李四", restored_text)
            self.assertNotIn("【电话1】", restored_text)

    def test_alias_token_restores_pdf_occurrences_in_document_order(self) -> None:
        from dataclasses import replace
        from app.formats.pdf.pdf_redact import export_redacted_pdf, extract_pdf_plain, restore_pdf

        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "alias.pdf"
            redacted = Path(tmp) / "alias_redacted.pdf"
            restored = Path(tmp) / "alias_restored.pdf"
            self._write_text_pdf(source, "中信信托 信智协同")
            redaction_map = RedactionMap(
                source_file="alias.pdf",
                items=[
                    replace(_item("中信信托", "【机构14】", "ORGANIZATION"), start=0, end=4),
                    replace(_item("信智协同", "【机构14】", "ORGANIZATION"), start=5, end=9),
                ],
            )

            export_redacted_pdf(source, redacted, redaction_map)
            restore_pdf(redacted, restored, redaction_map)
            restored_text = extract_pdf_plain(restored)

            self.assertIn("中信信托", restored_text)
            self.assertIn("信智协同", restored_text)
            self.assertLess(restored_text.index("中信信托"), restored_text.index("信智协同"))
            self.assertNotIn("【机构14】", restored_text)

    def test_repeated_unique_token_restores_every_pdf_occurrence(self) -> None:
        from app.formats.pdf.pdf_redact import extract_pdf_plain, restore_pdf

        with tempfile.TemporaryDirectory() as tmp:
            redacted = Path(tmp) / "repeated_redacted.pdf"
            restored = Path(tmp) / "repeated_restored.pdf"
            token = "{{电话_0001}}"
            self._write_text_pdf(redacted, f"{token} {token}")
            redaction_map = RedactionMap(
                source_file="repeated.pdf",
                items=[_item("13800138000", "【电话1】")],
            )

            stats = restore_pdf(redacted, restored, redaction_map)
            restored_text = extract_pdf_plain(restored)

            self.assertEqual(stats["applied"], 2)
            self.assertEqual(restored_text.count("13800138000"), 2)
            self.assertNotIn(token, restored_text)

    def test_matches_phone_even_when_pdf_glyphs_have_spaces(self) -> None:
        from app.formats.pdf.pdf_redact import export_redacted_pdf, extract_pdf_plain

        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "spaced.pdf"
            output = Path(tmp) / "spaced_redacted.pdf"
            self._write_text_pdf(source, "电话138 0013 8000")
            redaction_map = RedactionMap(
                source_file="spaced.pdf",
                items=[_item("13800138000", "【电话1】")],
            )

            export_redacted_pdf(source, output, redaction_map)
            text = extract_pdf_plain(output)
            self.assertIn("【电话1】", text)
            self.assertNotIn("13800138000", "".join(text.split()))

    def test_ocr_boxes_cover_scanned_hits(self) -> None:
        from app.formats.pdf import pdf_redact

        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "scan.pdf"
            output = Path(tmp) / "scan_redacted.pdf"
            self._write_text_pdf(source, "封面")
            redaction_map = RedactionMap(
                source_file="scan.pdf",
                items=[_item("中信信托", "【机构1】", "ORGANIZATION")],
            )
            boxes = [
                {
                    "text": "中信信托有限责任公司",
                    "x_min": 72.0,
                    "x_max": 220.0,
                    "y_min": 100.0,
                    "y_max": 116.0,
                }
            ]
            with patch("app.formats.pdf.pdf_io.ocr_page_boxes", return_value=boxes):
                stats = pdf_redact.export_redacted_pdf(
                    source, output, redaction_map, enable_ocr=True
                )
            self.assertGreaterEqual(stats["applied"], 1)
            self.assertTrue(output.read_bytes().startswith(b"%PDF"))

    def test_ocr_box_over_covers_when_ocr_drops_a_space(self) -> None:
        from app.formats.pdf import pdf_redact

        # OCR recognises "3.1 乙方指派江树" without the space it cannot see, so
        # the character index of 江树 lands ~one advance left of the glyphs.
        # The mask has to swallow that error instead of leaking the name.
        entry = {
            "text": "3.1乙方指派江树、周路彬",
            "x_min": 40.0,
            "x_max": 40.0 + 13.0 * 14,  # 14 glyphs on the page, 13 recognised
            "y_min": 100.0,
            "y_max": 113.0,
        }
        spans = [(0, len(str(entry["text"])), entry)]
        start = str(entry["text"]).index("江树")
        rect = pdf_redact._rects_for_ocr_span(spans, start, start + 2)[0]

        glyph_x0 = 40.0 + 13.0 * 8  # "3.1 乙方指派" is 8 glyphs wide
        glyph_x1 = glyph_x0 + 13.0 * 2
        self.assertLessEqual(rect.x0, glyph_x0)
        self.assertGreaterEqual(rect.x1, glyph_x1)
        self.assertLessEqual(rect.x0, rect.x1)
        self.assertGreaterEqual(rect.x0, float(entry["x_min"]))
        self.assertLessEqual(rect.x1, float(entry["x_max"]))

    def test_remote_ocr_layout_covers_scanned_hits_without_local_ocr(self) -> None:
        from app.formats.pdf import pdf_redact

        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "remote-scan.pdf"
            output = Path(tmp) / "remote-scan-redacted.pdf"
            doc = fitz.open()
            try:
                doc.new_page(width=600, height=400)
                doc.save(source)
            finally:
                doc.close()
            redaction_map = RedactionMap(
                source_file="remote-scan.pdf",
                items=[_item("13800138000", "【电话1】")],
            )
            layout = [
                {
                    "width": 1200,
                    "height": 800,
                    "blocks": [
                        {
                            "text": "联系电话：13800138000",
                            "bbox": [100, 160, 700, 220],
                        }
                    ],
                }
            ]
            with fitz.open(source) as check:
                hits = pdf_redact._hits_from_remote_ocr(
                    check[0],
                    [("13800138000", "【电话1】")],
                    layout[0],
                )
                self.assertGreater(hits[0].rects[0].x0, 180)
            with patch("app.formats.pdf.pdf_io.ocr_page_boxes") as local_ocr:
                stats = pdf_redact.export_redacted_pdf(
                    source,
                    output,
                    redaction_map,
                    enable_ocr=True,
                    remote_ocr_pages=layout,
                )
            local_ocr.assert_not_called()
            self.assertEqual(stats["applied"], 1)
            self.assertTrue(output.read_bytes().startswith(b"%PDF"))

    def _remote_hits(self, block_text: str, bbox: list[float], needle: str, **kwargs):
        from app.formats.pdf import pdf_redact

        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "scan.pdf"
            doc = fitz.open()
            try:
                doc.new_page(width=595, height=842)
                doc.save(source)
            finally:
                doc.close()
            with fitz.open(source) as check:
                return pdf_redact._hits_from_remote_ocr(
                    check[0],
                    [(needle, "【机构1】")],
                    {"width": 1190, "height": 1684, "blocks": [{"text": block_text, "bbox": bbox}]},
                    **kwargs,
                )

    def test_a_wrapped_ocr_block_yields_no_sliver_across_unrelated_rows(self) -> None:
        # One OCR block covering a table area: 160 wide, 500 tall, ~40 characters.
        # Slicing it by character width used to emit a 6pt-wide, full-height bar
        # that masked a dozen unrelated rows and missed the field itself.
        block = "财政部市财政局昆明市财政局云南省财政厅采购中心结算单位往来科目明细"
        hits = self._remote_hits(block, [400, 700, 560, 1200], "财政部")

        self.assertEqual(hits, [])

    def test_blackout_boxes_the_field_inside_a_wrapped_block(self) -> None:
        # 160x500 box, 33 characters: a ~10-row grid of ~3 characters each.
        block = "财政部市财政局昆明市财政局云南省财政厅采购中心结算单位往来科目明细"
        hits = self._remote_hits(
            block, [400, 700, 560, 1200], "财政部", cover_wrapped_blocks=True
        )

        self.assertEqual(len(hits), 1)
        rect = hits[0].rects[0]
        # First row, first three characters: not the whole block, not a sliver.
        self.assertAlmostEqual(rect.x0, 200, delta=1)
        self.assertAlmostEqual(rect.x1, 280, delta=1)
        self.assertAlmostEqual(rect.y0, 350, delta=1)
        self.assertAlmostEqual(rect.y1, 372.7, delta=1)
        self.assertLess(rect.height, 600 - 350, "must not span the whole block")

    def test_blackout_boxes_only_the_line_holding_the_field(self) -> None:
        block = "炜衡律师事务所/重庆\nW&H LAW FIRM / CHONGQING"
        needle = "炜衡律师事务所"

        self.assertEqual(self._remote_hits(block, [630, 734, 939, 800], needle), [])

        hits = self._remote_hits(
            block, [630, 734, 939, 800], needle, cover_wrapped_blocks=True
        )
        self.assertEqual(len(hits), 1)
        rect = hits[0].rects[0]
        # Top line only; the English line below it stays readable.
        self.assertAlmostEqual(rect.x0, 315, delta=1)
        self.assertAlmostEqual(rect.y0, 367, delta=1)
        self.assertAlmostEqual(rect.y1, 383.5, delta=1)
        self.assertLess(rect.x1, 469.5, "must not run past the firm name")

    def test_a_name_late_in_a_wrapped_block_lands_on_its_own_row(self) -> None:
        block = "甲方联系人张三\n乙方联系人李四\n丙方联系人王五"
        hits = self._remote_hits(
            block, [100, 200, 240, 320], "王五", cover_wrapped_blocks=True
        )

        self.assertEqual(len(hits), 1)
        rect = hits[0].rects[0]
        # Third of three rows, spanning 200..320 remote -> 100..160 on the page.
        self.assertAlmostEqual(rect.y0, 140, delta=1)
        self.assertAlmostEqual(rect.y1, 160, delta=1)
        # Last two characters of a seven character row.
        self.assertAlmostEqual(rect.x0, 50 + 70 * 5 / 7, delta=1)
        self.assertAlmostEqual(rect.x1, 120, delta=1)

    def test_a_vertical_ocr_column_is_sliced_down_not_across(self) -> None:
        # 6 stacked characters: 30 wide, 300 tall.
        hits = self._remote_hits("甲方财政部乙", [400, 700, 430, 1000], "财政部")

        self.assertEqual(len(hits), 1)
        rect = hits[0].rects[0]
        # Characters 3-5 of 6, measured down the column, not across it.
        self.assertAlmostEqual(rect.y0, 350 + 150 * 2 / 6, delta=0.5)
        self.assertAlmostEqual(rect.y1, 350 + 150 * 5 / 6, delta=0.5)
        self.assertAlmostEqual(rect.x0, 200, delta=0.5)
        self.assertAlmostEqual(rect.x1, 215, delta=0.5)

    def test_a_block_that_is_exactly_the_field_uses_the_whole_box(self) -> None:
        hits = self._remote_hits("财政部", [400, 700, 470, 740], "财政部")

        self.assertEqual(len(hits), 1)
        rect = hits[0].rects[0]
        self.assertAlmostEqual(rect.x0, 200, delta=0.5)
        self.assertAlmostEqual(rect.y0, 350, delta=0.5)
        self.assertAlmostEqual(rect.x1, 235, delta=0.5)
        self.assertAlmostEqual(rect.y1, 370, delta=0.5)

    def test_black_box_mode_removes_text_without_writing_placeholder(self) -> None:
        from app.formats.pdf.pdf_redact import export_redacted_pdf, extract_pdf_plain

        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "black-source.pdf"
            output = Path(tmp) / "black-redacted.pdf"
            self._write_text_pdf(source, "电话13800138000")
            redaction_map = RedactionMap(
                source_file=source.name,
                items=[_item("13800138000", "【电话1】")],
            )

            stats = export_redacted_pdf(source, output, redaction_map, mode="black_box")
            text = extract_pdf_plain(output)
            self.assertEqual(stats["mode"], "black_box")
            self.assertNotIn("13800138000", text)
            self.assertNotIn("【电话1】", text)

    def test_asterisk_mode_removes_original_and_writes_mask(self) -> None:
        from app.formats.pdf.pdf_redact import export_redacted_pdf, extract_pdf_plain

        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "asterisk-source.pdf"
            output = Path(tmp) / "asterisk-redacted.pdf"
            self._write_text_pdf(source, "电话13800138000")
            redaction_map = RedactionMap(
                source_file=source.name,
                items=[_item("13800138000", "{{电话_0001}}")],
            )

            stats = export_redacted_pdf(source, output, redaction_map, mode="asterisk")
            text = extract_pdf_plain(output)

            self.assertEqual(stats["mode"], "asterisk")
            self.assertNotIn("13800138000", text)
            self.assertNotIn("{{电话_0001}}", text)
            self.assertIn("*" * 11, text)
            self.assertNotIn("*" * 12, text)

    def test_source_layout_count_mismatch_keeps_original_pdf_for_irreversible_modes(self) -> None:
        from app.formats.pdf.pdf_redact import export_redacted_pdf, extract_pdf_plain

        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "layout-source.pdf"
            self._write_text_pdf(source, "中信信托 中信信托")
            redaction_map = RedactionMap(
                source_file=source.name,
                items=[_item("中信信托", "{{机构_0001}}", "ORGANIZATION")],
            )
            with fitz.open(source) as original:
                original_pages = len(original)
                original_rect = original[0].rect

            for mode in ("black_box", "asterisk"):
                with self.subTest(mode=mode):
                    output = Path(tmp) / f"layout-{mode}.pdf"
                    stats = export_redacted_pdf(
                        source,
                        output,
                        redaction_map,
                        source_text="中信信托",
                        mode=mode,
                    )
                    text = extract_pdf_plain(output)
                    self.assertNotIn("中信信托", text)
                    self.assertNotIn("{{机构_0001}}", text)
                    if mode == "asterisk":
                        self.assertEqual(text.count("*"), 8)
                    with fitz.open(output) as rendered:
                        self.assertEqual(len(rendered), original_pages)
                        self.assertEqual(rendered[0].rect, original_rect)
                    self.assertEqual(
                        stats["alignment_fallback"],
                        ["中信信托"],
                    )
                    marks = redaction_map.pdf_layout[
                        redaction_map.items[0].id
                    ]
                    self.assertGreaterEqual(len(marks), 1)
                    # Count mismatch paints every physical copy; each painted
                    # box must keep a left-pane highlight mark.
                    self.assertGreaterEqual(len(marks), stats["applied"])
                    self.assertEqual(marks[0]["page"], 1)
                    self.assertEqual(marks[0]["coordinate_space"], "normalized")
                    self.assertTrue(
                        all(0 <= value <= 1 for value in marks[0]["bbox"])
                    )

    def test_placeholder_count_mismatch_remains_fully_restorable(self) -> None:
        from app.formats.pdf.pdf_redact import export_redacted_pdf, extract_pdf_plain, restore_pdf

        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "repeat-source.pdf"
            redacted = Path(tmp) / "repeat-redacted.pdf"
            restored = Path(tmp) / "repeat-restored.pdf"
            self._write_text_pdf(source, "中信信托 中信信托")
            redaction_map = RedactionMap(
                source_file=source.name,
                items=[_item("中信信托", "{{机构_0001}}", "ORGANIZATION")],
            )

            stats = export_redacted_pdf(
                source,
                redacted,
                redaction_map,
                source_text="中信信托",
                mode="placeholder",
            )
            redacted_text = extract_pdf_plain(redacted)
            self.assertNotIn("中信信托", redacted_text)
            self.assertGreaterEqual(redacted_text.count("{{机构_0001}}"), 2)
            self.assertEqual(stats["alignment_fallback"], ["中信信托"])

            restored_stats = restore_pdf(redacted, restored, redaction_map)
            restored_text = extract_pdf_plain(restored)
            self.assertGreaterEqual(restored_stats["applied"], 2)
            self.assertGreaterEqual(restored_text.count("中信信托"), 2)

    def test_word_placeholder_mode_renders_a_placeholder_pdf_preview(self) -> None:
        from app.services.engine import export_redacted_pdf_payload
        from app.formats.pdf.pdf_redact import extract_pdf_plain

        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "word-preview.pdf"
            rendered = Path(tmp) / "word-preview-redacted.pdf"
            self._write_text_pdf(source, "电话13800138000")
            redaction_map = RedactionMap(
                source_file=source.name,
                items=[_item("13800138000", "{{电话_0001}}")],
            )

            payload = export_redacted_pdf_payload(
                {
                    "filename": source.name,
                    "file_base64": base64.b64encode(source.read_bytes()).decode("ascii"),
                    "redaction_map": redaction_map.to_dict(),
                    "source_text": "13800138000",
                    "redaction_mode": "word_placeholder",
                }
            )

            rendered.write_bytes(base64.b64decode(payload["file_base64"]))
            self.assertEqual(payload["redaction_map"]["redaction_mode"], "placeholder")
            self.assertTrue(payload["restorable"])
            self.assertIn("{{电话_0001}}", extract_pdf_plain(rendered))

    def test_confirmed_normalized_region_is_irreversibly_removed(self) -> None:
        from app.formats.pdf.pdf_redact import export_redacted_pdf, extract_pdf_plain

        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "seal-source.pdf"
            output = Path(tmp) / "seal-redacted.pdf"
            self._write_text_pdf(source, "CONFIDENTIAL SEAL")
            redaction_map = RedactionMap(
                source_file=source.name,
                source_binary_digest=hashlib.sha256(source.read_bytes()).hexdigest(),
                regions=[
                    RegionItem(
                        id="REGION_0001",
                        page=1,
                        bbox=(0.08, 0.10, 0.55, 0.18),
                        entity_type="SEAL",
                        source="manual-region",
                        confidence=1.0,
                        confirmed=True,
                        coordinate_space="normalized",
                    )
                ],
                redaction_mode="black_box",
            )

            stats = export_redacted_pdf(source, output, redaction_map, mode="black_box")
            self.assertEqual(stats["region_applied"], 1)
            self.assertNotIn("CONFIDENTIAL", extract_pdf_plain(output))

    def test_region_map_is_bound_to_exact_pdf_bytes(self) -> None:
        from app.formats.pdf.pdf_redact import export_redacted_pdf

        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "source.pdf"
            output = Path(tmp) / "output.pdf"
            self._write_text_pdf(source, "seal")
            redaction_map = RedactionMap(
                source_file=source.name,
                source_binary_digest="0" * 64,
                regions=[
                    RegionItem(
                        id="REGION_0001",
                        page=1,
                        bbox=(0.1, 0.1, 0.2, 0.2),
                        entity_type="SEAL",
                        source="manual-region",
                        confidence=1.0,
                        confirmed=True,
                        coordinate_space="normalized",
                    )
                ],
            )
            with self.assertRaisesRegex(ValueError, "不属于当前 PDF"):
                export_redacted_pdf(source, output, redaction_map, mode="black_box")


def _write_embedded_pdf(path: Path, text: str) -> None:
    # An embedded font carries true advances, so the source widths are a fair yardstick.
    doc = fitz.open()
    try:
        page = doc.new_page()
        writer = fitz.TextWriter(page.rect)
        writer.append((72, 120), text, font=fitz.Font("china-ss"), fontsize=12)
        writer.write_text(page)
        doc.save(str(path))
    finally:
        doc.close()


def _span_width(pdf_path: Path, needle: str) -> float:
    doc = fitz.open(pdf_path)
    try:
        for block in doc[0].get_text("rawdict")["blocks"]:
            for line in block.get("lines", []):
                for span in line["spans"]:
                    chars = span["chars"]
                    at = "".join(char["c"] for char in chars).find(needle)
                    if at >= 0:
                        return chars[at + len(needle) - 1]["bbox"][2] - chars[at]["bbox"][0]
    finally:
        doc.close()
    raise AssertionError(f"{needle} not found")


def _span_top(pdf_path: Path, needle: str) -> float:
    doc = fitz.open(pdf_path)
    try:
        return min(rect.y0 for rect in doc[0].search_for(needle))
    finally:
        doc.close()


@unittest.skipUnless(_pdf_deps_installed(), "Install PDF deps: pip install -r requirements-pdf.txt")
class PdfWrittenTokenLayoutTest(unittest.TestCase):
    def test_placeholder_is_laid_out_as_wide_as_it_was_fitted(self) -> None:
        from app.formats.pdf.pdf_redact import export_redacted_pdf

        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "source.pdf"
            redacted = Path(tmp) / "redacted.pdf"
            _write_embedded_pdf(source, "电话13800138000，其余正文不变。")
            phone_width = _span_width(source, "13800138000")

            export_redacted_pdf(
                source,
                redacted,
                RedactionMap(source_file="source.pdf", items=[_item("13800138000", "{{电话_0001}}")]),
                mode="placeholder",
            )

            # Readers take advances from the font's /W array; without it every
            # character is a full em wide and the token spills over the next words.
            self.assertLessEqual(_span_width(redacted, "{{电话_0001}}"), phone_width + 2)

    def test_restored_text_is_laid_out_as_wide_as_it_was_fitted(self) -> None:
        from app.formats.pdf.pdf_redact import export_redacted_pdf, restore_pdf

        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "source.pdf"
            redacted = Path(tmp) / "redacted.pdf"
            restored = Path(tmp) / "restored.pdf"
            _write_embedded_pdf(source, "邮箱 zhang.san@example.com 其余正文")
            redaction_map = RedactionMap(
                source_file="source.pdf",
                items=[_item("zhang.san@example.com", "{{邮箱_0001}}", "EMAIL")],
            )

            export_redacted_pdf(source, redacted, redaction_map, mode="placeholder")
            token_width = _span_width(redacted, "{{邮箱_0001}}")
            restore_pdf(redacted, restored, redaction_map)

            self.assertLessEqual(_span_width(restored, "zhang.san@example.com"), token_width + 2)

    def test_width_fix_leaves_fonts_from_other_producers_alone(self) -> None:
        from app.formats.pdf.pdf_redact import _fix_builtin_cjk_widths

        doc = fitz.open()
        try:
            page = doc.new_page()
            page.insert_text((72, 120), "张三", fontname="china-ss", fontsize=12)
            font_xref = page.get_fonts()[0][0]
            descendant = int(doc.xref_get_key(font_xref, "DescendantFonts")[1].strip("[]").split()[0])
            doc.xref_set_key(descendant, "BaseFont", "/STSong-Light")

            _fix_builtin_cjk_widths(doc)

            self.assertEqual(doc.xref_get_key(descendant, "W")[0], "null")
        finally:
            doc.close()

    def test_a_wrapped_field_gets_its_placeholder_on_the_wider_line(self) -> None:
        from app.formats.pdf.pdf_redact import export_redacted_pdf

        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "source.pdf"
            redacted = Path(tmp) / "redacted.pdf"
            doc = fitz.open()
            page = doc.new_page()
            page.insert_text((72, 120), "甲方根据正文内容《北京", fontname="china-ss", fontsize=12)
            page.insert_text((72, 140), "市政府采购管理条例》执行", fontname="china-ss", fontsize=12)
            doc.save(source)
            doc.close()
            law = "《北京市政府采购管理条例》"

            export_redacted_pdf(
                source,
                redacted,
                RedactionMap(source_file="source.pdf", items=[_item(law, "{{法律法规_0001}}", "LEGAL_REGULATION")]),
                mode="placeholder",
            )

            self.assertGreater(_span_top(redacted, "{{法律法规_0001}}"), 125)


if __name__ == "__main__":
    unittest.main()

@unittest.skipUnless(fitz is not None, 'PyMuPDF required')
class PdfOccurrenceContractTest(unittest.TestCase):
    def test_only_selected_occurrence_is_removed(self):
        from app.formats.pdf.pdf_redact import export_redacted_pdf, extract_pdf_plain
        with tempfile.TemporaryDirectory() as tmp:
            source=Path(tmp)/'source.pdf';target=Path(tmp)/'redacted.pdf'
            doc=fitz.open();page=doc.new_page();page.insert_text((40,80),'Alice Alice Bob');doc.save(source);doc.close()
            text=extract_pdf_plain(source); start=text.rindex('Alice')
            from dataclasses import replace
            item=replace(_item('Alice','PERSON1','PERSON'),start=start,end=start+5)
            stats=export_redacted_pdf(source,target,RedactionMap(source_file='source.pdf',items=[item]),source_text=text)
            output=extract_pdf_plain(target)
            self.assertEqual(stats['applied'],1)
            self.assertEqual(output.count('Alice'),1)
            self.assertIn('PERSON1',output)
            self.assertIn('Bob',output)

    def test_no_implicit_ocr_when_not_enabled(self):
        from app.formats.pdf.pdf_redact import export_redacted_pdf
        with tempfile.TemporaryDirectory() as tmp:
            source=Path(tmp)/'source.pdf';target=Path(tmp)/'redacted.pdf'
            doc=fitz.open();doc.new_page();doc.save(source);doc.close()
            with patch('app.formats.pdf.pdf_io.ocr_page_boxes') as ocr:
                export_redacted_pdf(source,target,RedactionMap(source_file='source.pdf',items=[_item('Alice','PERSON1')]))
                ocr.assert_not_called()

    def test_digital_text_pages_skip_redundant_ocr_during_export(self):
        from app.formats.pdf import pdf_redact

        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "multipage.pdf"
            target = Path(tmp) / "multipage_redacted.pdf"
            doc = fitz.open()
            try:
                for page_idx in range(3):
                    page = doc.new_page()
                    line = (
                        f"第{page_idx + 1}页数字文本内容充分，用于确认导出阶段不会对纯文字页重复执行整页识别。"
                    )
                    if page_idx == 0:
                        line += " 联系电话：13800138000。"
                    page.insert_text((40, 80), line, fontname="china-ss", fontsize=12)
                doc.save(source)
            finally:
                doc.close()

            calls: list[int] = []

            def track_ocr(pdf_path, page_index, missing):
                calls.append(page_index)
                return []

            with patch.object(pdf_redact, "_hits_from_ocr", side_effect=track_ocr):
                pdf_redact.export_redacted_pdf(
                    source,
                    target,
                    RedactionMap(source_file="multipage.pdf", items=[_item("13800138000", "{{电话_0001}}")]),
                    enable_ocr=True,
                )

            self.assertEqual(calls, [])
            self.assertNotIn("13800138000", pdf_redact.extract_pdf_plain(target))

    def test_ocr_flagged_page_still_runs_ocr_during_export(self):
        from app.formats.pdf import pdf_redact

        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "ocr-subset.pdf"
            target = Path(tmp) / "ocr-subset_redacted.pdf"
            doc = fitz.open()
            try:
                for page_idx in range(3):
                    page = doc.new_page()
                    page.insert_text(
                        (40, 80),
                        f"第{page_idx + 1}页正文文本内容充足，包含足够非空字符。",
                        fontname="china-ss",
                        fontsize=12,
                    )
                doc.save(source)
            finally:
                doc.close()

            calls: list[int] = []

            def track_ocr(pdf_path, page_index, missing):
                calls.append(page_index)
                return []

            with patch.object(pdf_redact, "_hits_from_ocr", side_effect=track_ocr):
                pdf_redact.export_redacted_pdf(
                    source,
                    target,
                    RedactionMap(source_file="ocr-subset.pdf", items=[_item("13999990000", "{{电话_0001}}")]),
                    enable_ocr=True,
                    pages_using_ocr=[2],
                )

            self.assertEqual(calls, [1])
