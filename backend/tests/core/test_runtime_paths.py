import gzip
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi.testclient import TestClient

from app.core.runtime_paths import app_root, resolve_ui_file, ui_dir


class AppRootTest(unittest.TestCase):
    def test_default_root_is_the_repository_root(self):
        previous = os.environ.pop("SZZZ_APP_ROOT", None)
        try:
            root = app_root()
        finally:
            if previous is not None:
                os.environ["SZZZ_APP_ROOT"] = previous
        self.assertTrue((root / "apps" / "china").is_dir() and (root / ".gitignore").is_file())


class RuntimePathsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.ui = self.root / "ui"
        self.ui.mkdir()
        (self.ui / "index.html").write_text("<html>ok</html>", encoding="utf-8")
        assets = self.ui / "assets"
        assets.mkdir()
        (assets / "app.js").write_text("console.log(1)", encoding="utf-8")
        self.previous_ui = os.environ.get("SZZZ_UI_DIR")
        os.environ["SZZZ_UI_DIR"] = str(self.ui)

    def tearDown(self):
        if self.previous_ui is None:
            os.environ.pop("SZZZ_UI_DIR", None)
        else:
            os.environ["SZZZ_UI_DIR"] = self.previous_ui
        self.tmp.cleanup()

    def test_ui_dir_finds_index(self):
        self.assertEqual(ui_dir(), self.ui.resolve())

    def test_resolve_root_and_asset(self):
        self.assertEqual(resolve_ui_file("/"), self.ui.resolve() / "index.html")
        self.assertEqual(resolve_ui_file("/assets/app.js"), self.ui.resolve() / "assets" / "app.js")

    def test_reject_path_escape(self):
        self.assertIsNone(resolve_ui_file("/../secret.txt"))
        self.assertIsNone(resolve_ui_file("/missing.js"))


class OfficePreviewDeliveryTest(unittest.TestCase):
    """The Office runtime is tens of megabytes; it must revalidate and compress."""

    def setUp(self):
        self.tmp = TemporaryDirectory()
        root = Path(self.tmp.name)
        self.ui = root / "ui"
        (self.ui / "onlyoffice-preview" / "sdkjs" / "word").mkdir(parents=True)
        (self.ui / "index.html").write_text("<html>ok</html>", encoding="utf-8")
        self.sdk = self.ui / "onlyoffice-preview" / "sdkjs" / "word" / "sdk-all.js"
        self.sdk.write_text("var sdk = 1;\n" * 5000, encoding="utf-8")
        self.previous = {
            key: os.environ.get(key)
            for key in ("SZZZ_UI_DIR", "SZZZ_DATA_DIR", "SZZZ_LEXICON_ISOLATE")
        }
        os.environ["SZZZ_UI_DIR"] = str(self.ui)
        os.environ["SZZZ_DATA_DIR"] = str(root / "data")
        os.environ["SZZZ_LEXICON_ISOLATE"] = "1"
        import app.core.db as db_mod

        db_mod.engine = None
        db_mod.SessionLocal = None
        from app.api.web import create_app

        self.client = TestClient(create_app())

    def tearDown(self):
        for key, value in self.previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self.tmp.cleanup()

    def test_office_asset_answers_a_revalidation_with_304(self):
        first = self.client.get("/onlyoffice-preview/sdkjs/word/sdk-all.js")
        self.assertEqual(first.status_code, 200)
        etag = first.headers["etag"]
        self.assertIn("max-age", first.headers["cache-control"])

        again = self.client.get(
            "/onlyoffice-preview/sdkjs/word/sdk-all.js",
            headers={"If-None-Match": etag},
        )
        self.assertEqual(again.status_code, 304)
        self.assertEqual(again.content, b"")

    def test_office_asset_is_compressed_on_the_wire(self):
        with self.client.stream(
            "GET", "/onlyoffice-preview/sdkjs/word/sdk-all.js",
            headers={"Accept-Encoding": "gzip"},
        ) as response:
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.headers["content-encoding"], "gzip")
            wire = b"".join(response.iter_raw())
            raw = self.sdk.read_bytes()
            self.assertLess(len(wire), len(raw) // 2)
            self.assertEqual(gzip.decompress(wire), raw)
            # Streamed gzip may omit Content-Length; validate it when supplied.
            if response.headers.get("content-length") is not None:
                self.assertEqual(int(response.headers["content-length"]), len(wire))

    def test_app_shell_is_never_cached(self):
        response = self.client.get("/redact")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["cache-control"], "no-cache")

    def test_missing_office_asset_still_404s_instead_of_serving_the_shell(self):
        response = self.client.get("/onlyoffice-preview/sdkjs/word/missing.js")
        self.assertEqual(response.status_code, 404)
