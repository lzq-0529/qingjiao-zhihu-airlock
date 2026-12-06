from __future__ import annotations

import base64
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import fitz
from fastapi.testclient import TestClient


PHONES = {"13800138000", "13900139000"}
EMAILS = {"alpha@example.com", "beta@example.com"}


def _fixture_pdf() -> bytes:
    document = fitz.open()
    first = document.new_page(width=595, height=842)
    first.draw_rect(fitz.Rect(36, 36, 559, 806), color=(0.2, 0.4, 0.8), width=2)
    first.insert_text((72, 90), "Original contract layout - page one", fontsize=16)
    first.insert_text((72, 140), "Phone: 13800138000", fontsize=12)
    first.insert_text((72, 175), "Email: alpha@example.com", fontsize=12)
    first.insert_text((72, 230), "This paragraph keeps the original PDF layout.", fontsize=12)

    second = document.new_page(width=842, height=595)
    second.draw_rect(fitz.Rect(45, 45, 797, 550), color=(0.8, 0.2, 0.2), width=2)
    second.insert_text((90, 95), "Original contract layout - landscape page", fontsize=16)
    second.insert_text((90, 145), "Phone: 13900139000", fontsize=12)
    second.insert_text((90, 180), "Email: beta@example.com", fontsize=12)
    second.insert_text((90, 235), "The decorative border and page size must survive.", fontsize=12)
    payload = document.tobytes(garbage=4, deflate=True)
    document.close()
    return payload


def _pdf_facts(encoded: str) -> tuple[str, list[tuple[float, float]], list[int]]:
    raw = base64.b64decode(encoded)
    with fitz.open(stream=raw, filetype="pdf") as document:
        text = "\n".join(page.get_text("text") for page in document)
        sizes = [
            (round(page.rect.width, 2), round(page.rect.height, 2))
            for page in document
        ]
        drawings = [len(page.get_drawings()) for page in document]
    return text, sizes, drawings


class PdfWorkflowEndToEndTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = TemporaryDirectory()
        root = Path(self.tmp.name)
        self.previous = {
            "SZZZ_DATA_DIR": os.environ.get("SZZZ_DATA_DIR"),
            "SZZZ_ADMIN_USERNAME": os.environ.get("SZZZ_ADMIN_USERNAME"),
            "SZZZ_ADMIN_PASSWORD": os.environ.get("SZZZ_ADMIN_PASSWORD"),
            "SZZZ_LEXICON_ISOLATE": os.environ.get("SZZZ_LEXICON_ISOLATE"),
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
        registered = self.client.post(
            "/api/auth/register",
            json={
                "email": "pdf-e2e-user@example.com", "username": "pdf-e2e-user",
                "password": "pdf-e2e-secret",
                "display_name": "PDF E2E",
            },
        )
        self.assertEqual(registered.status_code, 200, registered.text)
        self.pdf_bytes = _fixture_pdf()
        uploaded = self.client.post(
            "/api/documents/upload",
            files={"file": ("contract-layout.pdf", self.pdf_bytes, "application/pdf")},
        )
        self.assertEqual(uploaded.status_code, 200, uploaded.text)
        self.workspace = uploaded.json()
        self.document_id = self.workspace["id"]
        self.original_base64 = self.workspace["sourceFile"]["originalBase64"]

    def tearDown(self) -> None:
        self.client.close()
        for key, value in self.previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self.tmp.cleanup()

    def _recognize(self) -> dict:
        response = self.client.post(
            "/api/redact-pdf",
            json={
                "document_id": self.document_id,
                "filename": "contract-layout.pdf",
                "file_base64": self.original_base64,
                "entity_types": ["PHONE", "EMAIL"],
                "extra_rule_ids": [],
                "capture_recognition_snapshot": True,
                "snapshot_entity_types": ["PHONE", "EMAIL"],
                "snapshot_extra_rule_ids": [],
                "enable_raner": False,
                "enable_ocr": False,
                "min_chars_per_page": 5,
                "redaction_mode": "placeholder",
            },
        )
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def _export(self, redaction_map: dict, mode: str, source_text: str) -> dict:
        response = self.client.post(
            "/api/export-redacted-pdf",
            json={
                "document_id": self.document_id,
                "filename": "contract-layout.pdf",
                "file_base64": self.original_base64,
                "source_text": source_text,
                "redaction_map": redaction_map,
                "redaction_mode": mode,
                "enable_ocr": False,
                "preview": True,
            },
        )
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def test_complete_pdf_capability_matrix(self) -> None:
        recognized = self._recognize()
        source_text = recognized["source_text"]
        full_map = recognized["redaction_map"]
        items = full_map["items"]
        originals = {item["original_text"] for item in items}
        self.assertEqual(originals, PHONES | EMAILS)
        self.assertTrue(recognized["recognition_snapshot_cached"])
        self.assertTrue(recognized["file_base64"])
        self.assertEqual(full_map["redaction_mode"], "placeholder")
        self.assertEqual(set(full_map["pdf_layout"]), {item["id"] for item in items})
        self.assertEqual(
            {mark["page"] for marks in full_map["pdf_layout"].values() for mark in marks},
            {1, 2},
        )

        placeholder_text, sizes, drawings = _pdf_facts(recognized["file_base64"])
        self.assertTrue(all(value not in placeholder_text for value in originals))
        self.assertIn("{{", placeholder_text)
        self.assertEqual(sizes, [(595.0, 842.0), (842.0, 595.0)])
        self.assertTrue(all(count >= 1 for count in drawings))

        restored = self.client.post(
            "/api/restore-pdf",
            json={
                "document_id": self.document_id,
                "filename": recognized["filename"],
                "file_base64": recognized["file_base64"],
                "redaction_map": full_map,
            },
        )
        self.assertEqual(restored.status_code, 200, restored.text)
        restored_text, restored_sizes, _ = _pdf_facts(restored.json()["file_base64"])
        self.assertTrue(all(value in restored_text for value in originals))
        self.assertEqual(restored_sizes, sizes)
        self.assertTrue(restored.json()["complete"])

        for mode in ("black_box", "asterisk"):
            with self.subTest(mode=mode):
                output = self._export(full_map, mode, source_text)
                rendered_text, rendered_sizes, rendered_drawings = _pdf_facts(
                    output["file_base64"]
                )
                self.assertTrue(all(value not in rendered_text for value in originals))
                self.assertNotIn("{{", rendered_text)
                if mode == "asterisk":
                    self.assertEqual(
                        rendered_text.count("*"),
                        sum(
                            len(
                                "".join(
                                    character
                                    for character in item["original_text"]
                                    if not character.isspace()
                                )
                            )
                            for item in items
                        ),
                    )
                self.assertFalse(output["restorable"])
                self.assertEqual(rendered_sizes, sizes)
                self.assertTrue(all(count >= 1 for count in rendered_drawings))
                self.assertEqual(
                    set(output["redaction_map"]["pdf_layout"]),
                    {item["id"] for item in items},
                )

        irreversible = self.client.post(
            "/api/restore-pdf",
            json={
                "document_id": self.document_id,
                "filename": "contract-layout_涂黑.pdf",
                "file_base64": self._export(full_map, "black_box", source_text)[
                    "file_base64"
                ],
                "redaction_map": {**full_map, "redaction_mode": "black_box"},
            },
        )
        self.assertEqual(irreversible.status_code, 400, irreversible.text)
        self.assertIn("不可逆", irreversible.json().get("detail") or irreversible.text)

        word = self.client.post(
            "/api/export-redacted-docx-from-text",
            json={
                "document_id": self.document_id,
                "filename": "contract-layout.pdf",
                "redacted_text": recognized["redacted_text"],
            },
        )
        self.assertEqual(word.status_code, 200, word.text)
        self.assertTrue(word.json()["filename"].endswith(".docx"))
        self.assertTrue(base64.b64decode(word.json()["file_base64"]).startswith(b"PK"))

        with patch(
            "app.api.routers.workbench.engine.redact_pdf_payload",
            side_effect=AssertionError("field selection must not rerun recognition"),
        ):
            projected_response = self.client.post(
                "/api/reproject-redaction",
                json={
                    "document_id": self.document_id,
                    "source_text": source_text,
                    "entity_types": ["PHONE"],
                    "extra_rule_ids": [],
                    "enable_raner": False,
                    "enable_ocr": False,
                    "redaction_mode": "black_box",
                    "seal_region_enabled": False,
                },
            )
        self.assertEqual(
            projected_response.status_code,
            200,
            projected_response.text,
        )
        projected = projected_response.json()
        self.assertTrue(projected["recognition_reused"])
        self.assertEqual(projected["recognition_source"], "snapshot")
        phone_map = projected["redaction_map"]
        self.assertEqual(
            {item["entity_type"] for item in phone_map["items"]},
            {"PHONE"},
        )
        self.assertTrue(phone_map["pdf_layout"])

        phone_only = self._export(phone_map, "black_box", source_text)
        phone_only_text, _, _ = _pdf_facts(phone_only["file_base64"])
        self.assertTrue(all(value not in phone_only_text for value in PHONES))
        self.assertTrue(all(value in phone_only_text for value in EMAILS))
        self.assertEqual(
            set(phone_only["redaction_map"]["pdf_layout"]),
            {item["id"] for item in phone_map["items"]},
        )

        region_map = {
            **phone_map,
            "review_revision": int(phone_map.get("review_revision") or 0) + 1,
            "regions": [
                {
                    "id": "REGION_E2E_0001",
                    "page": 1,
                    "bbox": [0.75, 0.75, 0.9, 0.82],
                    "coordinate_space": "normalized",
                    "entity_type": "SEAL",
                    "source": "manual-region",
                    "confidence": 1.0,
                    "confirmed": True,
                    "action": "black_box",
                }
            ],
        }
        region_output = self._export(region_map, "black_box", source_text)
        self.assertEqual(region_output["pdf_apply"]["region_applied"], 1)
        self.assertEqual(
            region_output["rendered_map_revision"],
            region_map["review_revision"],
        )
        self.assertEqual(
            region_output["redaction_map"]["regions"][0]["id"],
            "REGION_E2E_0001",
        )
        cancelled_map = {
            **region_map,
            "review_revision": region_map["review_revision"] + 1,
            "regions": [
                {
                    **region_map["regions"][0],
                    "confirmed": False,
                    "redaction_disabled": True,
                }
            ],
        }
        cancelled_output = self._export(
            cancelled_map,
            "black_box",
            source_text,
        )
        self.assertEqual(cancelled_output["pdf_apply"]["region_applied"], 0)
        self.assertTrue(
            cancelled_output["redaction_map"]["regions"][0][
                "redaction_disabled"
            ]
        )

        details = self.client.get(f"/api/documents/{self.document_id}")
        self.assertEqual(details.status_code, 200, details.text)
        stored = details.json()
        self.assertTrue(stored["sourceFile"]["redactedPreviewPdf"])
        self.assertEqual(stored["sourceFile"]["redactionMode"], "black_box")
        self.assertTrue(stored["redactionMap"]["pdf_layout"])

        placeholder_with_region = self.client.post(
            "/api/export-redacted-pdf",
            json={
                "document_id": self.document_id,
                "filename": "contract-layout.pdf",
                "file_base64": self.original_base64,
                "source_text": source_text,
                "redaction_map": {**region_map, "redaction_mode": "placeholder"},
                "redaction_mode": "placeholder",
            },
        )
        self.assertEqual(placeholder_with_region.status_code, 200, placeholder_with_region.text)
        self.assertEqual(placeholder_with_region.json()["pdf_apply"]["region_applied"], 1)
        mixed_text, _, _ = _pdf_facts(placeholder_with_region.json()["file_base64"])
        self.assertIn("{{", mixed_text)

        restored_mixed = self.client.post(
            "/api/restore-pdf",
            json={
                "document_id": self.document_id,
                "filename": placeholder_with_region.json()["filename"],
                "file_base64": placeholder_with_region.json()["file_base64"],
                "redaction_map": {**region_map, "redaction_mode": "placeholder"},
            },
        )
        self.assertEqual(restored_mixed.status_code, 200, restored_mixed.text)
        self.assertTrue(restored_mixed.json()["complete"])


if __name__ == "__main__":
    unittest.main()
