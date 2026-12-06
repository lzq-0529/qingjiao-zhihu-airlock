"""A 200 response alone is insufficient: browsers enforce module-script MIME types."""
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from fastapi.testclient import TestClient


class ModuleWorkerDeliveryTest(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        root = Path(self.tmp.name)
        ui = root / "ui"
        (ui / "assets").mkdir(parents=True)
        (ui / "index.html").write_text("<html>shell</html>", encoding="utf-8")
        (ui / "assets/pdf.worker-test.mjs").write_text("export const worker = true;", encoding="utf-8")
        (ui / "assets/file.bin").write_bytes(b"binary")
        self.previous = {key: os.environ.get(key) for key in ("SZZZ_UI_DIR", "SZZZ_DATA_DIR", "SZZZ_LEXICON_ISOLATE")}
        os.environ.update(SZZZ_UI_DIR=str(ui), SZZZ_DATA_DIR=str(root / "data"), SZZZ_LEXICON_ISOLATE="1")
        import app.core.db as db
        self.old_db = db.engine, db.SessionLocal
        db.engine = db.SessionLocal = None
        from app.api.web import create_app
        self.client = TestClient(create_app())

    def tearDown(self):
        import app.core.db as db
        self.client.close()
        if db.engine is not None:
            db.engine.dispose()
        db.engine, db.SessionLocal = self.old_db
        for key, value in self.previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self.tmp.cleanup()

    def test_worker_is_javascript_even_with_an_incomplete_os_mime_database(self):
        with patch("mimetypes.guess_type", return_value=("application/octet-stream", None)):
            response = self.client.get("/assets/pdf.worker-test.mjs")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["content-type"], "application/javascript")
        self.assertEqual(response.text, "export const worker = true;")
        self.assertIn("immutable", response.headers["cache-control"])

    def test_worker_can_revalidate_without_a_body(self):
        first = self.client.get("/assets/pdf.worker-test.mjs")
        again = self.client.get("/assets/pdf.worker-test.mjs", headers={"If-None-Match": first.headers["etag"]})
        self.assertEqual(again.status_code, 304)
        self.assertEqual(again.content, b"")

    def test_missing_worker_is_not_the_html_shell(self):
        response = self.client.get("/assets/missing.mjs")
        self.assertEqual(response.status_code, 404)
        self.assertNotIn("<html>", response.text)

    def test_other_download_types_are_not_changed(self):
        response = self.client.get("/assets/file.bin")
        self.assertEqual(response.headers["content-type"], "application/octet-stream")
