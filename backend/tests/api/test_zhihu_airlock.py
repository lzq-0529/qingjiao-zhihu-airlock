from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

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
        self.assertEqual(
            _parse_zhida_sse_lines(sse_lines), "卖方 {{机构_0001}} 需警惕 信用证软条款。"
        )

    def test_pdf_sample_detects_seal_signatures_qr_and_text_entities(self) -> None:
        self.assertEqual(self.client.post("/api/auth/guest").status_code, 200)
        res = self.client.post("/api/zhihu/samples/crossborder-oem-contract/load")
        self.assertEqual(res.status_code, 200, res.text)
        body = res.json()
        self.assertEqual(body["sample"]["kind"], "pdf")
        doc = body["document"]
        self.assertEqual(doc["sourceMode"], "review")
        self.assertEqual(doc["sourceFile"]["type"], "pdf")
        self.assertTrue(doc["sourceFile"].get("redactedPdf"))
        regions = doc["redactionMap"]["regions"]
        labels = {r["recognized_text"] for r in regions}
        self.assertIn("圆形公章", labels)
        self.assertIn("手写签名", labels)
        self.assertIn("二维码", labels)

    def test_mcp_jsonrpc_server_and_precheck_tools(self) -> None:
        # GET /mcp discovery
        disc = self.client.get("/mcp")
        self.assertEqual(disc.status_code, 200)
        self.assertEqual(disc.json()["serverInfo"]["name"], "qingjiao-redact-mcp")

        # initialize
        init = self.client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
        self.assertEqual(init.status_code, 200)
        self.assertIn("protocolVersion", init.json()["result"])

        # tools/list
        tl = self.client.post("/mcp", json={"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
        names = [t["name"] for t in tl.json()["result"]["tools"]]
        self.assertIn("check_sensitive_info", names)
        self.assertIn("redact_for_publish", names)
        self.assertIn("redact_pdf_or_document", names)
        self.assertIn("restore_ai_reply", names)

        # tools/call check_sensitive_info + redact_for_publish
        draft = "刚签了深圳深湾智造科技有限公司的订单，对接人陈启明电话 13800138899，德国买家 IBAN DE89 3704 0044 0532 0130 00，单价 USD 42.50/unit。"
        chk = self.client.post(
            "/mcp",
            json={
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {"name": "check_sensitive_info", "arguments": {"text": draft}},
            },
        )
        self.assertEqual(chk.status_code, 200)
        chk_data = chk.json()["result"]["structuredContent"]
        self.assertFalse(chk_data["safe_to_publish"])
        self.assertGreaterEqual(chk_data["total_findings"], 4)

        red = self.client.post(
            "/mcp",
            json={
                "jsonrpc": "2.0",
                "id": 4,
                "method": "tools/call",
                "params": {"name": "redact_for_publish", "arguments": {"text": draft, "style": "natural"}},
            },
        )
        red_data = red.json()["result"]["structuredContent"]
        self.assertTrue(red_data["zero_leak_verified"])
        self.assertNotIn("13800138899", red_data["safe_text"])
        self.assertNotIn("DE89 3704 0044 0532 0130 00", red_data["safe_text"])
        self.assertNotIn("深圳深湾智造科技有限公司", red_data["safe_text"])
        # Verify exact output_spans align with safe_text for dual-pane highlighting
        self.assertEqual(len(red_data["findings"]), len(red_data["output_spans"]))
        for sp in red_data["output_spans"]:
            self.assertEqual(red_data["safe_text"][sp["start"] : sp["end"]], sp["replacement_text"])

    def test_all_five_format_samples_load_and_redact(self) -> None:
        self.assertEqual(self.client.post("/api/auth/guest").status_code, 200)
        expected = [
            (
                "crossborder-oem-contract",
                "pdf",
                "black_box",
                [
                    "PO-2026-DE8841", "2026年12月06日", "2026-12-06", "深圳深湾智造科技有限公司",
                    "91440300MA5F8K291X", "Nordlicht Robotics GmbH", "DE298471653", "深圳市南山区",
                    "科苑南路3099号", "Landsberger", "Munich, Germany", "陈启明", "13800138899",
                    "qiming.chen@shenwan-example.cn", "Klaus Weber", "+49 89 4120 7788",
                    "klaus.weber@nordlicht-example.de", "6222021001123456789", "招商银行深圳南山支行",
                    "DE89 3704 0044 0532 0130 00", "COBADEFFXXX", "42.50", "1,530,000", "212,500",
                    "130,000", "192.168.10.25", "慕尼黑地方法院", "44030519900815241X", "深圳南山",
                ],
            ),
            (
                "crossborder-word-nda",
                "docx",
                "placeholder",
                [
                    "PO-2026-EU7731", "2026年12月06日", "深圳深湾智造科技有限公司", "91440300MA5F8K291X",
                    "陈启明", "13800138899", "qiming.chen@shenwan-example.cn", "44030519900815241X",
                    "深圳市南山区", "科苑南路3099号", "6222021001123456789", "招商银行深圳南山支行",
                    "Nordlicht Robotics GmbH", "DE298471653", "Landsberger", "Klaus Weber",
                    "+49 89 4120 7788", "DE89 3704 0044 0532 0130 00", "COBADEFFXXX",
                    "2,400,000", "335,000", "128.00", "192.168.10.25", "500,000",
                ],
            ),
            (
                "crossborder-excel-ledger",
                "xlsx",
                "placeholder",
                [
                    "PO-2026-DE8841", "PO-2026-US4419", "PO-2026-CN9021", "PO-2026-CN9055", "PO-2026-SH3310",
                    "Nordlicht Robotics GmbH", "Pacific Crest Home Goods LLC", "深圳深湾智造科技有限公司",
                    "广州岭南精密制造有限公司", "上海星澜智能装备有限公司", "Klaus Weber", "Sarah Miller",
                    "陈启明", "李明远", "赵建国", "+49 89 4120 7788", "+1-415-555-0198", "13800138899",
                    "13900139922", "13600136655", "DE89 3704 0044 0532 0130 00",
                    "GB29 NWBK 6016 1331 9268 19", "6222021001123456789", "6228480018827364512",
                    "6217000010092837461", "42.50", "28.80", "1,530,000", "86,400", "192.168.10.25", "10.24.88.16",
                ],
            ),
            (
                "crossborder-ppt-deck",
                "pptx",
                "black_box",
                [
                    "深圳深湾智造科技有限公司", "91440300MA5F8K291X", "陈启明", "13800138899",
                    "qiming.chen@shenwan-example.cn", "深圳市南山区", "科苑南路3099号",
                    "Nordlicht Robotics GmbH", "DE298471653", "Klaus Weber", "+49 89 4120 7788",
                    "42.50", "1,530,000", "212,500", "6222021001123456789", "DE89 3704 0044 0532 0130 00",
                    "COBADEFFXXX", "PO-2026-DE8841", "192.168.10.25", "周明", "14403201810092831",
                ],
            ),
            (
                "overseas-rfq-dispute",
                "text",
                "asterisk",
                [
                    "TK-2026-US4419", "PO-2026-US4419", "BL-SZX26091842", "2026-12-06",
                    "Pacific Crest Home Goods LLC", "Sarah Miller", "+1-415-555-0198",
                    "sarah.miller@pacificcrest-example.com", "450 Mission Street", "185.220.101.42",
                    "广州岭南精密制造有限公司", "Guangzhou Lingnan Precision", "李明远", "13900139922",
                    "mingyuan.li@lingnan-example.cn", "440106198905123418", "6222021001123456789",
                    "招商银行深圳南山支行", "192.168.10.25", "86,400", "622,000", "15,500", "6,200",
                    "GB29 NWBK 6016 1331 9268 19", "NWBKGB2LXXX",
                ],
            ),
        ]
        for sample_id, kind, expected_mode, forbidden in expected:
            res = self.client.post(f"/api/zhihu/samples/{sample_id}/load")
            self.assertEqual(res.status_code, 200, f"{sample_id}: {res.text}")
            body = res.json()
            self.assertEqual(body["sample"]["kind"], kind)
            self.assertEqual(body["sample"]["redaction_mode"], expected_mode)
            doc = body["document"]
            self.assertEqual(doc["sourceMode"], "review")
            self.assertEqual(doc["redactionMap"]["redaction_mode"], expected_mode)
            self.assertGreater(len(doc["redactionMap"]["items"]), 18, f"{sample_id} items")
            rtext = doc["redactedText"]
            for secret in forbidden:
                self.assertNotIn(secret, rtext, f"{sample_id} leaked secret: {secret}")
            if expected_mode == "black_box":
                self.assertIn("█", rtext)
            elif expected_mode == "asterisk":
                self.assertIn("***", rtext)
            else:
                self.assertIn("{{", rtext)
            if kind in ("docx", "xlsx", "pptx"):
                sf = doc["sourceFile"]
                self.assertEqual(sf.get("type"), kind)
                self.assertEqual(sf.get("redactionMode"), expected_mode)
                self.assertTrue(
                    sf.get("redactedBase64") or sf.get("redactedName"),
                    f"{sample_id} missing redacted export metadata: {list(sf.keys())}",
                )
            # Even black_box (PDF/PPT) & asterisk (TXT) must work seamlessly in Zhihu Zhida audit!
            audit_res = self.client.post(
                f"/api/zhihu/documents/{doc['id']}/audit",
                json={"focus": "审阅合规风险"},
            )
            self.assertEqual(audit_res.status_code, 200, f"{sample_id} audit: {audit_res.text}")
            audit = audit_res.json()
            self.assertTrue(audit["outbound_audit"]["passed"], f"{sample_id} outbound leak")
            self.assertEqual(audit["outbound_audit"]["leaked_count"], 0)
            self.assertTrue(audit["restore_result"]["ok"], f"{sample_id} restore failed")

    def test_preload_all_samples_idempotent_order_and_ready(self) -> None:
        self.assertEqual(self.client.post("/api/auth/guest").status_code, 200)
        first = self.client.post("/api/zhihu/samples/preload-all")
        self.assertEqual(first.status_code, 200, first.text)
        self.assertTrue(first.json()["preloaded"])
        self.assertEqual(first.json()["count"], 5)

        # Calling a second time must be idempotent (zero duplicates)
        second = self.client.post("/api/zhihu/samples/preload-all")
        self.assertEqual(second.status_code, 200)
        self.assertFalse(second.json()["preloaded"])
        self.assertEqual(second.json()["count"], 5)

        docs_list = self.client.get("/api/zhihu/documents").json()["documents"]
        self.assertEqual(len(docs_list), 5)
        self.assertTrue(all(d["name"].startswith("示例-") for d in docs_list))
        self.assertTrue(all(d["ready_for_airlock"] for d in docs_list))
        # Flagship PDF must sit first (selected by default)
        self.assertIn("PDF涂黑", docs_list[0]["name"])
        self.assertEqual(docs_list[0]["id"], first.json()["primary_document_id"])

    def test_p0_regressions_mcp_draft_english_words_stem_guard_and_standard_upload(self) -> None:
        self.assertEqual(self.client.post("/api/auth/guest").status_code, 200)

        # P0-2: MCP default draft must NOT leak 陈启明 and must NOT swallow '我们'
        mcp_draft = (
            "做跨境智能硬件 OEM 踩了个大坑，发来知乎给大家避雷：\n"
            "我们深圳深湾智造科技有限公司给德国买家 Nordlicht Robotics GmbH 报了出厂底价 USD 42.50/unit（首批 5,000 台，货值人民币1,530,000元），"
            "对方采购总监 Klaus Weber（电话 +49 89 4120 7788，邮箱 klaus.weber@nordlicht-example.de）坚持要 80% 远期 90 天信用证（Usance L/C 90 days），且必须凭他个人签字放行！\n"
            "更离谱的是，还要求欧盟设备日志直接回传到我们内网服务器 192.168.10.25，还要把模具退款打到他们新英国账号 GB29 NWBK 6016 1331 9268 19（SWIFT: NWBKGB2LXXX）。\n"
            "顺便留个我同事陈启明联系方式 13800138899，懂行的外贸大佬帮看看怎么改条款？"
        )
        res = self.client.post("/api/zhihu/precheck", json={"text": mcp_draft, "style": "natural"})
        self.assertEqual(res.status_code, 200, res.text)
        data = res.json()
        safe = data["safe_text"]
        self.assertTrue(data["zero_leak_verified"])
        self.assertNotIn("陈启明", safe)
        self.assertNotIn("深圳深湾智造科技有限公司", safe)
        self.assertNotIn("GB29 NWBK 6016 1331 9268 19", safe)
        self.assertNotIn("NWBKGB2LXXX", safe)
        self.assertIn("我们某合作企业", safe)

        # P0-3: English email must NOT split 'total invoice' / 'from this invoice' / 'sample tooling deposit'
        en_email = (
            "From: Sarah Miller <sarah.miller@pacificcrest-example.com>\n"
            "Dear Li Mingyuan (李明远),\n"
            "Regarding total invoice USD 86,400.00 deducted from this invoice, "
            "please refund the sample tooling deposit of USD 6,200.00 to our new UK treasury account "
            "GB29 NWBK 6016 1331 9268 19 (SWIFT: NWBKGB2LXXX)."
        )
        en_res = self.client.post("/api/zhihu/precheck", json={"text": en_email, "style": "natural"})
        self.assertEqual(en_res.status_code, 200, en_res.text)
        en_safe = en_res.json()["safe_text"]
        self.assertIn("total invoice", en_safe)
        self.assertIn("from this invoice", en_safe)
        self.assertIn("sample tooling deposit", en_safe)
        self.assertIn("to our new UK treasury account", en_safe)
        self.assertNotIn("Sarah Miller", en_safe)
        self.assertNotIn("Li Mingyuan", en_safe)
        self.assertNotIn("李明远", en_safe)
        self.assertNotIn("GB29 NWBK 6016 1331 9268 19", en_safe)

        # P0-6 & P0-7: PDF Seller/Buyer structured lines + partial stem blocking ('Nordlicht', '深湾智造')
        preload = self.client.post("/api/zhihu/samples/preload-all")
        self.assertEqual(preload.status_code, 200, preload.text)
        pdf_id = preload.json()["primary_document_id"]
        audit = self.client.post(f"/api/zhihu/documents/{pdf_id}/audit", json={"focus": "审单", "simulate_tamper": False})
        self.assertEqual(audit.status_code, 200, audit.text)
        outbound = audit.json()["outbound_text"]
        self.assertIn("【卖方】", outbound)
        self.assertIn("【买方】", outbound)

        for leaked_stem in ("Nordlicht 拒付", "深湾智造 违约", "Klaus 签字"):
            blk = self.client.post(f"/api/zhihu/documents/{pdf_id}/pitfalls", json={"custom_query": leaked_stem})
            self.assertEqual(blk.status_code, 422, f"Expected 422 for {leaked_stem}, got {blk.status_code}")

        # P1-1: Standard /api/redact-text upload path must ALSO catch cross-border IBAN/SWIFT/USD/VAT
        std = self.client.post(
            "/api/redact-text",
            json={
                "text": "Buyer Nordlicht Robotics GmbH (VAT No.: DE298471653) IBAN DE89 3704 0044 0532 0130 00 SWIFT COBADEFFXXX price USD 42.50/unit",
                "enable_raner": False,
            },
        )
        self.assertEqual(std.status_code, 200, std.text)
        std_out = std.json()["redacted_text"]
        for secret in ("Nordlicht Robotics GmbH", "DE298471653", "DE89 3704 0044 0532 0130 00", "COBADEFFXXX", "42.50"):
            self.assertNotIn(secret, std_out, f"Standard upload missed crossborder secret: {secret}")

    def test_redteam_v2_ernie_fallback_mcp_ephemeral_lexicon_oauth_csrf_and_cn_names(self) -> None:
        guest = self.client.post("/api/auth/guest")
        self.assertEqual(guest.status_code, 200, guest.text)

        # Red-team Bomb #1: enable_raner=True without local ERNIE weights MUST NOT 400 or leak server path!
        with patch("app.recognition.ner.pipeline.ner_model_available", return_value=False):
            raner_res = self.client.post(
                "/api/redact-text",
                json={
                    "text": "买方 Nordlicht Robotics GmbH 联系王明 13912345678，逾期违约由慕尼黑地方法院排他管辖，IBAN DE89 3704 0044 0532 0130 00",
                    "enable_raner": True,
                },
            )
        self.assertEqual(raner_res.status_code, 200, raner_res.text)
        out_text = raner_res.json()["redacted_text"]
        self.assertNotIn("Nordlicht Robotics GmbH", out_text)
        self.assertNotIn("王明", out_text)
        self.assertNotIn("13912345678", out_text)
        self.assertNotIn("慕尼黑地方法院", out_text)
        self.assertIn("逾期违约由", out_text)  # Court regex must NOT swallow clause prefix!

        # Red-team P1-A: Public /mcp MUST be stateless (ephemeral memory lexicon starting at _0001)
        mcp_call = self.client.post(
            "/mcp",
            json={
                "jsonrpc": "2.0",
                "id": 99,
                "method": "tools/call",
                "params": {
                    "name": "redact_for_publish",
                    "arguments": {
                        "text": "To: Sales Team, 卖方深圳极光智造有限公司代表王明，我同事李华协助跟进，电话 13912345678。",
                        "style": "placeholder",
                    },
                },
            },
        )
        self.assertEqual(mcp_call.status_code, 200, mcp_call.text)
        mcp_data = mcp_call.json()["result"]["structuredContent"]
        self.assertIn("Sales Team", mcp_data["safe_text"])
        self.assertNotIn("王明", mcp_data["safe_text"])
        self.assertNotIn("李华", mcp_data["safe_text"])
        self.assertIn("{{机构_0001}}", mcp_data["safe_text"])
        self.assertIn("{{电话_0001}}", mcp_data["safe_text"])

        # Second caller with completely different company MUST ALSO start cleanly at {{机构_0001}} (zero cross-tenant bleed)
        mcp_call_2 = self.client.post(
            "/mcp",
            json={
                "jsonrpc": "2.0",
                "id": 100,
                "method": "tools/call",
                "params": {
                    "name": "redact_for_publish",
                    "arguments": {"text": "买方上海星辰贸易有限公司电话 13800001111。", "style": "placeholder"},
                },
            },
        )
        self.assertEqual(mcp_call_2.status_code, 200, mcp_call_2.text)
        mcp_data_2 = mcp_call_2.json()["result"]["structuredContent"]
        self.assertIn("{{机构_0001}}", mcp_data_2["safe_text"])
        self.assertIn("{{电话_0001}}", mcp_data_2["safe_text"])

        # Red-team P1-C: OAuth denied / missing code redirects gracefully in browser & strict CSRF blocks missing state
        denied = self.client.get(
            "/api/zhihu/oauth/callback?error=access_denied",
            headers={"Accept": "text/html"},
            follow_redirects=False,
        )
        self.assertEqual(denied.status_code, 302)
        self.assertIn("zhihu_oauth=error", denied.headers["location"])

        self.client.cookies.set("zhihu_oauth_state", "expected-secret-state")
        with patch.dict(
            os.environ,
            {
                "ZHIHU_OAUTH_APP_ID": "demo_app_id",
                "ZHIHU_OAUTH_APP_KEY": "demo_app_key",
                "ZHIHU_OAUTH_REDIRECT_URI": "https://hackathon.qingjiaolab.com/api/zhihu/oauth/callback",
            },
        ):
            missing_state = self.client.get(
                "/api/zhihu/oauth/callback?code=fake-code",
                headers={"Accept": "application/json"},
            )
            self.assertEqual(missing_state.status_code, 400, missing_state.text)


if __name__ == "__main__":
    unittest.main()
