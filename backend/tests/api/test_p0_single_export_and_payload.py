from __future__ import annotations

import base64
import io
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import fitz
from docx import Document
from fastapi.testclient import TestClient
from openpyxl import Workbook
from pptx import Presentation


def _docx_bytes(text: str) -> bytes:
    doc = Document()
    doc.add_paragraph(text)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _xlsx_bytes() -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "人员"
    ws.append(["姓名", "电话", "日期"])
    ws.append(["张三", "13800138000", "2026-01-02"])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _pptx_bytes(text: str = "联系电话：13800138000") -> bytes:
    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[5])
    box = slide.shapes.add_textbox(100000, 100000, 5000000, 1000000)
    box.text_frame.text = text
    buf = io.BytesIO()
    prs.save(buf)
    return buf.getvalue()


def _pdf_bytes(text: str) -> bytes:
    doc = fitz.open()
    try:
        page = doc.new_page()
        page.insert_text((72, 120), text, fontname="china-ss", fontsize=12)
        return doc.tobytes()
    finally:
        doc.close()


class P0SingleExportAndPayloadTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = TemporaryDirectory()
        root = Path(self.tmp.name)
        self.previous = {
            key: os.environ.get(key)
            for key in (
                "SZZZ_DATA_DIR",
                "SZZZ_ADMIN_USERNAME",
                "SZZZ_ADMIN_PASSWORD",
                "SZZZ_LEXICON_ISOLATE",
            )
        }
        os.environ["SZZZ_DATA_DIR"] = str(root / "data")
        os.environ["SZZZ_ADMIN_USERNAME"] = "admin"
        os.environ["SZZZ_ADMIN_PASSWORD"] = "admin12345"
        os.environ["SZZZ_LEXICON_ISOLATE"] = "1"
        import app.core.db as db_mod

        db_mod.engine = None
        db_mod.SessionLocal = None
        from app.api.web import create_app

        self.client = TestClient(create_app(), raise_server_exceptions=False)
        reg = self.client.post(
            "/api/auth/register",
            json={
                "email": "p0-user@example.com",
                "username": "p0-user",
                "password": "secret12",
                "display_name": "P0 User",
            },
        )
        self.assertEqual(reg.status_code, 200, reg.text)

    def tearDown(self) -> None:
        for key, value in self.previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self.tmp.cleanup()

    def test_docx_initial_snapshot_recognition_exports_and_highlights_once(self) -> None:
        from app.api.routers import workbench
        from app.services import engine

        raw = _docx_bytes("联系电话：13800138000，签署日期：2026-01-02。")
        uploaded = self.client.post(
            "/api/documents/upload",
            files={
                "file": (
                    "合同.docx",
                    raw,
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                )
            },
        )
        self.assertEqual(uploaded.status_code, 200, uploaded.text)
        document_id = uploaded.json()["id"]

        with (
            patch.object(
                workbench.engine,
                "export_redacted_docx_payload",
                wraps=engine.export_redacted_docx_payload,
            ) as export_spy,
            patch.object(
                engine,
                "highlight_docx",
                wraps=engine.highlight_docx,
            ) as highlight_spy,
        ):
            res = self.client.post(
                "/api/redact-docx",
                json={
                    "document_id": document_id,
                    "filename": "合同.docx",
                    "file_base64": base64.b64encode(raw).decode("ascii"),
                    "entity_types": ["PHONE"],
                    "extra_rule_ids": [],
                    "capture_recognition_snapshot": True,
                    "snapshot_entity_types": ["PHONE", "DATE"],
                    "snapshot_extra_rule_ids": [],
                    "enable_raner": False,
                },
            )

        self.assertEqual(res.status_code, 200, res.text)
        payload = res.json()
        self.assertEqual(export_spy.call_count, 1)
        self.assertEqual(highlight_spy.call_count, 2)
        self.assertTrue(payload["recognition_snapshot_cached"])
        self.assertTrue(payload["file_base64"])
        self.assertTrue(payload["highlight_original_base64"])
        self.assertTrue(payload["highlight_redacted_base64"])
        self.assertNotIn("_export_deferred", payload)
        self.assertNotIn("13800138000", payload["redacted_text"])
        self.assertIn("2026-01-02", payload["redacted_text"])

    def test_pdf_initial_snapshot_recognition_exports_once_dedups_preview_and_keeps_layout(self) -> None:
        from app.services import engine

        raw = _pdf_bytes("联系电话：13800138000，签约日期：2026-01-02。")
        uploaded = self.client.post(
            "/api/documents/upload",
            files={"file": ("合同.pdf", raw, "application/pdf")},
        )
        self.assertEqual(uploaded.status_code, 200, uploaded.text)
        document_id = uploaded.json()["id"]

        with patch.object(
            engine,
            "export_redacted_pdf",
            wraps=engine.export_redacted_pdf,
        ) as pdf_export_spy:
            res = self.client.post(
                "/api/redact-pdf",
                json={
                    "document_id": document_id,
                    "filename": "合同.pdf",
                    "file_base64": base64.b64encode(raw).decode("ascii"),
                    "entity_types": ["PHONE"],
                    "extra_rule_ids": [],
                    "capture_recognition_snapshot": True,
                    "snapshot_entity_types": ["PHONE", "DATE"],
                    "snapshot_extra_rule_ids": [],
                    "enable_raner": False,
                    "enable_ocr": False,
                    "redaction_mode": "placeholder",
                },
            )

        self.assertEqual(res.status_code, 200, res.text)
        payload = res.json()
        self.assertEqual(pdf_export_spy.call_count, 1)
        self.assertTrue(payload["file_base64"])
        self.assertNotIn("redacted_preview_pdf_base64", payload)
        self.assertNotIn("_export_deferred", payload)
        self.assertTrue(payload["redaction_map"]["pdf_layout"])

        reprojected = self.client.post(
            "/api/reproject-redaction",
            json={
                "document_id": document_id,
                "source_text": payload["source_text"],
                "entity_types": ["PHONE"],
                "extra_rule_ids": [],
                "enable_raner": False,
                "enable_ocr": False,
                "redaction_mode": "placeholder",
            },
        )
        self.assertEqual(reprojected.status_code, 200, reprojected.text)
        self.assertTrue(reprojected.json()["redaction_map"]["pdf_layout"])

    def test_pptx_and_xlsx_payload_deduplication(self) -> None:
        from app.services import engine

        pptx_raw = _pptx_bytes()
        pptx_b64 = base64.b64encode(pptx_raw).decode("ascii")

        read_res = engine.pptx_payload({"filename": "deck.pptx", "file_base64": pptx_b64}, action="read")
        self.assertTrue(read_res.get("preview_file_base64"))

        redact_res = engine.pptx_payload(
            {"filename": "deck.pptx", "file_base64": pptx_b64, "enable_raner": False},
            action="redact",
        )
        self.assertNotIn("preview_file_base64", redact_res)

        export_res = engine.pptx_payload(
            {
                "filename": "deck.pptx",
                "file_base64": pptx_b64,
                "redaction_map": redact_res["redaction_map"],
            },
            action="export",
        )
        self.assertNotIn("preview_file_base64", export_res)

        up_pptx = self.client.post(
            "/api/documents/upload",
            files={
                "file": (
                    "演示.pptx",
                    pptx_raw,
                    "application/vnd.openxmlformats-officedocument.presentationml.presentation",
                )
            },
        )
        self.assertEqual(up_pptx.status_code, 200, up_pptx.text)
        pptx_doc = up_pptx.json()
        self.assertEqual(pptx_doc["sourceFile"].get("previewBase64", ""), "")
        self.assertTrue(pptx_doc["sourceFile"].get("originalBase64"))

        xlsx_raw = _xlsx_bytes()
        up_xlsx = self.client.post(
            "/api/documents/upload",
            files={
                "file": (
                    "名单.xlsx",
                    xlsx_raw,
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                )
            },
        )
        self.assertEqual(up_xlsx.status_code, 200, up_xlsx.text)
        xlsx_doc = up_xlsx.json()
        self.assertEqual(xlsx_doc["sourceFile"].get("previewBase64", ""), "")
        self.assertTrue(xlsx_doc["sourceFile"].get("originalBase64"))


if __name__ == "__main__":
    unittest.main()
