"""File bytes live on disk, not inside documents.workspace_json."""

import base64
import json
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi.testclient import TestClient


PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)


class DocumentBlobStorageTest(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        root = Path(self.tmp.name)
        self.previous = {
            key: os.environ.get(key)
            for key in ("SZZZ_DATA_DIR", "SZZZ_ADMIN_USERNAME", "SZZZ_ADMIN_PASSWORD")
        }
        os.environ["SZZZ_DATA_DIR"] = str(root / "data")
        os.environ["SZZZ_ADMIN_USERNAME"] = "admin"
        os.environ["SZZZ_ADMIN_PASSWORD"] = "admin12345"
        import app.core.db as db_mod

        db_mod.engine = None
        db_mod.SessionLocal = None
        from app.api.web import create_app

        self.client = TestClient(create_app())
        self.client.post(
            "/api/auth/register",
            json={"email": "alice@example.com", "username": "alice", "password": "secret12", "display_name": "alice"},
        )

    def tearDown(self):
        for key, value in self.previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self.tmp.cleanup()

    def _upload(self, name="合同.txt", data="联系人：李四，电话13800138000。".encode("utf-8")):
        response = self.client.post("/api/documents/upload", files={"file": (name, data, "text/plain")})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def _row(self, document_id):
        import app.core.db as db_mod
        from app.core.orm import Document

        with db_mod.SessionLocal() as session:
            doc = session.get(Document, document_id)
            return doc.workspace_json

    def test_write_failure_does_not_commit_revision_and_retry_persists_bytes(self):
        import errno
        from unittest.mock import patch
        from app.core import storage

        doc = self._upload()
        url = f"/api/documents/{doc['id']}"
        def save(revision, data):
            return self.client.put(url, json={"workspace": {
                "redactionMap": {"review_revision": revision, "items": []},
                "sourceFile": {"redactedBase64": base64.b64encode(data).decode(),
                               "redactedName": "review.txt", "renderedMapRevision": revision},
            }})
        self.assertEqual(save(1, b"first").status_code, 200)
        with patch.object(storage, "write_path", side_effect=OSError(errno.ENOSPC, "full")):
            failed = save(2, b"second")
        self.assertEqual(failed.status_code, 507, failed.text)
        current = self.client.get(url).json()
        self.assertEqual(current["redactionMap"]["review_revision"], 1)
        self.assertEqual(base64.b64decode(current["sourceFile"]["redactedBase64"]), b"first")
        self.assertEqual(save(2, b"second").status_code, 200)
        self.assertEqual(base64.b64decode(self.client.get(url).json()["sourceFile"]["redactedBase64"]), b"second")

    def test_conflicting_manual_review_and_idempotent_layout_refresh(self):
        doc = self._upload()
        url = f"/api/documents/{doc['id']}"
        text = doc["sourceText"]
        def manual(label, token, kind):
            start = text.index(label)
            return dict(id=label, original_text=label, redacted_text=token, entity_type=kind,
                        source="manual", confidence=1, start=start, end=start+len(label))
        name = manual("李四", "{{人名_0001}}", "PERSON")
        phone = manual("13800138000", "{{电话_0001}}", "PHONE")
        def put(rev, entries, **derived):
            mapping = {"review_revision": rev, "items": entries, **derived}
            return self.client.put(url, json={"workspace": {"redactionMap": mapping}})
        self.assertEqual(put(1, [name]).status_code, 200)
        self.assertEqual(put(2, [name, phone]).status_code, 200)
        self.assertEqual(put(2, [name]).status_code, 409)
        self.assertEqual(put(2, [name, phone], pdf_layout={}, statistics={}).status_code, 200)
        self.assertEqual(put(1, [name]).status_code, 200)
        self.assertEqual(len(self.client.get(url).json()["redactionMap"]["items"]), 2)
        # A new revision can undo a previous decision.
        self.assertEqual(put(3, [name]).status_code, 200)

    def test_reset_review_redaction_advances_revision_past_persisted_review(self):
        doc = self._upload()
        url = f"/api/documents/{doc['id']}"
        text = doc["sourceText"]
        start = text.index("李四")
        manual_item = dict(
            id="PERSON_0001", original_text="李四", redacted_text="{{人名_0001}}",
            entity_type="PERSON", source="manual", confidence=1, start=start, end=start + 2,
        )
        saved = self.client.put(url, json={"workspace": {"redactionMap": {"review_revision": 4, "items": [manual_item]}}})
        self.assertEqual(saved.status_code, 200, saved.text)
        rerun = self.client.post("/api/redact-text", json={
            "document_id": doc["id"],
            "text": text,
            "entity_types": ["PHONE"],
            "enable_raner": False,
            "reset_review": True,
            "existing_map": {"review_revision": 1, "items": [manual_item]},
        })
        self.assertEqual(rerun.status_code, 200, rerun.text)
        new_map = rerun.json()["redaction_map"]
        self.assertGreater(new_map["review_revision"], 4)
        self.assertTrue(all(item["entity_type"] != "PERSON" for item in new_map["items"]))
        persisted = self.client.get(url).json()["redactionMap"]
        self.assertEqual(persisted["review_revision"], new_map["review_revision"])

    def test_metadata_only_save_cannot_relabel_an_older_render(self):
        doc = self._upload()
        url = f"/api/documents/{doc['id']}"
        sf = {"redactedName": "review.txt", "redactedBase64": base64.b64encode(b"first").decode(),
              "renderedMapRevision": 1}
        def put(revision, file):
            return self.client.put(url, json={"workspace": {
                "redactionMap": {"review_revision": revision, "items": []}, "sourceFile": file}})
        self.assertEqual(put(1, sf).status_code, 200)
        stale = put(2, {"renderedMapRevision": 2, "renderedFileSha256": "untrusted"})
        self.assertEqual(stale.status_code, 200)
        self.assertEqual(stale.json()["sourceFile"]["renderedMapRevision"], 1)
        repeated = put(2, {**sf, "renderedMapRevision": 2})
        self.assertEqual(repeated.json()["sourceFile"]["renderedMapRevision"], 1)

    def test_word_unverified_client_output_and_different_source_cannot_replace_review(self):
        import io
        from docx import Document
        word = Document()
        word.add_paragraph("Example: 13800138000")
        stream = io.BytesIO()
        word.save(stream)
        raw = stream.getvalue()
        doc = self._upload("source.docx", raw)
        url = f"/api/documents/{doc['id']}"
        recognized = self.client.post("/api/redact-docx", json={
            "document_id": doc["id"], "entity_types": ["PHONE"], "enable_raner": False})
        self.assertEqual(recognized.status_code, 200, recognized.text)
        current = self.client.get(url, params={"blobs": "false"}).json()
        mapping = dict(current["redactionMap"], review_revision=4)
        self.assertTrue(mapping["source_digest"])
        payload = {"redactionMap": mapping, "sourceFile": {
            "renderedMapRevision": 4, "redactedName": current["sourceFile"]["redactedName"],
            "redactedBase64": base64.b64encode(raw).decode()}}
        saved = self.client.put(url, json={"workspace": payload})
        self.assertEqual(saved.status_code, 200, saved.text)
        self.assertEqual(saved.json()["sourceFile"]["renderedMapRevision"], -1)
        self.assertFalse(self.client.get(url).json()["sourceFile"].get("redactedBase64"))
        for revision in (1, 5):
            different = dict(mapping, source_digest="other-document-digest", review_revision=revision, items=[])
            conflict = self.client.put(url, json={"workspace": {"redactionMap": different}})
            self.assertEqual(conflict.status_code, 409, conflict.text)
        reopened = self.client.get(url, params={"blobs": "false"}).json()["redactionMap"]
        self.assertEqual(reopened["review_revision"], 4)
        self.assertEqual(reopened["source_digest"], mapping["source_digest"])
        self.assertEqual(reopened["items"], mapping["items"])
        downloaded = self.client.get("/api/documents/archive", params={
            "ids": doc["id"], "single": "true", "include": "redacted", "redact_names": "false"})
        self.assertEqual(downloaded.status_code, 200, downloaded.text[:200])
        body = "".join(p.text for p in Document(io.BytesIO(downloaded.content)).paragraphs)
        self.assertNotIn("13800138000", body)
        self.assertIn("{{", body)

    def test_reprojected_word_image_label_invalidates_same_revision_export(self):
        import io
        import zipfile
        from docx import Document
        from PIL import Image

        image = io.BytesIO()
        Image.new("RGB", (250, 70), "orange").save(image, format="PNG")
        word = Document()
        word.sections[0].header.paragraphs[0].add_run().add_picture(io.BytesIO(image.getvalue()))
        word.add_paragraph("Phone: 13800138000")
        original = io.BytesIO()
        word.save(original)
        doc = self._upload("with-image.docx", original.getvalue())
        url = f"/api/documents/{doc['id']}"
        region = dict(id="image-box", page=1, bbox=[0.05, 0.03, 0.30, 0.10], entity_type="LOGO",
                      source="manual-region", confidence=1, confirmed=True, recognized_text="AAAAA",
                      coordinate_space="normalized")
        first = self.client.post("/api/export-redacted-docx", json={
            "document_id": doc["id"], "preview": True, "redaction_mode": "placeholder",
            "redaction_map": {"items": [], "regions": [region], "review_revision": 1}})
        self.assertEqual(first.status_code, 200, first.text[:160])
        def embedded_image(raw):
            with zipfile.ZipFile(io.BytesIO(raw)) as archive:
                return archive.read("word/media/image1.png")
        first_image = embedded_image(base64.b64decode(first.json()["file_base64"]))
        self.assertNotEqual(first_image, image.getvalue())
        mapping = self.client.get(url, params={"blobs": "false"}).json()["redactionMap"]
        mapping["regions"][0]["recognized_text"] = "ZZZZZ"
        saved = self.client.put(url, json={"workspace": {"redactionMap": mapping}})
        self.assertEqual(saved.status_code, 200, saved.text[:160])
        self.assertEqual(saved.json()["sourceFile"]["renderedMapRevision"], -1)
        downloaded = self.client.get("/api/documents/archive", params={
            "ids": doc["id"], "single": "true", "include": "redacted", "redact_names": "false"})
        self.assertEqual(downloaded.status_code, 200, downloaded.text[:160])
        self.assertNotEqual(embedded_image(downloaded.content), first_image)

    def test_archive_rechecks_committed_word_edits_during_zip_assembly(self):
        self._check_archive_word_edit(single=False)

    def test_single_word_download_rechecks_committed_edits(self):
        self._check_archive_word_edit(single=True)

    def _check_archive_word_edit(self, single):
        import io
        import threading
        import zipfile
        from concurrent.futures import ThreadPoolExecutor
        from unittest.mock import patch
        from docx import Document

        marker = "BlueMarker"
        document = Document()
        document.add_paragraph("Test phone 13800138000 " + marker)
        stream = io.BytesIO()
        document.save(stream)
        names = ("first.docx",) if single else ("first.docx", "second.docx")
        docs = [self._upload(name, stream.getvalue()) for name in names]
        for doc in docs:
            r = self.client.post("/api/redact-docx", json={
                "document_id": doc["id"], "entity_types": ["PHONE"], "enable_raner": False})
            self.assertEqual(r.status_code, 200, r.text[:160])
        ids = ",".join(doc["id"] for doc in docs)
        url = f"/api/documents/{docs[0]['id']}"
        ws = self.client.get(url, params={"blobs": "false"}).json()
        mapping = ws["redactionMap"]
        start = ws["sourceText"].index(marker)
        mapping["items"].append(dict(id="manual-marker", original_text=marker, redacted_text="{{机构_0999}}",
            entity_type="ORGANIZATION", source="manual", confidence=1, start=start, end=start+len(marker)))
        mapping["review_revision"] += 1
        member_written, release = threading.Event(), threading.Event()
        original_write = zipfile.ZipFile.writestr
        def pause_after_first_member(archive, name, data, *args, **kwargs):
            result = original_write(archive, name, data, *args, **kwargs)
            if isinstance(name, str) and name.startswith("脱敏文件/") and not member_written.is_set():
                member_written.set()
                self.assertTrue(release.wait(15))
            return result
        pause = patch.object(zipfile.ZipFile, "writestr", pause_after_first_member)
        if single:
            from app.api.routers import documents
            render = documents._redacted_file
            def pause_after_render(doc, user):
                result = render(doc, user)
                member_written.set()
                self.assertTrue(release.wait(15))
                return result
            pause = patch.object(documents, "_redacted_file", pause_after_render)
        params = {"include": "redacted", "ids": ids, "redact_names": "false", "single": str(single).lower()}
        with pause, ThreadPoolExecutor(1) as pool:
            download = pool.submit(self.client.get, "/api/documents/archive", params=params)
            try:
                self.assertTrue(member_written.wait(15))
                saved = self.client.put(url, json={"workspace": {"redactionMap": mapping}})
                self.assertEqual(saved.status_code, 200, saved.text[:160])
            finally:
                release.set()
            response = download.result(timeout=15)
        def first_paragraphs(response):
            data = response.content
            if not single:
                with zipfile.ZipFile(io.BytesIO(data)) as archive:
                    member = next(n for n in archive.namelist() if n.startswith("脱敏文件/"))
                    data = archive.read(member)
            return " ".join(p.text for p in Document(io.BytesIO(data)).paragraphs)
        if response.status_code == 200:
            self.fail(f"concurrent download returned stale DOCX: {first_paragraphs(response)}")
        self.assertEqual(response.status_code, 409, response.text[:160])
        fresh = self.client.get("/api/documents/archive", params=params)
        self.assertEqual(fresh.status_code, 200, fresh.text[:160])
        self.assertNotIn(marker, first_paragraphs(fresh))
        self.assertIn("{{机构_0999}}", first_paragraphs(fresh))

    def test_workspace_column_never_stores_file_bytes(self):
        from app.services.document_service import BLOB_KEYS

        doc = self._upload()
        stored = json.loads(self._row(doc["id"]))
        for key in BLOB_KEYS:
            self.assertFalse(
                stored.get("sourceFile", {}).get(key),
                f"{key} must not be persisted into workspace_json",
            )
        self.assertLess(len(self._row(doc["id"])), 4096)

    def test_word_region_detection_reports_pdf_conversion_failure(self):
        from io import BytesIO
        from unittest.mock import patch
        from docx import Document
        from app.formats.office import office_preview_pdf

        word = Document()
        word.add_paragraph("印章样本")
        file = BytesIO()
        word.save(file)
        raw = file.getvalue()
        with patch.object(office_preview_pdf, "available", return_value=False):
            doc = self._upload("印章.docx", raw)
            supplied = {"file_base64": base64.b64encode(raw).decode(), "filename": "印章.docx"}
            for payload in ({"document_id": doc["id"]}, supplied):
                with self.subTest(path=list(payload)):
                    result = self.client.post("/api/detect-pdf-regions", json=payload)
                    self.assertEqual(result.status_code, 501, result.text)
                    self.assertIn("LibreOffice", result.text)
                    self.assertIn("另存为 PDF", result.text)
                    self.assertNotIn("重新导入", result.text)

        with patch.object(office_preview_pdf, "available", return_value=True), patch.object(
            office_preview_pdf, "preview_pdf", side_effect=RuntimeError("conversion failed")
        ):
            for payload in ({"document_id": doc["id"]}, supplied):
                with self.subTest(path=list(payload)):
                    result = self.client.post("/api/detect-pdf-regions", json=payload)
                    self.assertEqual(result.status_code, 422, result.text)
                    self.assertIn("无法生成", result.text)

    def test_pdf_endpoints_read_the_stored_upload_when_bytes_are_omitted(self):
        import hashlib

        import fitz

        pdf = fitz.open()
        page = pdf.new_page(width=595, height=842)
        writer = fitz.TextWriter(page.rect)
        writer.append((72, 120), "委托人张三签字", font=fitz.Font("china-ss"), fontsize=14)
        writer.write_text(page)
        data = pdf.tobytes()
        pdf.close()
        doc = self._upload("合同.pdf", data)

        regions = self.client.post("/api/detect-pdf-regions", json={"document_id": doc["id"]})
        self.assertEqual(regions.status_code, 200, regions.text)
        self.assertEqual(regions.json()["source_binary_digest"], hashlib.sha256(data).hexdigest())

        picked = self.client.post(
            "/api/pdf-text-at-region",
            json={
                "document_id": doc["id"],
                "page": 1,
                "bbox": [0.08, 0.10, 0.45, 0.18],
                "source_text": "委托人张三签字",
            },
        )
        self.assertEqual(picked.status_code, 200, picked.text)
        self.assertTrue(picked.json()["ranges"])

    def test_saving_answers_without_file_bytes(self):
        doc = self._upload()
        workspace = self.client.get(f"/api/documents/{doc['id']}").json()
        saved = self.client.put(f"/api/documents/{doc['id']}", json={"workspace": workspace})
        self.assertEqual(saved.status_code, 200, saved.text)
        self.assertFalse(saved.json()["sourceFile"].get("originalBase64"))

    def _pdf_bytes(self, text="委托人张三签字"):
        import fitz

        pdf = fitz.open()
        page = pdf.new_page(width=595, height=842)
        writer = fitz.TextWriter(page.rect)
        writer.append((72, 120), text, font=fitz.Font("china-ss"), fontsize=14)
        writer.write_text(page)
        data = pdf.tobytes()
        pdf.close()
        return data

    def test_workspaces_link_a_stored_pdf_instead_of_inlining_it(self):
        data = self._pdf_bytes()
        doc = self._upload("合同.pdf", data)
        items = self.client.get("/api/documents/workspaces").json()["items"]
        source_file = next(item for item in items if item["id"] == doc["id"])["sourceFile"]
        self.assertFalse(source_file.get("originalBase64"))
        link = source_file["blobUrls"]["originalBase64"]

        first = self.client.get(link)
        self.assertEqual(first.status_code, 200, first.text)
        self.assertEqual(first.content, data)
        self.assertEqual(first.headers["content-type"], "application/pdf")
        self.assertNotIn("content-encoding", first.headers)
        self.assertIn("immutable", first.headers["cache-control"])

        revalidated = self.client.get(link, headers={"If-None-Match": first.headers["etag"]})
        self.assertEqual(revalidated.status_code, 304)
        ranged = self.client.get(link, headers={"Range": "bytes=0-99"})
        self.assertEqual(ranged.status_code, 206)
        self.assertEqual(ranged.content, data[:100])
        stale = self.client.get(link.split("?")[0] + "?v=old")
        self.assertEqual(stale.content, data)
        self.assertIn("no-cache", stale.headers["cache-control"])

        light = self.client.get(f"/api/documents/{doc['id']}?blobs=0").json()["sourceFile"]
        self.assertFalse(light.get("originalBase64"))
        self.assertEqual(light["blobUrls"]["originalBase64"], link)

    def test_blob_links_are_private_and_never_stored(self):
        from app.api.web import create_app

        doc = self._upload("合同.pdf", self._pdf_bytes())
        link = f"/api/documents/{doc['id']}/blob/originalBase64"
        self.assertEqual(self.client.get(f"/api/documents/{doc['id']}/blob/workspace_json").status_code, 404)

        saved = self.client.put(
            f"/api/documents/{doc['id']}",
            json={"workspace": {"sourceFile": {"name": "合同.pdf", "type": "pdf", "blobUrls": {"originalBase64": "/elsewhere"}}}},
        )
        self.assertEqual(saved.status_code, 200, saved.text)
        self.assertNotIn("blobUrls", json.loads(self._row(doc["id"])).get("sourceFile", {}))
        self.assertTrue(saved.json()["sourceFile"]["blobUrls"]["originalBase64"].startswith(link))

        other = TestClient(create_app())
        other.post(
            "/api/auth/register",
            json={"email": "bob@example.com", "username": "bob", "password": "secret12", "display_name": "bob"},
        )
        self.assertEqual(other.get(link).status_code, 404)

    def test_get_document_still_serves_the_bytes(self):
        doc = self._upload()
        fetched = self.client.get(f"/api/documents/{doc['id']}").json()
        self.assertEqual(
            base64.b64decode(fetched["sourceFile"]["originalBase64"]),
            "联系人：李四，电话13800138000。".encode("utf-8"),
        )

    def test_saving_without_bytes_keeps_the_stored_file(self):
        doc = self._upload()
        workspace = self.client.get(f"/api/documents/{doc['id']}").json()
        source_file = {
            key: value
            for key, value in workspace["sourceFile"].items()
            if key != "originalBase64"
        }
        saved = self.client.put(
            f"/api/documents/{doc['id']}",
            json={"workspace": {**workspace, "sourceFile": source_file, "sourceText": "改过了"}},
        )
        self.assertEqual(saved.status_code, 200, saved.text)
        again = self.client.get(f"/api/documents/{doc['id']}").json()
        self.assertEqual(again["sourceText"], "改过了")
        self.assertEqual(
            base64.b64decode(again["sourceFile"]["originalBase64"]),
            "联系人：李四，电话13800138000。".encode("utf-8"),
        )

    def test_explicitly_emptied_blob_is_cleared(self):
        doc = self._upload("图.png", PNG)
        workspace = self.client.get(f"/api/documents/{doc['id']}").json()
        workspace["sourceFile"]["previewBase64"] = base64.b64encode(PNG).decode()
        self.client.put(f"/api/documents/{doc['id']}", json={"workspace": workspace})
        self.assertTrue(
            self.client.get(f"/api/documents/{doc['id']}").json()["sourceFile"]["previewBase64"]
        )

        workspace["sourceFile"]["previewBase64"] = ""
        self.client.put(f"/api/documents/{doc['id']}", json={"workspace": workspace})
        self.assertFalse(
            self.client.get(f"/api/documents/{doc['id']}").json()["sourceFile"]["previewBase64"]
        )

    def test_workspaces_endpoint_omits_bytes_but_keeps_review_state(self):
        from app.services.document_service import BLOB_KEYS

        doc = self._upload()
        full = self.client.get(f"/api/documents/{doc['id']}").json()

        response = self.client.get("/api/documents/workspaces")
        self.assertEqual(response.status_code, 200, response.text)
        items = response.json()["items"]
        self.assertEqual([item["id"] for item in items], [doc["id"]])

        listed = items[0]
        for key in BLOB_KEYS:
            self.assertFalse(listed["sourceFile"].get(key), key)
        # Everything the file queue renders survives the trim.
        for key in ("id", "name", "kind", "status", "sourceText", "hints", "sourceMode"):
            self.assertEqual(listed[key], full[key], key)
        self.assertEqual(listed["sourceFile"]["type"], full["sourceFile"]["type"])

    def test_list_reports_the_same_counts_as_the_full_workspace(self):
        doc = self._upload()
        workspace = self.client.get(f"/api/documents/{doc['id']}").json()
        workspace["redactionMap"] = {
            "items": [
                {
                    "id": "e1",
                    "original_text": "李四",
                    "redacted_text": "{{PERSON_0001}}",
                    "entity_type": "PERSON",
                    "source": "rule",
                    "confidence": "1",
                    "start": 4,
                    "end": 6,
                    "confirmed": True,
                }
            ],
            "statistics": {"total": 1},
        }
        self.client.put(f"/api/documents/{doc['id']}", json={"workspace": workspace})

        item = self.client.get("/api/documents").json()["items"][0]
        self.assertTrue(item["has_map"])
        self.assertEqual(item["entity_count"], 1)
        self.assertTrue(item["chat_safe"] or item["kind"] == "source")

    def test_docx_endpoints_and_archive_read_stored_upload_and_never_export_txt(self):
        import io
        from docx import Document as WordDocument

        buf = io.BytesIO()
        word = WordDocument()
        word.add_paragraph("委托人张三，电话13800138000。")
        word.save(buf)
        doc = self._upload("委托合同.docx", buf.getvalue())

        redacted = self.client.post(
            "/api/redact-docx",
            json={
                "document_id": doc["id"],
                "filename": "委托合同.docx",
                "file_base64": "",
                "enable_raner": False,
                "redaction_mode": "placeholder",
            },
        )
        self.assertEqual(redacted.status_code, 200, redacted.text)
        payload = redacted.json()
        self.assertTrue(payload["filename"].endswith(".docx"))
        self.assertTrue(payload["file_base64"])

        exported = self.client.post(
            "/api/export-redacted-docx",
            json={
                "document_id": doc["id"],
                "filename": "委托合同.docx",
                "file_base64": "",
                "redaction_map": payload["redaction_map"],
                "redaction_mode": "asterisk",
            },
        )
        self.assertEqual(exported.status_code, 200, exported.text)
        self.assertTrue(exported.json()["filename"].endswith(".docx"))
        self.assertTrue(exported.json()["file_base64"])

        archive = self.client.get(
            f"/api/documents/archive?include=redacted&single=true&ids={doc['id']}"
        )
        self.assertEqual(archive.status_code, 200)
        self.assertIn(".docx", archive.headers.get("content-disposition", ""))
        self.assertNotIn(".txt", archive.headers.get("content-disposition", ""))


if __name__ == "__main__":
    unittest.main()
