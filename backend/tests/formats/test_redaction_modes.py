"""One 脱敏方式 for every file type: placeholder tokens, █ blocks or * characters in the output,
while the mapping table keeps the tokens."""
from __future__ import annotations

import base64
import io
import os
import tempfile
import unittest
from pathlib import Path

from docx import Document
try:
    from openpyxl import Workbook, load_workbook
except ImportError:  # optional, like in app/ocr/handwriting.py; the product reads xlsx without it
    Workbook = load_workbook = None
try:
    from pptx import Presentation
    from pptx.util import Inches
except ImportError:  # optional for the same reason
    Presentation = Inches = None

from app.domain.models import EntityItem
from app.domain.redaction_mode import mask_text, normalize_mode, render_text

PHONE = "13800138000"
TEXT = f"联系电话 {PHONE}，请回电。"
MASKS = {"black_box": "█" * len(PHONE), "asterisk": "*" * len(PHONE)}


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def _docx() -> bytes:
    document = Document()
    document.add_paragraph(TEXT)
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def _xlsx() -> bytes:
    workbook = Workbook()
    workbook.active["A1"] = "电话"
    workbook.active["B1"] = PHONE
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def _pptx() -> bytes:
    presentation = Presentation()
    slide = presentation.slides.add_slide(presentation.slide_layouts[6])
    slide.shapes.add_textbox(Inches(1), Inches(1), Inches(6), Inches(1)).text_frame.text = TEXT
    buffer = io.BytesIO()
    presentation.save(buffer)
    return buffer.getvalue()


def _docx_text(data: str) -> str:
    return "\n".join(paragraph.text for paragraph in Document(io.BytesIO(base64.b64decode(data))).paragraphs)


def _xlsx_text(data: str) -> str:
    sheet = load_workbook(io.BytesIO(base64.b64decode(data))).active
    return " ".join(str(cell.value or "") for row in sheet.iter_rows() for cell in row)


def _pptx_text(data: str) -> str:
    presentation = Presentation(io.BytesIO(base64.b64decode(data)))
    return " ".join(shape.text_frame.text for slide in presentation.slides for shape in slide.shapes if shape.has_text_frame)


class ModeHelpersTest(unittest.TestCase):
    def test_masks_keep_whitespace_and_length(self) -> None:
        self.assertEqual(mask_text("张 三", "black_box"), "█ █")
        self.assertEqual(mask_text("ab\ncd", "asterisk"), "**\n**")

    def test_unknown_and_legacy_modes_mean_placeholder(self) -> None:
        self.assertEqual(normalize_mode("word_placeholder"), "placeholder")
        self.assertEqual(normalize_mode("whatever"), "placeholder")
        self.assertEqual(normalize_mode(None), "placeholder")

    def test_render_text_skips_items_that_no_longer_match(self) -> None:
        item = EntityItem("PHONE_0001", PHONE, "{{电话_0001}}", "PHONE", "rule", 1.0, 5, 16)
        stale = EntityItem("PERSON_0001", "李四", "{{人名_0001}}", "PERSON", "rule", 1.0, 0, 2)
        self.assertEqual(render_text(TEXT, [item, stale], "asterisk"), TEXT.replace(PHONE, MASKS["asterisk"]))


class EveryFormatUsesTheModeTest(unittest.TestCase):
    def setUp(self) -> None:
        self._env = {key: os.environ.get(key) for key in ("SZZZ_LEXICON_ISOLATE", "SZZZ_NER_DISABLED")}
        os.environ["SZZZ_LEXICON_ISOLATE"] = "1"
        os.environ["SZZZ_NER_DISABLED"] = "1"

    def tearDown(self) -> None:
        for key, value in self._env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

    def _check(self, shown: str, mode: str, map_items: list[dict]) -> None:
        self.assertNotIn(PHONE, shown)
        if mode == "placeholder":
            self.assertIn("{{电话_", shown)
        else:
            self.assertIn(MASKS[mode], shown)
            self.assertNotIn("{{", shown)
        self.assertTrue(any(item["redacted_text"].startswith("{{电话_") for item in map_items), "the map keeps tokens")

    def test_text(self) -> None:
        from app.services.engine import redact_text_payload

        for mode in ("placeholder", "black_box", "asterisk"):
            with self.subTest(mode=mode):
                result = redact_text_payload({"text": TEXT, "entity_types": ["PHONE"], "redaction_mode": mode})
                self.assertEqual(result["redaction_map"]["redaction_mode"], mode)
                self._check(result["redacted_text"], mode, result["redaction_map"]["items"])

    def test_docx_redact_and_export(self) -> None:
        from app.services.engine import export_redacted_docx_payload, redact_docx_payload

        base = {"filename": "合同.docx", "file_base64": _b64(_docx()), "entity_types": ["PHONE"]}
        first = redact_docx_payload({**base, "redaction_mode": "placeholder"})
        for mode, suffix in (("placeholder", "_脱敏.docx"), ("black_box", "_涂黑.docx"), ("asterisk", "_星号脱敏.docx")):
            with self.subTest(mode=mode):
                redacted = redact_docx_payload({**base, "redaction_mode": mode})
                self._check(_docx_text(redacted["file_base64"]), mode, redacted["redaction_map"]["items"])
                self.assertTrue(redacted["filename"].endswith(suffix))
                self.assertTrue(redacted["highlight_redacted_base64"])
                exported = export_redacted_docx_payload(
                    {**base, "redaction_map": first["redaction_map"], "redaction_mode": mode}
                )
                self._check(_docx_text(exported["file_base64"]), mode, first["redaction_map"]["items"])
                self.assertTrue(exported["filename"].endswith(suffix))

    @unittest.skipIf(Workbook is None, "openpyxl is not installed")
    def test_xlsx_redact_and_export(self) -> None:
        from app.services.engine import export_redacted_xlsx_payload, redact_xlsx_payload

        base = {"filename": "名单.xlsx", "file_base64": _b64(_xlsx()), "entity_types": ["PHONE"]}
        first = redact_xlsx_payload({**base, "redaction_mode": "placeholder"})
        for mode in ("placeholder", "black_box", "asterisk"):
            with self.subTest(mode=mode):
                redacted = redact_xlsx_payload({**base, "redaction_mode": mode})
                self._check(_xlsx_text(redacted["file_base64"]), mode, redacted["redaction_map"]["items"])
                exported = export_redacted_xlsx_payload(
                    {**base, "redaction_map": first["redaction_map"], "redaction_mode": mode}
                )
                self._check(_xlsx_text(exported["file_base64"]), mode, first["redaction_map"]["items"])

    @unittest.skipIf(Presentation is None, "python-pptx is not installed")
    def test_pptx_redact_and_export(self) -> None:
        from app.services.engine import pptx_payload

        base = {"filename": "汇报.pptx", "file_base64": _b64(_pptx()), "entity_types": ["PHONE"]}
        first = pptx_payload({**base, "redaction_mode": "placeholder"}, "redact")
        for mode, suffix in (("placeholder", "_脱敏.pptx"), ("black_box", "_涂黑.pptx"), ("asterisk", "_星号脱敏.pptx")):
            with self.subTest(mode=mode):
                redacted = pptx_payload({**base, "redaction_mode": mode}, "redact")
                self._check(_pptx_text(redacted["file_base64"]), mode, redacted["redaction_map"]["items"])
                self.assertTrue(redacted["filename"].endswith(suffix))
                exported = pptx_payload({**base, "redaction_map": first["redaction_map"], "redaction_mode": mode}, "export")
                self._check(_pptx_text(exported["file_base64"]), mode, first["redaction_map"]["items"])

    def test_masked_docx_side_channels_get_masks_not_tokens(self) -> None:
        from app.services.engine import redact_docx_payload

        document = Document()
        document.add_paragraph(TEXT)
        document.core_properties.title = f"回电 {PHONE}"
        buffer = io.BytesIO()
        document.save(buffer)
        result = redact_docx_payload(
            {"filename": "属性.docx", "file_base64": _b64(buffer.getvalue()), "entity_types": ["PHONE"], "redaction_mode": "black_box"}
        )
        title = Document(io.BytesIO(base64.b64decode(result["file_base64"]))).core_properties.title
        self.assertNotIn(PHONE, title)
        self.assertNotIn("{{", title)


if __name__ == "__main__":
    unittest.main()
