import os
import unittest
from tempfile import TemporaryDirectory
from pathlib import Path

from app.ocr import parse_settings


class ParseSettingsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.previous = {
            "SZZZ_PARSE_CONFIG": os.environ.get("SZZZ_PARSE_CONFIG"),
            "SZZZ_PARSE_ENGINE": os.environ.get("SZZZ_PARSE_ENGINE"),
            "SZZZ_NER": os.environ.get("SZZZ_NER"),
            "SZZZ_NER_BACKEND": os.environ.get("SZZZ_NER_BACKEND"),
            "MINERU_TOKEN": os.environ.get("MINERU_TOKEN"),
            "MINERU_BASE_URL": os.environ.get("MINERU_BASE_URL"),
            "MINERU_MODEL": os.environ.get("MINERU_MODEL"),
            "PADDLEOCR_ACCESS_TOKEN": os.environ.get("PADDLEOCR_ACCESS_TOKEN"),
            "PADDLEOCR_BASE_URL": os.environ.get("PADDLEOCR_BASE_URL"),
            "PADDLEOCR_API_MODEL": os.environ.get("PADDLEOCR_API_MODEL"),
        }
        os.environ["SZZZ_PARSE_CONFIG"] = str(Path(self.tmp.name) / "parse.json")
        for key in (
            "SZZZ_PARSE_ENGINE",
            "SZZZ_NER",
            "SZZZ_NER_BACKEND",
            "MINERU_TOKEN",
            "MINERU_BASE_URL",
            "MINERU_MODEL",
            "PADDLEOCR_ACCESS_TOKEN",
            "PADDLEOCR_BASE_URL",
            "PADDLEOCR_API_MODEL",
        ):
            os.environ.pop(key, None)
        parse_settings._memory_settings.clear()

    def tearDown(self):
        for key, value in self.previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self.tmp.cleanup()

    def test_default_is_local_paddleocr(self):
        status = parse_settings.parse_status()
        self.assertEqual(status["ocr_engine"], "paddleocr")
        self.assertEqual(status["ner_engine"], "ernie")
        self.assertTrue(status["ner_locked"])
        self.assertTrue(status["ready"])
        self.assertFalse(status["mineru_configured"])

    def test_save_mineru_token_and_status(self):
        parse_settings.save_settings(
            {
                "ocr_engine": "mineru",
                "mineru_token": "mu-test-token",
                "mineru_base_url": "https://mineru.net",
                "mineru_model": "pipeline",
            }
        )
        status = parse_settings.parse_status()
        self.assertEqual(status["ocr_engine"], "mineru")
        self.assertTrue(status["mineru_configured"])
        self.assertTrue(status["ready"])
        self.assertEqual(status["mineru_model"], "pipeline")
        self.assertNotIn("mu-test-token", str(status))

    def test_empty_token_does_not_clear_existing(self):
        parse_settings.save_settings({"ocr_engine": "mineru", "mineru_token": "keep-me"})
        parse_settings.save_settings({"mineru_model": "vlm"})
        self.assertEqual(parse_settings.load_settings().mineru_token, "keep-me")

    def test_require_mineru_without_token(self):
        parse_settings.save_settings({"ocr_engine": "mineru"})
        with self.assertRaises(RuntimeError) as ctx:
            parse_settings.require_mineru()
        self.assertIn("Token", str(ctx.exception))

    def test_save_paddleocr_official_api(self):
        parse_settings.save_settings(
            {
                "ocr_engine": "paddleocr_api",
                "paddleocr_token": "pd-test-token",
                "paddleocr_model": "PaddleOCR-VL-1.6",
            }
        )
        status = parse_settings.parse_status()
        self.assertEqual(status["ocr_engine"], "paddleocr_api")
        self.assertTrue(status["paddleocr_configured"])
        self.assertTrue(status["ready"])
        self.assertEqual(status["paddleocr_model"], "PaddleOCR-VL-1.6")
        self.assertNotIn("pd-test-token", str(status))

    def test_require_paddleocr_api_without_token(self):
        parse_settings.save_settings({"ocr_engine": "paddleocr_api"})
        with self.assertRaises(RuntimeError) as ctx:
            parse_settings.require_paddleocr_api()
        self.assertIn("Token", str(ctx.exception))

    def test_admins_cannot_change_the_recognizer(self):
        parse_settings._write_stored({"ner_engine": "raner"})
        self.assertEqual(parse_settings.load_settings().ner_engine, "ernie")
        parse_settings.save_settings({"ner_engine": "gliner"})
        status = parse_settings.parse_status()
        self.assertEqual(status["ner_engine"], "ernie")
        self.assertEqual([item["id"] for item in status["ner_engines"]], ["ernie"])
        self.assertNotIn("ner_engine", parse_settings._read_stored())

    def test_environment_still_picks_a_recognizer_for_evaluation(self):
        os.environ["SZZZ_NER_BACKEND"] = "gliner"
        try:
            self.assertEqual(parse_settings.load_settings().ner_engine, "gliner")
        finally:
            os.environ.pop("SZZZ_NER_BACKEND", None)


if __name__ == "__main__":
    unittest.main()
