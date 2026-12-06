import io
import unittest
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory

from app.ocr.engines.mineru_client import MinerUError, extract_local_file


def _zip_with_markdown(text: str) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("full.md", text)
    return buffer.getvalue()


class MinerUClientTest(unittest.TestCase):
    def test_extract_local_file_upload_poll_and_markdown(self):
        calls = []

        def request_json(method, url, *, headers, body=None):
            calls.append((method, url, body))
            if method == "POST":
                return {"code": 0, "data": {"batch_id": "batch-1", "file_urls": ["https://oss.example/put"]}}
            return {
                "code": 0,
                "data": {
                    "extract_result": [
                        {
                            "file_name": "scan.pdf",
                            "state": "done",
                            "full_zip_url": "https://cdn.example/result.zip",
                            "extract_progress": {"total_pages": 2},
                        }
                    ]
                },
            }

        uploaded = {}

        def upload_bytes(url, data):
            uploaded["url"] = url
            uploaded["size"] = len(data)

        def download_bytes(url):
            uploaded["download"] = url
            return _zip_with_markdown("# 合同\n\n甲方：张三")

        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "scan.pdf"
            path.write_bytes(b"%PDF-1.4 fake")
            result = extract_local_file(
                path,
                token="tok",
                base_url="https://mineru.net",
                model="vlm",
                request_json=request_json,
                upload_bytes=upload_bytes,
                download_bytes=download_bytes,
                sleeper=lambda _: None,
            )

        self.assertIn("甲方：张三", result["markdown"])
        self.assertEqual(result["batch_id"], "batch-1")
        self.assertEqual(result["total_pages"], 2)
        self.assertEqual(uploaded["url"], "https://oss.example/put")
        self.assertEqual(uploaded["download"], "https://cdn.example/result.zip")
        self.assertTrue(any(item[0] == "POST" and "file-urls/batch" in item[1] for item in calls))

    def test_invalid_token_message(self):
        def request_json(method, url, *, headers, body=None):
            return {"code": "A0202", "msg": "invalid token"}

        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "scan.pdf"
            path.write_bytes(b"%PDF-1.4 fake")
            with self.assertRaises(MinerUError) as ctx:
                extract_local_file(
                    path,
                    token="bad",
                    base_url="https://mineru.net",
                    request_json=request_json,
                    upload_bytes=lambda url, data: None,
                    download_bytes=lambda url: b"",
                    sleeper=lambda _: None,
                )
        self.assertIn("Token", str(ctx.exception))


class MinerUPdfRoutingTest(unittest.TestCase):
    def test_extract_pdf_via_mineru_uses_admin_settings(self):
        from unittest.mock import patch

        from app.formats.pdf.pdf_io import _extract_pdf_via_mineru
        from app.ocr.parse_settings import ParseSettings

        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "scan.pdf"
            path.write_bytes(b"%PDF-1.4 fake")
            with (
                patch(
                    "app.ocr.parse_settings.require_mineru",
                    return_value=ParseSettings(
                        engine="mineru",
                        mineru_token="tok",
                        mineru_base_url="https://mineru.net",
                        mineru_model="vlm",
                    ),
                ),
                patch(
                    "app.ocr.engines.mineru_client.extract_local_file",
                    return_value={
                        "markdown": "项目名称：示范工程",
                        "batch_id": "b1",
                        "total_pages": 3,
                    },
                ) as extract_file,
            ):
                text, meta = _extract_pdf_via_mineru(path, page_count=3, ocr_pages=[1, 2, 3])

        self.assertIn("示范工程", text)
        self.assertEqual(meta["engine"], "mineru")
        self.assertEqual(meta["page_count"], 3)
        extract_file.assert_called_once()

    def test_extract_pdf_via_paddleocr_api_uses_admin_settings(self):
        from unittest.mock import patch

        from app.formats.pdf.pdf_io import _extract_pdf_via_paddleocr_api
        from app.ocr.parse_settings import ParseSettings

        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "scan.pdf"
            path.write_bytes(b"%PDF-1.4 fake")
            with (
                patch(
                    "app.ocr.parse_settings.require_paddleocr_api",
                    return_value=ParseSettings(
                        engine="paddleocr_api",
                        paddleocr_token="tok",
                        paddleocr_base_url="https://paddleocr.aistudio-app.com",
                        paddleocr_model="PaddleOCR-VL-1.6",
                    ),
                ),
                patch(
                    "app.ocr.engines.paddleocr_client.extract_local_file",
                    return_value={
                        "markdown": "合同金额：壹万元",
                        "job_id": "ocrjob-9",
                        "total_pages": 1,
                    },
                ) as extract_file,
            ):
                text, meta = _extract_pdf_via_paddleocr_api(path, page_count=1, ocr_pages=[1])

        self.assertIn("壹万元", text)
        self.assertEqual(meta["engine"], "paddleocr_api")
        extract_file.assert_called_once()


if __name__ == "__main__":
    unittest.main()
