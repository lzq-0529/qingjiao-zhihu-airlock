import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from fastapi.testclient import TestClient


class QuickTunnelRedirectTest(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.env = patch.dict(
            os.environ,
            {"SZZZ_DATA_DIR": str(Path(self.tmp.name) / "data"), "SZZZ_PUBLIC_ORIGIN": "https://app.example.com"},
            clear=False,
        )
        self.env.start()
        import app.core.db as db_mod

        db_mod.engine = None
        db_mod.SessionLocal = None
        from app.api.web import create_app

        self.client = TestClient(create_app(), follow_redirects=False)

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def test_quick_tunnel_host_goes_to_real_domain_with_path_and_query(self):
        response = self.client.get("/ops?tab=visits", headers={"host": "old-words-here.trycloudflare.com"})
        self.assertEqual(response.status_code, 301)
        self.assertEqual(response.headers["location"], "https://app.example.com/ops?tab=visits")

    def test_non_get_keeps_its_method(self):
        response = self.client.post("/api/track", content="{}", headers={"host": "old.trycloudflare.com"})
        self.assertEqual(response.status_code, 308)

    def test_real_domain_and_lan_address_are_served(self):
        for host in ("app.example.com", "10.90.3.170:8765", "127.0.0.1:8765"):
            response = self.client.get("/api/auth/config", headers={"host": host})
            self.assertEqual(response.status_code, 200, host)

    def test_empty_origin_disables_redirect(self):
        with patch.dict(os.environ, {"SZZZ_PUBLIC_ORIGIN": ""}, clear=False):
            response = self.client.get("/api/auth/config", headers={"host": "old.trycloudflare.com"})
        self.assertEqual(response.status_code, 200)


if __name__ == "__main__":
    unittest.main()
