"""Excel preview HTML and cell grids live on disk, not inside documents.workspace_json."""

import base64
import csv
import io
import json
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from fastapi.testclient import TestClient

VIEW_KEYS = ("previewHtml", "redactedPreviewHtml", "workbook", "redactedWorkbook")


def _xlsx_bytes() -> bytes:
    from app.formats.xlsx.delimited_io import to_xlsx

    rows = [
        ["姓名", "电话", "备注"],
        ["张三", "13800138000", "联系人"],
        ["李四", "13900139000", "<b>不是标签</b> \"引号\""],
    ]
    with TemporaryDirectory() as tmp:
        source, target = Path(tmp) / "名单.csv", Path(tmp) / "名单.xlsx"
        buffer = io.StringIO()
        csv.writer(buffer).writerows(rows)
        source.write_text(buffer.getvalue(), encoding="utf-8")
        to_xlsx(source, target)
        return target.read_bytes()


class XlsxViewStorageTest(unittest.TestCase):
    def test_sheet_endpoint_is_small_and_warm_reads_do_not_reparse_the_workbook(self):
        from app.services import document_service as docs
        import app.core.db as db_mod
        from sqlalchemy import event

        doc = self._upload()
        url = f"/api/documents/{doc['id']}/sheets/0"
        first = self.client.get(url)
        self.assertEqual(first.status_code, 200, first.text)
        self.assertEqual(set(first.json()), {"sourceFile"})
        self.assertEqual(set(first.json()["sourceFile"]), {"workbook"})
        self.assertIn("rows", first.json()["sourceFile"]["workbook"]["sheets"][0])
        statements = []
        def observe(conn, cursor, statement, parameters, context, executemany):
            statements.append(statement)
        event.listen(db_mod.engine, "before_cursor_execute", observe)
        try:
            with patch.object(docs, "project_workbook", side_effect=AssertionError("warm read decoded the full grid")), \
                 patch.object(docs, "to_workbench", side_effect=AssertionError("full document was loaded")):
                warm = self.client.get(url)
                self.assertEqual(warm.status_code, 200, warm.text)
                self.assertEqual(first.json(), warm.json())
        finally:
            event.remove(db_mod.engine, "before_cursor_execute", observe)
        document_queries = [sql for sql in statements if "FROM documents" in sql]
        self.assertTrue(document_queries)
        for sql in document_queries:
            self.assertNotIn("documents.source_text", sql)
            self.assertNotIn("documents.workspace_json", sql)

    def test_authenticated_sheet_uses_preview_scheduling_while_reading(self):
        from app.core import preview_scheduling
        from app.services import document_service as docs

        doc = self._upload()
        workbook_sheet = docs.workbook_sheet

        def read(*args, **kwargs):
            self.assertFalse(preview_scheduling._idle.is_set())
            return workbook_sheet(*args, **kwargs)

        with patch.object(docs, "workbook_sheet", side_effect=read) as sheet:
            response = self.client.get(f"/api/documents/{doc['id']}/sheets/0")
        self.assertEqual(response.status_code, 200, response.text)
        sheet.assert_called_once()
        self.assertTrue(preview_scheduling._idle.is_set())

    def test_sheet_endpoint_validates_index_views_and_document_ownership(self):
        doc = self._upload()
        base = f"/api/documents/{doc['id']}/sheets"
        self.assertEqual(self.client.get(f"{base}/-1").status_code, 400)
        self.assertEqual(self.client.get(f"{base}/999").status_code, 400)
        self.assertEqual(self.client.get(f"{base}/0?views=originalBase64").status_code, 400)
        self.client.post("/api/auth/logout")
        self.client.post("/api/auth/register", json={"email": "bob@example.com", "username": "bob",
                                                  "password": "secret12", "display_name": "bob"})
        self.assertEqual(self.client.get(f"{base}/0").status_code, 404)

    def test_sheet_cache_invalidates_after_source_changes_and_recovers_from_corruption(self):
        from app.services import document_service as docs
        from app.services.workbook_view_cache import _cache_path
        import app.core.db as db_mod
        from app.core.orm import Document

        doc = self._upload()
        url = f"/api/documents/{doc['id']}/sheets/0"
        self.client.get(url)
        with db_mod.SessionLocal() as session:
            path = docs._view_path(session.get(Document, doc["id"]), "workbook")
        workbook = json.loads(path.read_bytes())
        workbook["sheets"][0]["name"] = "Changed"
        path.write_text(json.dumps(workbook), encoding="utf-8")
        changed = self.client.get(url)
        self.assertEqual(changed.json()["sourceFile"]["workbook"]["sheetNames"], ["Changed"])
        _cache_path(path, 0).write_text("broken", encoding="utf-8")
        recovered = self.client.get(url)
        self.assertEqual(recovered.status_code, 200, recovered.text)
        self.assertEqual(recovered.json(), changed.json())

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
        import app.core.db as db_mod
        self.client.close()
        if db_mod.engine is not None:
            db_mod.engine.dispose()
        for key, value in self.previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self.tmp.cleanup()

    def _upload(self):
        response = self.client.post(
            "/api/documents/upload",
            files={"file": ("名单.xlsx", _xlsx_bytes(), "application/octet-stream")},
        )
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def _row(self, document_id):
        import app.core.db as db_mod
        from app.core.orm import Document

        with db_mod.SessionLocal() as session:
            return session.get(Document, document_id).workspace_json

    def _set_row(self, document_id, workspace):
        import app.core.db as db_mod
        from app.core.orm import Document

        with db_mod.SessionLocal() as session:
            session.get(Document, document_id).workspace_json = json.dumps(workspace, ensure_ascii=False)
            session.commit()

    def _stored_file(self, document_id):
        return json.loads(self._row(document_id)).get("sourceFile") or {}

    def _get(self, document_id, **params):
        response = self.client.get(f"/api/documents/{document_id}", params=params)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def _views(self, source_file):
        return {key: source_file.get(key) for key in VIEW_KEYS}

    def _on_disk_views(self, document_id):
        """The grids stored on disk, before a response projects them to one sheet."""
        import app.core.db as db_mod
        from app.core.orm import Document
        from app.services import document_service as docs

        with db_mod.SessionLocal() as session:
            row = session.get(Document, document_id)
            views = {}
            for key in VIEW_KEYS:
                path = docs._view_path(row, key)
                views[key] = json.loads(path.read_bytes()) if path.is_file() else None
            return views

    def _listed(self, document_id):
        items = self.client.get("/api/documents/workspaces").json()["items"]
        return next(item for item in items if item["id"] == document_id)

    def test_upload_keeps_views_out_of_the_row_and_serves_them_on_request(self):
        from app.services import engine

        doc = self._upload()
        parsed = engine.read_xlsx_payload(
            {"filename": "名单.xlsx", "file_base64": base64.b64encode(_xlsx_bytes()).decode()}
        )
        self.assertTrue(parsed["workbook"]["sheets"])
        catalog = doc["sourceFile"]["workbook"]
        self.assertTrue(catalog["partial"])
        self.assertEqual(catalog["sheetCount"], len(parsed["workbook"]["sheets"]))
        self.assertNotIn("rows", catalog["sheets"][0])
        self.assertEqual(catalog["sheets"][0]["name"], parsed["workbook"]["sheets"][0]["name"])
        self.assertIsNone(doc["sourceFile"]["redactedWorkbook"])
        self.assertNotIn("previewHtml", doc["sourceFile"])

        stored = self._stored_file(doc["id"])
        self.assertNotIn("workbook", stored)
        self.assertNotIn("previewHtml", stored)
        self.assertNotIn("<table", self._row(doc["id"]))

        full = self._get(doc["id"])["sourceFile"]
        self.assertTrue(full["workbook"]["partial"])
        self.assertNotIn("rows", full["workbook"]["sheets"][0])
        self.assertEqual(full["previewHtml"], parsed["preview_html"])
        self.assertEqual(full["redactedPreviewHtml"], "")
        self.assertIsNone(full["redactedWorkbook"])
        self.assertEqual(self._views(self._get(doc["id"], blobs=0)["sourceFile"]), self._views(full))

        grid = self._get(doc["id"], views="workbook", sheet=0)["sourceFile"]
        one = grid["workbook"]
        parsed_sheets = parsed["workbook"]["sheets"]
        self.assertEqual(one["sheetIndex"], 0)
        self.assertEqual(one["activeSheet"], 0)
        self.assertEqual(one["sheetNames"], [sheet.get("name") or "" for sheet in parsed_sheets])
        self.assertEqual(len(one["ranges"]), len(parsed_sheets))
        for spec, sheet in zip(one["ranges"], parsed_sheets):
            self.assertEqual(spec["start"], sheet["start"])
            self.assertEqual(spec["end"], sheet["end"])
            self.assertNotIn("rows", spec)
        self.assertEqual(len(one["sheets"]), 1)
        self.assertIn("rows", one["sheets"][0])
        self.assertEqual(one["sheets"], [parsed_sheets[0]])
        self.assertNotIn("previewHtml", grid)
        self.assertTrue(grid["originalBase64"])

        bare = self._get(doc["id"], blobs=0, views="none")["sourceFile"]
        self.assertFalse(any(bare.get(key) for key in VIEW_KEYS))
        self.assertEqual(bare["type"], "xlsx")

    def test_workspaces_boot_payload_carries_no_views(self):
        doc = self._upload()
        full = self._get(doc["id"])
        listed = self._listed(doc["id"])
        self.assertFalse(any(listed["sourceFile"].get(key) for key in VIEW_KEYS))
        self.assertEqual(listed["sourceFile"]["type"], "xlsx")
        self.assertEqual(listed["sourceText"], full["sourceText"])

        legacy = json.loads(self._row(doc["id"]))
        legacy["sourceFile"].update(self._views(full["sourceFile"]))
        self._set_row(doc["id"], legacy)
        self.assertFalse(any(self._listed(doc["id"])["sourceFile"].get(key) for key in VIEW_KEYS))
        self.assertEqual(self._views(self._get(doc["id"])["sourceFile"]), self._views(full["sourceFile"]))

    def test_autosave_without_views_keeps_them_and_answers_without_them(self):
        doc = self._upload()
        full = self._get(doc["id"])
        source_file = {key: value for key, value in full["sourceFile"].items() if key not in VIEW_KEYS}
        source_file.pop("originalBase64", None)
        saved = self.client.put(
            f"/api/documents/{doc['id']}",
            json={"workspace": {**full, "sourceFile": source_file, "sourceText": "改过了"}},
        )
        self.assertEqual(saved.status_code, 200, saved.text)
        self.assertNotIn("workbook", saved.json()["sourceFile"])
        self.assertNotIn("previewHtml", saved.json()["sourceFile"])

        again = self._get(doc["id"])
        self.assertEqual(again["sourceText"], "改过了")
        self.assertEqual(self._views(again["sourceFile"]), self._views(full["sourceFile"]))

    def test_saving_the_full_workspace_back_changes_nothing(self):
        doc = self._upload()
        full = self._get(doc["id"])
        saved = self.client.put(f"/api/documents/{doc['id']}", json={"workspace": full})
        self.assertEqual(saved.status_code, 200, saved.text)
        self.assertEqual(self._views(self._get(doc["id"])["sourceFile"]), self._views(full["sourceFile"]))
        self.assertNotIn("<table", self._row(doc["id"]))

    def test_rows_written_before_the_change_still_serve_and_move_out_on_save(self):
        doc = self._upload()
        full = self._get(doc["id"])
        legacy = json.loads(self._row(doc["id"]))
        legacy["sourceFile"].update(
            {key: value for key, value in self._on_disk_views(doc["id"]).items() if value not in (None, "")}
        )
        self._set_row(doc["id"], legacy)
        import app.core.db as db_mod
        from app.services import document_service as docs
        from app.core.orm import Document

        with db_mod.SessionLocal() as session:
            row = session.get(Document, doc["id"])
            for key in docs.VIEW_KEYS:
                docs._view_path(row, key).unlink(missing_ok=True)

        self.assertEqual(self._views(self._get(doc["id"])["sourceFile"]), self._views(full["sourceFile"]))
        self.assertIn("<table", self._row(doc["id"]))

        self.client.put(
            f"/api/documents/{doc['id']}",
            json={"workspace": {"sourceText": full["sourceText"], "sourceFile": {"name": "名单.xlsx", "type": "xlsx"}}},
        )
        self.assertNotIn("<table", self._row(doc["id"]))
        self.assertEqual(self._views(self._get(doc["id"])["sourceFile"]), self._views(full["sourceFile"]))

    def test_explicitly_emptied_view_is_cleared(self):
        doc = self._upload()
        self.client.put(
            f"/api/documents/{doc['id']}",
            json={"workspace": {"sourceFile": {"redactedWorkbook": {"sheets": [{"name": "x"}]}}}},
        )
        echoed = self._get(doc["id"])["sourceFile"]["redactedWorkbook"]
        self.assertTrue(echoed["partial"])
        self.assertEqual(echoed["sheets"][0]["name"], "x")
        self.assertEqual(
            self._get(doc["id"], sheet=0)["sourceFile"]["redactedWorkbook"]["sheets"],
            [{"name": "x", "start": 0, "end": 0}],
        )

        self.client.put(
            f"/api/documents/{doc['id']}",
            json={"workspace": {"sourceFile": {"redactedWorkbook": None}}},
        )
        self.assertIsNone(self._get(doc["id"])["sourceFile"]["redactedWorkbook"])
        self.assertTrue(self._get(doc["id"])["sourceFile"]["workbook"])

    def test_redacting_a_stored_workbook_keeps_the_redacted_views_on_disk(self):
        doc = self._upload()
        result = self.client.post(
            "/api/redact-xlsx",
            json={
                "filename": "名单.xlsx",
                "file_base64": base64.b64encode(_xlsx_bytes()).decode("ascii"),
                "document_id": doc["id"],
                "enable_raner": False,
                "existing_map": {},
            },
        )
        self.assertEqual(result.status_code, 200, result.text)
        payload = result.json()
        self.assertTrue(payload["redacted_workbook"]["sheets"][0].get("rows"))
        self.assertNotIn("13800138000", json.dumps(payload["redacted_workbook"], ensure_ascii=False))

        self.assertNotIn("preview_html", payload)
        self.assertNotIn("redacted_preview_html", payload)

        again = self._get(doc["id"], sheet=0)
        redacted_sheet = again["sourceFile"]["redactedWorkbook"]["sheets"][0]
        self.assertEqual(redacted_sheet, payload["redacted_workbook"]["sheets"][0])
        self.assertNotIn("13800138000", json.dumps(redacted_sheet, ensure_ascii=False))
        self.assertNotIn("<table", self._get(doc["id"])["sourceFile"].get("redactedPreviewHtml") or "")
        self.assertEqual(
            again["sourceFile"]["workbook"]["sheets"][0]["name"],
            doc["sourceFile"]["workbook"]["sheets"][0]["name"],
        )
        self.assertEqual(again["status"], "redacted")
        stored = self._stored_file(doc["id"])
        for key in ("workbook", "redactedWorkbook", "previewHtml"):
            self.assertNotIn(key, stored)
        self.assertNotIn("<table", str(stored.get("redactedPreviewHtml") or ""))

    def test_migration_moves_inline_views_and_proves_nothing_changed(self):
        doc = self._upload()
        full = self._get(doc["id"])
        legacy = json.loads(self._row(doc["id"]))
        legacy["sourceFile"].update(
            {key: value for key, value in self._on_disk_views(doc["id"]).items() if value not in (None, "")}
        )
        self._set_row(doc["id"], legacy)
        import app.core.db as db_mod
        from app.services import document_service as docs
        from app.core.blob_migration import externalize_stored_blobs
        from app.core.orm import Document

        with db_mod.SessionLocal() as session:
            row = session.get(Document, doc["id"])
            for key in docs.VIEW_KEYS:
                docs._view_path(row, key).unlink(missing_ok=True)
            seen, changed, removed = externalize_stored_blobs(session)
            session.commit()
        self.assertEqual((seen, changed), (1, 1))
        self.assertGreater(removed, 0)
        self.assertNotIn("<table", self._row(doc["id"]))
        self.assertEqual(self._views(self._get(doc["id"])["sourceFile"]), self._views(full["sourceFile"]))

    def test_deleting_the_document_removes_its_views(self):
        doc = self._upload()
        import app.core.db as db_mod
        from app.services import document_service as docs
        from app.core.orm import Document

        with db_mod.SessionLocal() as session:
            path = docs._view_path(session.get(Document, doc["id"]), "workbook")
        self.assertTrue(path.is_file())
        self.assertEqual(self.client.delete(f"/api/documents/{doc['id']}").status_code, 200)
        self.assertFalse(path.exists())

    def test_sheet_query_keeps_names_and_ranges_for_sheets_without_rows(self):
        doc = self._upload()
        stored = self._on_disk_views(doc["id"])["workbook"]
        first = stored["sheets"][0]
        second = json.loads(json.dumps(first))
        second["name"] = "附件"
        span = max(1, int(first.get("end") or 0) - int(first.get("start") or 0))
        second["start"] = int(first.get("end") or 0) + 1
        second["end"] = second["start"] + span
        stored["sheets"] = [first, second]
        import app.core.db as db_mod
        from app.core.orm import Document
        from app.services import document_service as docs

        with db_mod.SessionLocal() as session:
            path = docs._view_path(session.get(Document, doc["id"]), "workbook")
        path.write_text(json.dumps(stored, ensure_ascii=False), encoding="utf-8")

        body = self._get(doc["id"], views="workbook", sheet=0)["sourceFile"]["workbook"]
        self.assertEqual(body["sheetNames"], [first.get("name") or "", "附件"])
        self.assertEqual(body["activeSheet"], 0)
        self.assertEqual(
            [(item["index"], item["name"], item["start"], item["end"]) for item in body["ranges"]],
            [
                (0, first.get("name") or "", first["start"], first["end"]),
                (1, "附件", second["start"], second["end"]),
            ],
        )
        self.assertTrue(all("rows" not in item for item in body["ranges"]))
        self.assertEqual(len(body["sheets"]), 1)
        self.assertIn("rows", body["sheets"][0])
        self.assertEqual(body["sheets"][0]["name"], first.get("name") or "")

        # Grids saved before sheet ranges existed still expose cell offsets.
        legacy = json.loads(json.dumps(stored))
        for sheet in legacy["sheets"]:
            sheet.pop("start", None)
            sheet.pop("end", None)
        path.write_text(json.dumps(legacy, ensure_ascii=False), encoding="utf-8")
        from_cells = self._get(doc["id"], views="workbook", sheet=0)["sourceFile"]["workbook"]
        cell_starts = [
            cell["start"]
            for row in second["rows"]
            for cell in row["cells"]
            if "start" in cell
        ]
        cell_ends = [
            cell["end"]
            for row in second["rows"]
            for cell in row["cells"]
            if "end" in cell
        ]
        self.assertEqual(from_cells["ranges"][1]["name"], "附件")
        self.assertEqual(from_cells["ranges"][1]["start"], min(cell_starts))
        self.assertEqual(from_cells["ranges"][1]["end"], max(cell_ends))
        self.assertNotIn("rows", from_cells["ranges"][1])
        self.assertEqual(len(from_cells["sheets"]), 1)
        self.assertIn("rows", from_cells["sheets"][0])


if __name__ == "__main__":
    unittest.main()
