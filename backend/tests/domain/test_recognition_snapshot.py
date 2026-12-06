from __future__ import annotations

import base64
from io import BytesIO
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.domain.recognition_snapshot import build_snapshot, project_snapshot
from app.domain.review_state import source_digest


def _map(items: list[dict], *, exclusions: list[dict] | None = None) -> dict:
    return {
        "source_file": "sample.txt",
        "items": items,
        "exclusions": exclusions or [],
        "regions": [],
        "region_exclusions": [],
        "source_digest": None,
        "locked_types": [],
        "review_revision": 0,
    }


class RecognitionSnapshotProjectionTest(unittest.TestCase):
    def test_reset_review_discards_manually_adjusted_automatic_regions(self) -> None:
        text = "合同正文"
        automatic = {
            "id": "seal-1", "page": 1, "bbox": [10, 10, 30, 30],
            "entity_type": "SEAL", "source": "seal-stamp-candidate",
            "confidence": 0.9, "confirmed": True,
        }
        detected = {**_map([]), "regions": [automatic]}
        reviewed = {
            **detected,
            "source_digest": source_digest(text),
            "review_revision": 5,
            "regions": [{**automatic, "bbox": [60, 60, 90, 90], "redaction_disabled": True}],
            "region_exclusions": [automatic],
            "locked_types": ["PHONE"],
        }
        snapshot = build_snapshot(
            source_text=text, detected_map=detected, reviewed_map=reviewed,
            hints=[], entity_types=["PHONE"], extra_rule_ids=[],
            enable_raner=False, enable_ocr=False,
        )
        _, reset, updated = project_snapshot(
            snapshot, source_text=text, current_map=reviewed,
            entity_types=["PHONE"], extra_rule_ids=[], reset_review=True,
        )
        self.assertEqual(reset["regions"][0]["bbox"], automatic["bbox"])
        self.assertFalse(reset["regions"][0]["redaction_disabled"])
        self.assertEqual(reset["region_exclusions"], [])
        self.assertEqual(reset["locked_types"], [])
        self.assertGreater(reset["review_revision"], 5)
        self.assertEqual(updated["review"]["regions"][0]["bbox"], automatic["bbox"])

    def test_projection_filters_optional_rules_and_preserves_hidden_exclusions(self) -> None:
        text = "甲项123，乙项456"
        first = {
            "id": "a",
            "original_text": "123",
            "redacted_text": "{{其他_0001}}",
            "entity_type": "OTHER",
            "source": "regex",
            "confidence": 1.0,
            "start": 2,
            "end": 5,
            "rule_id": "rule-a",
        }
        second = {
            **first,
            "id": "b",
            "original_text": "456",
            "redacted_text": "{{其他_0002}}",
            "start": 8,
            "end": 11,
            "rule_id": "rule-b",
        }
        detected = _map([first, second])
        reviewed = {
            **detected,
            "source_digest": source_digest(text),
        }
        snapshot = build_snapshot(
            source_text=text,
            detected_map=detected,
            reviewed_map=reviewed,
            hints=[],
            entity_types=["OTHER"],
            extra_rule_ids=["rule-a", "rule-b"],
            enable_raner=False,
            enable_ocr=False,
        )

        _text, visible, snapshot = project_snapshot(
            snapshot,
            source_text=text,
            current_map=reviewed,
            entity_types=["OTHER"],
            extra_rule_ids=["rule-a"],
        )
        self.assertEqual(
            [item["rule_id"] for item in visible["items"]],
            ["rule-a"],
        )

        excluded = {
            **visible,
            "items": [],
            "exclusions": [first],
            "review_revision": 1,
        }
        _text, email_only, snapshot = project_snapshot(
            snapshot,
            source_text=text,
            current_map=excluded,
            entity_types=["OTHER"],
            extra_rule_ids=["rule-b"],
        )
        self.assertEqual(
            [item["rule_id"] for item in email_only["items"]],
            ["rule-b"],
        )

        _text, first_again, _snapshot = project_snapshot(
            snapshot,
            source_text=text,
            current_map=email_only,
            entity_types=["OTHER"],
            extra_rule_ids=["rule-a"],
        )
        self.assertEqual(first_again["items"], [])
        self.assertEqual(
            [item["rule_id"] for item in first_again["exclusions"]],
            ["rule-a"],
        )

    def test_projection_merges_fresh_legal_regulations_into_stale_snapshot(self) -> None:
        text = (
            "按照《中华人民共和国政府采购法》、《中华人民共和国政府采购\n"
            "法实施条例》、《政府采购货物和服务招标投标管理办法》审查"
        )
        stale = {
            "id": "LEGAL_REGULATION_0001",
            "original_text": "《中华人民共和国政府采购法》",
            "redacted_text": "{{法律法规_0001}}",
            "entity_type": "LEGAL_REGULATION",
            "source": "legal-regulation",
            "confidence": 0.95,
            "start": text.index("《中华人民共和国政府采购法》"),
            "end": text.index("《中华人民共和国政府采购法》")
            + len("《中华人民共和国政府采购法》"),
        }
        detected = _map([stale])
        reviewed = {**detected, "source_digest": source_digest(text)}
        snapshot = build_snapshot(
            source_text=text,
            detected_map=detected,
            reviewed_map=reviewed,
            hints=[],
            entity_types=["LEGAL_REGULATION"],
            extra_rule_ids=[],
            enable_raner=False,
            enable_ocr=False,
        )
        redacted, projected, updated = project_snapshot(
            snapshot,
            source_text=text,
            current_map=reviewed,
            entity_types=["LEGAL_REGULATION"],
            extra_rule_ids=[],
        )
        titles = [item["original_text"].replace("\n", "") for item in projected["items"]]
        self.assertIn("《中华人民共和国政府采购法》", titles)
        self.assertIn("《中华人民共和国政府采购法实施条例》", titles)
        self.assertIn("《政府采购货物和服务招标投标管理办法》", titles)
        self.assertEqual(len(projected["items"]), 3)
        self.assertIn("{{", redacted)
        # Enriched candidates persist so the next reproject keeps them.
        cand_titles = [
            item["original_text"].replace("\n", "")
            for item in updated["candidates"]["items"]
            if item.get("entity_type") == "LEGAL_REGULATION"
        ]
        self.assertGreaterEqual(len(cand_titles), 3)

    def test_projection_legal_title_displaces_nested_organization(self) -> None:
        text = "依据《昆明市人民政府办公厅关于推进政府购买服务的实施意见》办理"
        org = {
            "id": "ORGANIZATION_0001",
            "original_text": "昆明市人民政府办公厅",
            "redacted_text": "{{机构_0001}}",
            "entity_type": "ORGANIZATION",
            "source": "modelscope-raner",
            "confidence": 0.9,
            "start": text.index("昆明市人民政府办公厅"),
            "end": text.index("昆明市人民政府办公厅") + len("昆明市人民政府办公厅"),
        }
        detected = _map([org])
        reviewed = {**detected, "source_digest": source_digest(text)}
        snapshot = build_snapshot(
            source_text=text,
            detected_map=detected,
            reviewed_map=reviewed,
            hints=[],
            entity_types=["LEGAL_REGULATION", "ORGANIZATION"],
            extra_rule_ids=[],
            enable_raner=False,
            enable_ocr=False,
        )
        _text, projected, _updated = project_snapshot(
            snapshot,
            source_text=text,
            current_map=reviewed,
            entity_types=["LEGAL_REGULATION", "ORGANIZATION"],
            extra_rule_ids=[],
        )
        titles = [item["original_text"] for item in projected["items"]]
        self.assertIn("《昆明市人民政府办公厅关于推进政府购买服务的实施意见》", titles)
        self.assertNotIn("昆明市人民政府办公厅", titles)


    def test_projection_keeps_an_unconfirmed_field_missing_from_the_candidates(self) -> None:
        text = "甲项123，乙项456"
        candidate = {
            "id": "a",
            "original_text": "123",
            "redacted_text": "{{其他_0001}}",
            "entity_type": "OTHER",
            "source": "regex",
            "confidence": 1.0,
            "start": 2,
            "end": 5,
        }
        handpicked = {
            **candidate,
            "id": "b",
            "original_text": "456",
            "redacted_text": "{{其他_0002}}",
            "start": 8,
            "end": 11,
        }
        detected = _map([candidate])
        reviewed = {**detected, "source_digest": source_digest(text)}
        snapshot = build_snapshot(
            source_text=text,
            detected_map=detected,
            reviewed_map=reviewed,
            hints=[],
            entity_types=["OTHER"],
            extra_rule_ids=[],
            enable_raner=False,
            enable_ocr=False,
        )

        redacted, projected, _snapshot = project_snapshot(
            snapshot,
            source_text=text,
            current_map={**reviewed, "items": [candidate, handpicked]},
            entity_types=["OTHER"],
            extra_rule_ids=[],
        )
        self.assertEqual(
            [item["original_text"] for item in projected["items"]],
            ["123", "456"],
        )
        self.assertNotIn("123", redacted)
        self.assertNotIn("456", redacted)


class RecognitionSnapshotApiTest(unittest.TestCase):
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
                "email": "snapshot-user@example.com", "username": "snapshot-user",
                "password": "secret12",
                "display_name": "Snapshot User",
            },
        )
        self.assertEqual(registered.status_code, 200, registered.text)

    def tearDown(self) -> None:
        for key, value in self.previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self.tmp.cleanup()

    def _upload_and_capture(self) -> tuple[str, str, dict]:
        text = (
            "联系人：张三，联系电话：13800138000，"
            "电子邮箱：zhangsan@example.com，"
            "身份证号：110101199001011234。"
        )
        uploaded = self.client.post(
            "/api/documents/upload",
            files={"file": ("合同.txt", text.encode("utf-8"), "text/plain")},
        )
        self.assertEqual(uploaded.status_code, 200, uploaded.text)
        document_id = uploaded.json()["id"]
        recognized = self.client.post(
            "/api/redact-text",
            json={
                "document_id": document_id,
                "source_file": "合同.txt",
                "text": text,
                "entity_types": ["PHONE"],
                "extra_rule_ids": [],
                "capture_recognition_snapshot": True,
                "snapshot_entity_types": ["PERSON", "PHONE", "EMAIL", "ID_CARD"],
                "snapshot_extra_rule_ids": [],
                "enable_raner": False,
                "enable_ocr": False,
            },
        )
        self.assertEqual(recognized.status_code, 200, recognized.text)
        return document_id, text, recognized.json()

    def test_legacy_document_can_remove_a_field_without_running_recognition(self) -> None:
        text = "联系电话：13800138000，电子邮箱：legacy@example.com。"
        uploaded = self.client.post(
            "/api/documents/upload",
            files={"file": ("旧合同.txt", text.encode("utf-8"), "text/plain")},
        )
        self.assertEqual(uploaded.status_code, 200, uploaded.text)
        document_id = uploaded.json()["id"]
        legacy = self.client.post(
            "/api/redact-text",
            json={
                "document_id": document_id,
                "source_file": "旧合同.txt",
                "text": text,
                "entity_types": ["PHONE", "EMAIL"],
                "extra_rule_ids": [],
                "enable_raner": False,
                "enable_ocr": False,
            },
        )
        self.assertEqual(legacy.status_code, 200, legacy.text)
        self.assertNotIn("recognition_snapshot_cached", legacy.json())

        with patch(
            "app.api.routers.workbench.engine.redact_text_payload",
            side_effect=AssertionError("removing a field must not run recognition"),
        ):
            reduced = self.client.post(
                "/api/reproject-redaction",
                json={
                    "document_id": document_id,
                    "source_text": text,
                    "entity_types": ["PHONE"],
                    "extra_rule_ids": [],
                    "enable_raner": False,
                    "enable_ocr": False,
                    "allow_existing_map_reduction": True,
                },
            )

        self.assertEqual(reduced.status_code, 200, reduced.text)
        payload = reduced.json()
        self.assertTrue(payload["recognition_reused"])
        self.assertEqual(payload["recognition_source"], "existing_map")
        self.assertEqual(
            {item["entity_type"] for item in payload["redaction_map"]["items"]},
            {"PHONE"},
        )
        self.assertIn("legacy@example.com", payload["redacted_text"])
        self.assertNotIn("13800138000", payload["redacted_text"])

    def test_field_selection_reuses_full_snapshot_without_running_recognizer(self) -> None:
        document_id, text, recognized = self._upload_and_capture()
        self.assertEqual(
            {item["entity_type"] for item in recognized["redaction_map"]["items"]},
            {"PHONE"},
        )
        self.assertTrue(recognized["recognition_snapshot_cached"])

        with patch(
            "app.api.routers.workbench.engine.redact_text_payload",
            side_effect=AssertionError("cached projection must not run recognition"),
        ):
            projected = self.client.post(
                "/api/reproject-redaction",
                json={
                    "document_id": document_id,
                    "entity_types": ["EMAIL", "ID_CARD"],
                    "extra_rule_ids": [],
                    "enable_raner": False,
                    "enable_ocr": False,
                    "redaction_mode": "placeholder",
                },
            )

        self.assertEqual(projected.status_code, 200, projected.text)
        payload = projected.json()
        self.assertTrue(payload["recognition_reused"])
        self.assertEqual(
            {item["entity_type"] for item in payload["redaction_map"]["items"]},
            {"EMAIL", "ID_CARD"},
        )
        self.assertIn("13800138000", payload["redacted_text"])
        self.assertNotIn("zhangsan@example.com", payload["redacted_text"])
        self.assertNotIn("110101199001011234", payload["redacted_text"])
        self.assertEqual(payload["source_text"], text)

        stored = self.client.get(f"/api/documents/{document_id}")
        self.assertEqual(stored.status_code, 200, stored.text)
        self.assertEqual(stored.json()["redactedText"], payload["redacted_text"])
        self.assertNotIn("recognitionSnapshot", stored.json())

    def test_changed_source_invalidates_snapshot_instead_of_using_stale_offsets(self) -> None:
        document_id, text, _recognized = self._upload_and_capture()
        changed = self.client.put(
            f"/api/documents/{document_id}",
            json={"workspace": {"sourceText": f"补充内容。\n{text}"}},
        )
        self.assertEqual(changed.status_code, 200, changed.text)

        projected = self.client.post(
            "/api/reproject-redaction",
            json={
                "document_id": document_id,
                "entity_types": ["EMAIL"],
                "extra_rule_ids": [],
                "enable_raner": False,
                "enable_ocr": False,
            },
        )
        self.assertEqual(projected.status_code, 409, projected.text)
        self.assertIn(
            "重新识别",
            projected.json().get("detail") or projected.json().get("error", ""),
        )

    def test_pdf_mode_selection_has_one_persisted_document_source_of_truth(self) -> None:
        document_id, _text, _recognized = self._upload_and_capture()
        projected = self.client.post(
            "/api/reproject-redaction",
            json={
                "document_id": document_id,
                "entity_types": ["PHONE"],
                "extra_rule_ids": [],
                "enable_raner": False,
                "enable_ocr": False,
                "redaction_mode": "asterisk",
            },
        )
        self.assertEqual(projected.status_code, 200, projected.text)
        self.assertEqual(projected.json()["redaction_map"]["redaction_mode"], "asterisk")

        stored = self.client.get(f"/api/documents/{document_id}")
        self.assertEqual(stored.status_code, 200, stored.text)
        self.assertEqual(stored.json()["sourceFile"]["redactionMode"], "asterisk")
        self.assertEqual(stored.json()["redactionMap"]["redaction_mode"], "asterisk")

        word = self.client.post(
            "/api/reproject-redaction",
            json={
                "document_id": document_id,
                "entity_types": ["PHONE"],
                "extra_rule_ids": [],
                "enable_raner": False,
                "enable_ocr": False,
                "redaction_mode": "word_placeholder",
            },
        )
        self.assertEqual(word.status_code, 200, word.text)
        self.assertEqual(word.json()["redaction_map"]["redaction_mode"], "placeholder")
        stored = self.client.get(f"/api/documents/{document_id}").json()
        self.assertEqual(stored["sourceFile"]["redactionMode"], "word_placeholder")
        self.assertEqual(stored["redactionMap"]["redaction_mode"], "placeholder")

    def test_whitelist_change_invalidates_cached_candidates(self) -> None:
        document_id, _text, _recognized = self._upload_and_capture()
        created = self.client.post(
            "/api/redaction-config/whitelist",
            json={"values": ["zhangsan@example.com"]},
        )
        self.assertEqual(created.status_code, 200, created.text)

        projected = self.client.post(
            "/api/reproject-redaction",
            json={
                "document_id": document_id,
                "entity_types": ["EMAIL"],
                "extra_rule_ids": [],
                "enable_raner": False,
                "enable_ocr": False,
            },
        )
        self.assertEqual(projected.status_code, 409, projected.text)
        self.assertIn(
            "白名单",
            projected.json().get("detail") or projected.json().get("error", ""),
        )

    def test_whitelisted_value_leaves_the_map_on_the_next_recognition(self) -> None:
        text = "联系人：张三，电子邮箱：zhangsan@example.com，备用邮箱：li@example.com。"
        uploaded = self.client.post(
            "/api/documents/upload",
            files={"file": ("合同.txt", text.encode("utf-8"), "text/plain")},
        )
        self.assertEqual(uploaded.status_code, 200, uploaded.text)
        payload = {
            "document_id": uploaded.json()["id"],
            "source_file": "合同.txt",
            "text": text,
            "entity_types": ["EMAIL"],
            "extra_rule_ids": [],
            "capture_recognition_snapshot": True,
            "snapshot_entity_types": ["EMAIL"],
            "snapshot_extra_rule_ids": [],
            "enable_raner": False,
            "enable_ocr": False,
        }
        first = self.client.post("/api/redact-text", json=payload)
        self.assertEqual(first.status_code, 200, first.text)
        self.assertIn(
            "zhangsan@example.com",
            [item["original_text"] for item in first.json()["redaction_map"]["items"]],
        )
        created = self.client.post(
            "/api/redaction-config/whitelist",
            json={"values": ["zhangsan@example.com"]},
        )
        self.assertEqual(created.status_code, 200, created.text)

        again = self.client.post("/api/redact-text", json=payload)
        self.assertEqual(again.status_code, 200, again.text)
        values = [item["original_text"] for item in again.json()["redaction_map"]["items"]]
        self.assertNotIn("zhangsan@example.com", values)
        self.assertIn("li@example.com", values)
        self.assertIn("zhangsan@example.com", again.json()["redacted_text"])

    def test_office_snapshot_projects_before_first_export(self) -> None:
        from docx import Document

        source = "电话13800138000，邮箱office@example.com"
        stream = BytesIO()
        document = Document()
        document.add_paragraph(source)
        document.save(stream)
        data = stream.getvalue()
        uploaded = self.client.post(
            "/api/documents/upload",
            files={
                "file": (
                    "office.docx",
                    data,
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                )
            },
        )
        self.assertEqual(uploaded.status_code, 200, uploaded.text)

        recognized = self.client.post(
            "/api/redact-docx",
            json={
                "document_id": uploaded.json()["id"],
                "filename": "office.docx",
                "file_base64": base64.b64encode(data).decode("ascii"),
                "entity_types": ["PHONE"],
                "extra_rule_ids": [],
                "capture_recognition_snapshot": True,
                "snapshot_entity_types": ["PHONE", "EMAIL"],
                "snapshot_extra_rule_ids": [],
                "enable_raner": False,
                "enable_ocr": False,
            },
        )
        self.assertEqual(recognized.status_code, 200, recognized.text)
        self.assertEqual(
            {item["entity_type"] for item in recognized.json()["redaction_map"]["items"]},
            {"PHONE"},
        )
        with TemporaryDirectory() as tmp:
            output = Path(tmp) / "redacted.docx"
            output.write_bytes(base64.b64decode(recognized.json()["file_base64"]))
            from app.formats.docx.docx_io import extract_docx_text

            rendered = extract_docx_text(output)
        self.assertNotIn("13800138000", rendered)
        self.assertIn("office@example.com", rendered)

    def test_pdf_preview_export_failure_does_not_discard_auto_recognition(self) -> None:
        source = "联系电话13800138000"
        uploaded = self.client.post(
            "/api/documents/upload",
            files={"file": ("contract.pdf", b"%PDF-test", "application/pdf")},
        )
        self.assertEqual(uploaded.status_code, 200, uploaded.text)
        document_id = uploaded.json()["id"]
        detected_map = _map(
            [
                {
                    "id": "PHONE_0001",
                    "original_text": "13800138000",
                    "redacted_text": "{{电话_0001}}",
                    "entity_type": "PHONE",
                    "source": "regex",
                    "confidence": 1.0,
                    "start": 4,
                    "end": 15,
                }
            ]
        )
        compute_result = {
            "filename": "contract_脱敏.pdf",
            "source_text": source,
            "redacted_text": "联系电话{{电话_0001}}",
            "file_base64": "stale-full-snapshot-pdf",
            "redacted_preview_pdf_base64": "stale-full-snapshot-pdf",
            "redacted_preview_pdf_error": "",
            "redaction_map": detected_map,
            "redaction_hints": [],
            "recognizers": {"regex": True, "raner": False, "ocr": False},
            "pdf_meta": {"pages_using_ocr": []},
        }
        safety_error = "PDF 字段在原文与版面中的出现次数不一致，已停止导出，避免漏脱敏。"

        with (
            patch(
                "app.api.routers.workbench.engine.redact_pdf_payload",
                return_value=compute_result,
            ),
            patch(
                "app.api.routers.workbench.engine.export_redacted_pdf_payload",
                side_effect=ValueError(safety_error),
            ),
        ):
            recognized = self.client.post(
                "/api/redact-pdf",
                json={
                    "document_id": document_id,
                    "filename": "contract.pdf",
                    "file_base64": base64.b64encode(b"%PDF-test").decode("ascii"),
                    "entity_types": ["PHONE"],
                    "extra_rule_ids": [],
                    "capture_recognition_snapshot": True,
                    "snapshot_entity_types": ["PHONE", "EMAIL"],
                    "snapshot_extra_rule_ids": [],
                    "enable_raner": False,
                    "enable_ocr": False,
                    "redaction_mode": "placeholder",
                },
            )

        self.assertEqual(recognized.status_code, 200, recognized.text)
        payload = recognized.json()
        self.assertEqual(
            [item["original_text"] for item in payload["redaction_map"]["items"]],
            ["13800138000"],
        )
        self.assertEqual(payload["redacted_text"], "联系电话{{电话_0001}}")
        self.assertTrue(payload["recognition_snapshot_cached"])
        self.assertEqual(payload["file_base64"], "")
        self.assertEqual(payload["redacted_preview_pdf_base64"], "")
        self.assertEqual(payload["redacted_preview_pdf_error"], safety_error)

        listing = self.client.get("/api/documents").json()["items"]
        stored = next(item for item in listing if item["id"] == document_id)
        self.assertEqual(stored["status"], "redacted")
        self.assertTrue(stored["has_map"])
        details = self.client.get(f"/api/documents/{document_id}").json()
        self.assertEqual(details["sourceFile"].get("redactedBase64", ""), "")
        self.assertEqual(
            details["sourceFile"]["redactedPreviewPdfError"],
            safety_error,
        )

    def test_initial_pdf_recognition_persists_word_placeholder_ui_mode(self) -> None:
        source = "联系电话13800138000"
        uploaded = self.client.post(
            "/api/documents/upload",
            files={"file": ("contract.pdf", b"%PDF-test", "application/pdf")},
        )
        document_id = uploaded.json()["id"]
        detected_map = _map(
            [
                {
                    "id": "PHONE_0001",
                    "original_text": "13800138000",
                    "redacted_text": "{{电话_0001}}",
                    "entity_type": "PHONE",
                    "source": "regex",
                    "confidence": 1.0,
                    "start": 4,
                    "end": 15,
                }
            ]
        )
        compute_result = {
            "filename": "contract_脱敏.pdf",
            "source_text": source,
            "redacted_text": "联系电话{{电话_0001}}",
            "file_base64": "",
            "redacted_preview_pdf_base64": "",
            "redaction_map": detected_map,
            "redaction_hints": [],
            "recognizers": {"regex": True, "raner": False, "ocr": False},
            "pdf_meta": {"pages_using_ocr": []},
        }
        rendered_pdf = base64.b64encode(b"rendered-placeholder-pdf").decode("ascii")
        export_result = {
            **compute_result,
            "file_base64": rendered_pdf,
            "redacted_preview_pdf_base64": rendered_pdf,
            "redaction_map": {
                **detected_map,
                "redaction_mode": "placeholder",
                "pdf_layout": {
                    "PHONE_0001": [
                        {
                            "page": 1,
                            "bbox": [0.1, 0.2, 0.3, 0.25],
                            "coordinate_space": "normalized",
                        }
                    ]
                },
            },
            "restorable": True,
        }

        with (
            patch(
                "app.api.routers.workbench.engine.redact_pdf_payload",
                return_value=compute_result,
            ),
            patch(
                "app.api.routers.workbench.engine.export_redacted_pdf_payload",
                return_value=export_result,
            ),
        ):
            recognized = self.client.post(
                "/api/redact-pdf",
                json={
                    "document_id": document_id,
                    "filename": "contract.pdf",
                    "file_base64": base64.b64encode(b"%PDF-test").decode("ascii"),
                    "entity_types": ["PHONE"],
                    "extra_rule_ids": [],
                    "capture_recognition_snapshot": True,
                    "snapshot_entity_types": ["PHONE"],
                    "snapshot_extra_rule_ids": [],
                    "enable_raner": False,
                    "enable_ocr": False,
                    "redaction_mode": "word_placeholder",
                },
            )

        self.assertEqual(recognized.status_code, 200, recognized.text)
        self.assertEqual(
            recognized.json()["redaction_map"]["redaction_mode"],
            "placeholder",
        )
        details = self.client.get(f"/api/documents/{document_id}").json()
        self.assertEqual(
            details["sourceFile"]["redactionMode"],
            "placeholder",
        )
        self.assertEqual(
            details["redactionMap"]["redaction_mode"],
            "placeholder",
        )
        self.assertEqual(
            details["redactionMap"]["pdf_layout"]["PHONE_0001"][0]["page"],
            1,
        )

    def test_fresh_restart_clears_all_document_review_and_persists_new_result(self) -> None:
        for capture_snapshot in (False, True):
            with self.subTest(capture_snapshot=capture_snapshot):
                document_id, text, recognized = self._upload_and_capture()
                rmap = recognized["redaction_map"]
                manual = {
                    "id": "manual", "original_text": "联系人",
                    "redacted_text": "{{职位_0001}}", "entity_type": "JOB_TITLE",
                    "source": "manual", "confidence": 1.0,
                    "start": 0, "end": 3, "confirmed": True,
                }
                region = {
                    "id": "manual-box", "page": 1, "bbox": [10, 10, 30, 30],
                    "entity_type": "SEAL", "source": "manual",
                    "confidence": 1.0, "confirmed": True,
                }
                edited_map = {
                    **rmap, "items": [manual], "exclusions": rmap["items"],
                    "regions": [region], "region_exclusions": [region],
                    "locked_types": ["PHONE"], "review_revision": 10,
                }
                saved = self.client.put(
                    f"/api/documents/{document_id}",
                    json={"workspace": {"redactionMap": edited_map}},
                )
                self.assertEqual(saved.status_code, 200, saved.text)
                response = self.client.post("/api/redact-text", json={
                    "document_id": document_id, "text": text,
                    "source_file": "合同.txt", "existing_map": edited_map,
                    "entity_types": ["PHONE"], "extra_rule_ids": [],
                    "capture_recognition_snapshot": capture_snapshot,
                    "snapshot_entity_types": ["PHONE", "EMAIL"],
                    "snapshot_extra_rule_ids": [],
                    "enable_raner": False, "enable_ocr": False,
                    "reset_review": True,
                })
                self.assertEqual(response.status_code, 200, response.text)
                result = response.json()
                reset = result["redaction_map"]
                self.assertEqual([i["original_text"] for i in reset["items"]], ["13800138000"])
                self.assertFalse(any(i["confirmed"] for i in reset["items"]))
                for key in ("exclusions", "regions", "region_exclusions", "locked_types"):
                    self.assertEqual(reset[key], [], key)
                self.assertGreater(reset["review_revision"], 10)
                self.assertTrue(result["redacted_text"].startswith("联系人"))
                self.assertNotIn("13800138000", result["redacted_text"])
                reloaded = self.client.get(f"/api/documents/{document_id}").json()
                self.assertEqual(reloaded["redactionMap"], reset)
                self.assertEqual(reloaded["redactedText"], result["redacted_text"])

    def test_reset_review_clears_manual_edits_and_exclusions(self) -> None:
        document_id, text, recognized = self._upload_and_capture()
        rmap = recognized["redaction_map"]
        phone_item = rmap["items"][0]
        edited_map = {
            **rmap,
            "items": [
                {
                    "id": "MANUAL_1",
                    "original_text": "联系人",
                    "redacted_text": "{{职位_0001}}",
                    "entity_type": "JOB_TITLE",
                    "source": "manual",
                    "confidence": 1.0,
                    "start": text.index("联系人"),
                    "end": text.index("联系人") + 3,
                    "confirmed": True,
                }
            ],
            "exclusions": [phone_item],
            "review_revision": 5,
        }
        saved = self.client.put(
            f"/api/documents/{document_id}",
            json={"workspace": {"redactionMap": edited_map}},
        )
        self.assertEqual(saved.status_code, 200, saved.text)

        reset_res = self.client.post(
            "/api/reproject-redaction",
            json={
                "document_id": document_id,
                "source_text": text,
                "entity_types": ["PHONE"],
                "extra_rule_ids": [],
                "enable_raner": False,
                "enable_ocr": False,
                "redaction_mode": "placeholder",
                "reset_review": True,
            },
        )
        self.assertEqual(reset_res.status_code, 200, reset_res.text)
        reset_map = reset_res.json()["redaction_map"]
        self.assertEqual([i["original_text"] for i in reset_map["items"]], ["13800138000"])
        self.assertEqual(reset_map["exclusions"], [])
        self.assertGreater(reset_map["review_revision"], 5)

    def test_blacklist_single_file_exclusion_survives_reprojection_even_when_stored_in_review(self) -> None:
        self.client.post(
            "/api/redaction-config/blacklist",
            json={"values": ["张三"], "entity_type": "PERSON"},
        )
        document_id, text, recognized = self._upload_and_capture()
        rmap = recognized["redaction_map"]
        person_item = next(item for item in rmap["items"] if item["original_text"] == "张三")
        # First save with 张三 confirmed in items (stored_review has 张三 in items)
        self.client.put(
            f"/api/documents/{document_id}",
            json={"workspace": {"redactionMap": {**rmap, "review_revision": 2}}},
        )
        # Now user cancels 张三 in this file only (moves to exclusions with source='blacklist', blacklist_override=True)
        cancelled_map = {
            **rmap,
            "items": [item for item in rmap["items"] if item["original_text"] != "张三"],
            "exclusions": [{**person_item, "source": "blacklist", "blacklist_override": True}],
            "review_revision": 3,
        }
        self.client.put(
            f"/api/documents/{document_id}",
            json={"workspace": {"redactionMap": cancelled_map}},
        )
        reprojected = self.client.post(
            "/api/reproject-redaction",
            json={
                "document_id": document_id,
                "source_text": text,
                "entity_types": ["PHONE"],
                "extra_rule_ids": [],
                "enable_raner": False,
                "enable_ocr": False,
                "redaction_mode": "placeholder",
            },
        )
        self.assertEqual(reprojected.status_code, 200, reprojected.text)
        proj_map = reprojected.json()["redaction_map"]
        self.assertNotIn("张三", [i["original_text"] for i in proj_map["items"]])
        self.assertIn("张三", [i["original_text"] for i in proj_map["exclusions"]])

    def test_custom_types_prerecognized_and_reprojected_without_rerunning_recognizer(self) -> None:
        # 1. Create a custom type before upload, but do NOT include it in initial selected entity_types
        created = self.client.post(
            "/api/redaction-config/custom-types",
            json={"name": "测试字段", "examples": ["张三"]},
        )
        self.assertEqual(created.status_code, 200, created.text)
        custom_type = created.json()
        custom_code = custom_type["code"]

        document_id, text, recognized = self._upload_and_capture()
        # Initially only PHONE is selected, so 张三 is not in projected items yet
        self.assertEqual(
            [i["original_text"] for i in recognized["redaction_map"]["items"]],
            ["13800138000"],
        )

        # 2. Toggling the custom type ON reuses the snapshot without running recognition
        with patch(
            "app.api.routers.workbench.engine.redact_text_payload",
            side_effect=AssertionError("toggling custom type must not run recognition"),
        ):
            toggled_on = self.client.post(
                "/api/reproject-redaction",
                json={
                    "document_id": document_id,
                    "source_text": text,
                    "entity_types": ["PHONE", custom_code],
                    "extra_rule_ids": [],
                    "enable_raner": False,
                    "enable_ocr": False,
                },
            )
        self.assertEqual(toggled_on.status_code, 200, toggled_on.text)
        self.assertTrue(toggled_on.json()["recognition_reused"])
        self.assertEqual(
            {i["original_text"] for i in toggled_on.json()["redaction_map"]["items"]},
            {"13800138000", "张三"},
        )

        # 3. Updating custom type examples (removing 张三, adding 合同) also reprojects without running recognition
        updated = self.client.put(
            f"/api/redaction-config/custom-types/{custom_type['id']}",
            json={"examples": ["联系人"]},
        )
        self.assertEqual(updated.status_code, 200, updated.text)

        with patch(
            "app.api.routers.workbench.engine.redact_text_payload",
            side_effect=AssertionError("updating custom type examples must not run recognition"),
        ):
            after_update = self.client.post(
                "/api/reproject-redaction",
                json={
                    "document_id": document_id,
                    "source_text": text,
                    "entity_types": ["PHONE", custom_code],
                    "extra_rule_ids": [],
                    "enable_raner": False,
                    "enable_ocr": False,
                },
            )
        self.assertEqual(after_update.status_code, 200, after_update.text)
        self.assertTrue(after_update.json()["recognition_reused"])
        self.assertEqual(
            {i["original_text"] for i in after_update.json()["redaction_map"]["items"]},
            {"13800138000", "联系人"},
        )


if __name__ == "__main__":
    unittest.main()
