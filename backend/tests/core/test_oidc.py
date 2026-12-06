import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

import httpx
from fastapi.testclient import TestClient


def response(url, payload):
    return httpx.Response(
        200,
        json=payload,
        request=httpx.Request("GET", url),
    )


class OidcLoginTest(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.previous = {
            key: os.environ.get(key)
            for key in (
                "SZZZ_DATA_DIR",
                "SZZZ_ADMIN_USERNAME",
                "SZZZ_ADMIN_PASSWORD",
                "SZZZ_OIDC_ISSUER",
                "SZZZ_OIDC_CLIENT_ID",
                "SZZZ_OIDC_CLIENT_SECRET",
                "SZZZ_OIDC_REDIRECT_URI",
                "SZZZ_SECRET_KEY",
            )
        }
        os.environ.update(
            {
                "SZZZ_DATA_DIR": str(Path(self.tmp.name) / "data"),
                "SZZZ_ADMIN_USERNAME": "admin",
                "SZZZ_ADMIN_PASSWORD": "admin12345",
                "SZZZ_OIDC_ISSUER": "https://oa-id.example.test",
                "SZZZ_OIDC_CLIENT_ID": "redact-desk",
                "SZZZ_OIDC_CLIENT_SECRET": "client-secret",
                "SZZZ_OIDC_REDIRECT_URI": "http://testserver/api/auth/sso/callback",
                "SZZZ_SECRET_KEY": "test-secret-key-with-more-than-32-characters",
            }
        )
        import app.core.db as db_mod
        import app.core.oidc as oidc

        db_mod.engine = None
        db_mod.SessionLocal = None
        oidc._discovery_cache.clear()
        from app.api.web import create_app

        self.client = TestClient(create_app())

    def tearDown(self):
        for key, value in self.previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self.tmp.cleanup()

    def test_oidc_login_creates_isolated_sso_user(self):
        discovery = {
            "issuer": "https://oa-id.example.test",
            "authorization_endpoint": "https://oa-id.example.test/authorize",
            "token_endpoint": "https://oa-id.example.test/token",
            "userinfo_endpoint": "https://oa-id.example.test/userinfo",
        }
        with (
            patch("app.core.oidc.httpx.get") as get,
            patch("app.core.oidc.httpx.post") as post,
        ):
            get.side_effect = [
                response("https://oa-id.example.test/.well-known/openid-configuration", discovery),
                response(
                    "https://oa-id.example.test/userinfo",
                    {"sub": "user-42", "preferred_username": "admin", "name": "王律师"},
                ),
            ]
            post.return_value = response(
                "https://oa-id.example.test/token",
                {"access_token": "access-token"},
            )
            start = self.client.get("/api/auth/sso/login", follow_redirects=False)
            self.assertEqual(start.status_code, 302, start.text)
            query = parse_qs(urlparse(start.headers["location"]).query)
            callback = self.client.get(
                "/api/auth/sso/callback",
                params={"code": "auth-code", "state": query["state"][0]},
                follow_redirects=False,
            )
        self.assertEqual(callback.status_code, 302, callback.text)
        self.assertIn("szzz_session=", callback.headers.get("set-cookie", ""))
        me = self.client.get("/api/auth/me")
        self.assertEqual(me.status_code, 200, me.text)
        self.assertEqual(me.json()["display_name"], "王律师")
        self.assertNotEqual(me.json()["username"], "admin")

    def test_invalid_state_is_rejected_before_token_exchange(self):
        response_ = self.client.get(
            "/api/auth/sso/callback",
            params={"code": "auth-code", "state": "forged"},
            follow_redirects=False,
        )
        self.assertEqual(response_.status_code, 400, response_.text)


if __name__ == "__main__":
    unittest.main()
