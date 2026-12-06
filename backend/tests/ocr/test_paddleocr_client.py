import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from app.ocr.engines.paddleocr_client import PaddleOCRAPIError, extract_local_file


class PaddleOCRClientTest(unittest.TestCase):
    def test_extract_local_file_submit_poll_and_markdown(self):
        calls = []

        def request_json(method, url, *, headers, json_body=None, multipart=None):
            calls.append((method, url, bool(multipart)))
            if method == "POST":
                return {"code": 0, "data": {"jobId": "ocrjob-1"}}
            return {
                "code": 0,
                "data": {
                    "state": "done",
                    "extractProgress": {"totalPages": 2, "extractedPages": 2},
                    "resultUrl": {"markdownUrl": "https://bos.example/full.md"},
                },
            }

        def download_text(url):
            self.assertEqual(url, "https://bos.example/full.md")
            return "# 合同\n\n甲方：张三"

        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "scan.pdf"
            path.write_bytes(b"%PDF-1.4 fake")
            result = extract_local_file(
                path,
                token="tok",
                model="PaddleOCR-VL-1.6",
                request_json=request_json,
                download_text=download_text,
                sleeper=lambda _: None,
            )

        self.assertIn("甲方：张三", result["markdown"])
        self.assertEqual(result["job_id"], "ocrjob-1")
        self.assertEqual(result["total_pages"], 2)
        self.assertTrue(any(item[0] == "POST" and "/api/v2/ocr/jobs" in item[1] for item in calls))

    def test_jsonl_fallback(self):
        def request_json(method, url, *, headers, json_body=None, multipart=None):
            if method == "POST":
                return {"data": {"jobId": "ocrjob-2"}}
            return {
                "data": {
                    "state": "done",
                    "resultUrl": {"jsonUrl": "https://bos.example/result.jsonl"},
                }
            }

        def download_text(url):
            return (
                '{"result":{"layoutParsingResults":[{"prunedResult":{'
                '"width":1400,"height":900,"parsing_res_list":['
                '{"block_content":"项目名称：示范工程","block_bbox":[70,120,420,158]}'
                ']},"markdown":{"text":"项目名称：示范工程"}}]}}\n'
            )

        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "scan.pdf"
            path.write_bytes(b"%PDF-1.4 fake")
            result = extract_local_file(
                path,
                token="tok",
                request_json=request_json,
                download_text=download_text,
                sleeper=lambda _: None,
            )
        self.assertIn("示范工程", result["markdown"])
        self.assertEqual(result["ocr_pages"][0]["width"], 1400)
        self.assertEqual(
            result["ocr_pages"][0]["blocks"],
            [{"text": "项目名称：示范工程", "bbox": [70.0, 120.0, 420.0, 158.0]}],
        )

    def test_failed_job(self):
        def request_json(method, url, *, headers, json_body=None, multipart=None):
            if method == "POST":
                return {"data": {"jobId": "ocrjob-3"}}
            return {"data": {"state": "failed", "errorMsg": "额度不足"}}

        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "scan.pdf"
            path.write_bytes(b"%PDF-1.4 fake")
            with self.assertRaises(PaddleOCRAPIError) as ctx:
                extract_local_file(
                    path,
                    token="tok",
                    request_json=request_json,
                    download_text=lambda url: "",
                    sleeper=lambda _: None,
                )
        self.assertIn("额度不足", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
