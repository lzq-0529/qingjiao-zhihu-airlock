import os
import unittest
from unittest.mock import patch

from app.core import config


class ProductionConfigTest(unittest.TestCase):
    def test_development_keeps_local_defaults(self):
        with patch.dict(os.environ, {"SZZZ_ENV": "development"}, clear=False):
            config.validate_startup()
            self.assertFalse(config.cookie_secure())

    def test_production_rejects_default_secrets(self):
        environment = {
            "SZZZ_ENV": "production",
            "SZZZ_SECRET_KEY": "szzz-redact-desk-dev-secret",
            "SZZZ_ADMIN_PASSWORD": "admin12345",
            "SZZZ_COOKIE_SECURE": "true",
        }
        with patch.dict(os.environ, environment, clear=False):
            with self.assertRaises(RuntimeError) as context:
                config.validate_startup()
        self.assertIn("SZZZ_SECRET_KEY", str(context.exception))
        self.assertIn("SZZZ_ADMIN_PASSWORD", str(context.exception))

    def test_production_accepts_strong_secrets_and_secure_cookie(self):
        environment = {
            "SZZZ_ENV": "production",
            "SZZZ_SECRET_KEY": "a-strong-random-secret-key-with-32-chars",
            "SZZZ_ADMIN_PASSWORD": "a-strong-admin-password",
            "SZZZ_COOKIE_SECURE": "true",
        }
        with patch.dict(os.environ, environment, clear=False):
            config.validate_startup()
            self.assertTrue(config.cookie_secure())


if __name__ == "__main__":
    unittest.main()
