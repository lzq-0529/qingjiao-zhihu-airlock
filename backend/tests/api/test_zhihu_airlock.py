from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from app.api.web import create_app
from app.core import db as db_mod
from app.zhihu.client import (
    _extract_search_items,
    _normalize_sort_by,
    _parse_zhida_sse_lines,
)
from app.zhihu.oauth import ZhihuOAuthConfig


class ZhihuAirlockIntegrationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        self._old_env = {
            k: os.environ.get(k)
            for k in ("SZZZ_DATA_DIR", "SZZZ_HACKATHON_OPEN_DEMO", "ZHIHU_ACCESS_SECRET")
        }
        os.environ["SZZZ_DATA_DIR"] = self.tmpdir.name
        os.environ["SZZZ_HACKATHON_OPEN_DEMO"] = "1"
        os.environ.pop("ZHIHU_ACCESS_SECRET", None)
        db_mod.engine = None
        db_mod.SessionLocal = None
        self.client = TestClient(create_app())

    def tearDown(self) -> None:
        db_mod.engine = None
        db_mod.SessionLocal = None
        for k, v in self._old_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self.tmpdir.cleanup()

    def test_guest_loads_crossborder_sample_audits_tamper_pitfalls_and_safe_post(self) -> None:
        # 1. Auto-start guest session (zero login friction)
        guest = self.client.post("/api/auth/guest")
        self.assertEqual(guest.status_code, 200)

        # 2. Check health & zhihu status
        health = self.client.get("/api/health")
        self.assertEqual(health.status_code, 200)
        self.assertEqual(health.json()["edition"], "zhihu-hackathon-s3")
        self.assertTrue(health.json()["hackathon_open_demo"])

        # 3. Load Shenzhen x German OEM Cross-Border Contract into real commercial DocumentService
        loaded = self.client.post("/api/zhihu/samples/crossborder-oem-contract/load")
        self.assertEqual(loaded.status_code, 200, loaded.text)
        body = loaded.json()
        doc_id = body["document"]["id"]
        redacted_text = body["document"]["redactedText"]

        # Verify sensitive cross-border values are redacted by commercial + ISO rules
        for secret in (
            "13800138899",
            "qiming.chen@shenwan-example.cn",
            "klaus.weber@nordlicht-example.de",
            "DE89 3704 0044 0532 0130 00",
            "COBADEFFXXX",
            "DE298471653",
            "192.168.10.25",
            "PO-2026-DE8841",
            "Nordlicht Robotics GmbH",
        ):
            self.assertNotIn(secret, redacted_text, f"Secret leaked in redactedText: {secret}")

        # 4. List documents ready for airlock
        docs_res = self.client.get("/api/zhihu/documents")
        self.assertEqual(docs_res.status_code, 200)
        docs_list = docs_res.json()["documents"]
        self.assertEqual(len(docs_list), 1)
        self.assertEqual(docs_list[0]["id"], doc_id)
        self.assertTrue(docs_list[0]["ready_for_airlock"])
        self.assertGreater(docs_list[0]["entity_count"], 8)

        # 5. Safe Zhihu Zhida audit + strict native restoration
        audit_res = self.client.post(
            f"/api/zhihu/documents/{doc_id}/audit",
            json={"focus": "审阅信用证软条款和 GDPR 风险", "simulate_tamper": False},
        )
        self.assertEqual(audit_res.status_code, 200, audit_res.text)
        audit = audit_res.json()
        self.assertTrue(audit["outbound_audit"]["passed"])
        self.assertEqual(audit["outbound_audit"]["leaked_count"], 0)
        self.assertNotIn("Nordlicht Robotics GmbH", audit["redacted_reply"])
        self.assertTrue(audit["restore_result"]["ok"])
        self.assertGreater(audit["restore_result"]["replaced_count"], 3)
        self.assertIn("Nordlicht Robotics GmbH", audit["restore_result"]["restored_text"])

        # 6. Fail-Closed tamper simulation must abort restore
        tamper_res = self.client.post(
            f"/api/zhihu/documents/{doc_id}/audit",
            json={"focus": "模拟篡改", "simulate_tamper": True},
        )
        self.assertEqual(tamper_res.status_code, 200)
        tamper = tamper_res.json()
        self.assertFalse(tamper["restore_result"]["ok"])
        self.assertIn("{{机构_9999}}", tamper["restore_result"]["unmatched_placeholders"])
        self.assertIsNone(tamper["restore_result"]["restored_text"])

        # 7. Zero-PII Zhihu Pitfalls search + client-name interception
        pitfalls_res = self.client.post(f"/api/zhihu/documents/{doc_id}/pitfalls", json={})
        self.assertEqual(pitfalls_res.status_code, 200)
        pitfalls = pitfalls_res.json()
        self.assertTrue(pitfalls["outbound_audit"]["passed"])
        self.assertGreaterEqual(len(pitfalls["items"]), 2)

        blocked = self.client.post(
            f"/api/zhihu/documents/{doc_id}/pitfalls",
            json={"custom_query": "Nordlicht Robotics GmbH 拒付"},
        )
        self.assertEqual(blocked.status_code, 422)

        # 8. Anti-Doxxing Safe Zhihu Post
        post_res = self.client.post(
            f"/api/zhihu/documents/{doc_id}/safe-post",
            json={"post_type": "question"},
        )
        self.assertEqual(post_res.status_code, 200)
        post = post_res.json()
        self.assertTrue(post["outbound_audit"]["passed"])
        self.assertNotIn("Nordlicht Robotics GmbH", post["body_markdown"])
        self.assertNotIn("DE89 3704 0044 0532 0130 00", post["body_markdown"])
        self.assertIn("零泄漏审计签章", post["body_markdown"])

    def test_oauth_authorize_url_builder(self) -> None:
        cfg = ZhihuOAuthConfig(
            app_id="demo_app",
            app_key="secret",
            redirect_uri="https://hackathon.qingjiaolab.com/api/zhihu/oauth/callback",
        )
        self.assertIn("https://openapi.zhihu.com/authorize?", cfg.authorize_url())

    def test_oauth_callback_accepts_authorization_code_and_code(self) -> None:
        r1 = self.client.get("/api/zhihu/oauth/callback?authorization_code=demo-123")
        self.assertEqual(r1.status_code, 200)
        self.assertFalse(r1.json()["ok"])
        r2 = self.client.get("/api/zhihu/oauth/callback?code=demo-456")
        self.assertEqual(r2.status_code, 200)
        self.assertFalse(r2.json()["ok"])
        r3 = self.client.get("/api/zhihu/oauth/callback")
        self.assertEqual(r3.status_code, 422)

    def test_live_zhihu_protocol_parsers(self) -> None:
        # Capital Data.Items envelope returned by live developer.zhihu.com/api/v1/content/zhihu_search
        raw = {
            "Code": 0,
            "Message": "success",
            "Data": {
                "HasMore": False,
                "Items": [
                    {
                        "Title": "外贸信用证软条款避坑",
                        "AuthorName": "NANAN",
                        "Headline": "外贸总监",
                        "VoteUpCount": 135,
                        "ContentText": "客检证需由第三方公证行出具。",
                    }
                ],
            },
        }
        items = _extract_search_items(raw)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["AuthorName"], "NANAN")
        self.assertEqual(_normalize_sort_by("VoteUpCount"), "VoteUpCount:desc")
        self.assertEqual(_normalize_sort_by("VoteUpCount:asc"), "VoteUpCount:asc")

        # SSE chunk parsing for zhida-thinking-1p5 (ignores reasoning_content, collects content)
        sse_lines = [
            'data: {"choices":[{"index":0,"delta":{"role":"assistant","reasoning_content":"思考中"}}]}',
            'data: {"choices":[{"index":0,"delta":{"content":"卖方 {{机构_0001}} 需警惕 "}}]}',
            'data: {"choices":[{"index":0,"delta":{"content":"信用证软条款。"}}]}',
            "data: [DONE]",
        ]
        self.assertEqual(_parse_zhida_sse_lines(sse_lines), "卖方 {{机构_0001}} 需警惕 信用证软条款。")


if __name__ == "__main__":
    unittest.main()
