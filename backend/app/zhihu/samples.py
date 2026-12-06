"""Synthetic multi-format demo documents (PDF / Word / Excel / PPT / TXT) for Zhihu Hackathon S3.

All 5 samples are 100% fictional and showcase QingJiao's full commercial multi-format engine
across all 3 output redaction modes:
1. PDF  (black_box 涂黑)    — Bilingual OEM contract with red circular seal, 2 blue handwritten signatures & QR code
2. DOCX (placeholder 占位符)— Cross-border agency & NDA agreement (Word tables, pricing, IBAN/SWIFT, ID card, IP)
3. XLSX (placeholder 占位符)— Cross-border customer pricing & payment ledger (5 accounts, column rules, IBAN/bank, FOB)
4. PPTX (black_box 涂黑)    — Q4 European customer & GDPR compliance executive deck (3 slides)
5. TXT  (asterisk 星号)     — Cross-border after-sales ticket & BEC refund fraud log (ideal asterisk masking showcase)
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

ASSETS_DIR = Path(__file__).resolve().parent / "assets"

HACKATHON_SAMPLES: list[dict[str, Any]] = [
    {
        "id": "crossborder-oem-contract",
        "kind": "pdf",
        "redaction_mode": "black_box",
        "asset_file": "crossborder-oem-contract-sealed.pdf",
        "title": "PDF 合同（含红章 / 手写签名 / 二维码）",
        "filename": "示例-PDF涂黑-跨境OEM合同(含红章签名).pdf",
        "category": "PDF · 涂黑",
        "description": "100% 虚构中德双语合同 PDF：文字全要素 + 红色圆形公章 + 2 处蓝黑手写签名 + 二维码原位涂黑遮盖",
        "recommended_focus": "审阅这份跨境 OEM 合同里的 90 天远期信用证（Usance L/C）软条款、模具知识产权归属及欧盟 GDPR 数据传输风险，给出可直接发给买家的谈判修改建议。",
        "text": "",
    },
    {
        "id": "crossborder-word-nda",
        "kind": "docx",
        "redaction_mode": "placeholder",
        "asset_file": "crossborder-agency-nda.docx",
        "title": "Word 协议（代理保密与底价条款）",
        "filename": "示例-Word占位符-跨境代理保密协议.docx",
        "category": "Word · 占位符",
        "description": "双语表格 Word 协议：底价、统一社会信用代码、身份证、IBAN/SWIFT 与服务器 IP 替换为可逆占位符",
        "recommended_focus": "审查这份 Word 代理保密协议中的 OA 90 天赊账条款、欧盟客户数据回传合规风险与违约赔偿边界，给出修改建议。",
        "text": "",
    },
    {
        "id": "crossborder-excel-ledger",
        "kind": "xlsx",
        "redaction_mode": "placeholder",
        "asset_file": "crossborder-pricing-ledger.xlsx",
        "title": "Excel 表格（客户底价与收款账期）",
        "filename": "示例-Excel占位符-跨境客户底价表.xlsx",
        "category": "Excel · 占位符",
        "description": "5 家中欧美客户 Excel 台账：订单号、客户名、对接人、电话邮箱、银行卡/IBAN、FOB 底价与备注 IP 整列占位符脱敏",
        "recommended_focus": "分析这份跨境客户账期与底价台账中暴露的高危回款风险（OA 账期、BEC 变更收款账号、Prop 65 索赔），按优先级给出风控清单。",
        "text": "",
    },
    {
        "id": "crossborder-ppt-deck",
        "kind": "pptx",
        "redaction_mode": "black_box",
        "asset_file": "crossborder-q4-review.pptx",
        "title": "PPT 汇报（Q4 客户复盘与报价方案）",
        "filename": "示例-PPT涂黑-出海Q4大客户复盘.pptx",
        "category": "PPT · 涂黑",
        "description": "3 页商业复盘 PPT：公司主体、汇报人手机邮箱、客户底价、收款账号、律师姓名/执业证与服务器 IP 原位涂黑",
        "recommended_focus": "复核这份 Q4 出海大客户复盘 PPT 里的欧洲客户信用证条款和 GDPR 整改方案，指出对外汇报前的合规漏洞。",
        "text": "",
    },
    {
        "id": "overseas-rfq-dispute",
        "kind": "text",
        "redaction_mode": "asterisk",
        "title": "TXT 售后与风控日志（海外买家 BEC 退款工单）",
        "filename": "示例-TXT星号-跨境售后风控日志.txt",
        "category": "TXT · 星号",
        "description": "跨境售后/风控工单日志（星号打码展示）：客户姓名、手机号、邮箱、身份证、银行卡/IBAN、地址与来源 IP 一键星号遮盖",
        "recommended_focus": "分析这份跨境售后与风控工单中的 D/P 托收拒付陷阱、加州 Prop 65 追溯扣款与第三国收款账户变更诈骗（BEC）信号，起草专业强硬的应对策略。",
        "text": (
            "【跨境售后工单与异常退款风控日志 · 星号脱敏示例】\n"
            "工单编号：TK-2026-US4419  |  关联订单：PO-2026-US4419  |  提单号：BL-SZX26091842\n"
            "建单日期：2026-12-06  |  风险等级：极高（疑似商业邮件诈骗 BEC + 发货前强改 D/P）\n\n"
            "[一、买方客户与申报信息]\n"
            "买方企业：Pacific Crest Home Goods LLC\n"
            "客户联系人：Sarah Miller\n"
            "联系电话：+1-415-555-0198\n"
            "联系邮箱：sarah.miller@pacificcrest-example.com\n"
            "收货地址：450 Mission Street, San Francisco, CA\n"
            "发件邮件中继 IP：185.220.101.42\n\n"
            "[二、我方出货主体与经办人]\n"
            "出货企业：广州岭南精密制造有限公司 (Guangzhou Lingnan Precision Co., Ltd.)\n"
            "我方经办人：李明远\n"
            "经办人手机：13900139922  |  工作邮箱：mingyuan.li@lingnan-example.cn\n"
            "经办人身份证号：440106198905123418\n"
            "原合同收款卡号：6222021001123456789（招商银行深圳南山支行）\n"
            "内部 ERP 核验节点：192.168.10.25\n\n"
            "[三、异常付款变更与退款诉求记录]\n"
            "1. 订单总额 USD 86,400.00（折合人民币622,000元）：对方发来紧急邮件，要求将发货前 70% T/T 强改为货到目的港后 100% D/P 托收，否则威胁冻结全部 Q1 采购单。\n"
            "2. 对方以包装未印新版加州 Prop 65 警示语为由，单方面从本票货款中追溯扣款 USD 15,500.00。\n"
            "3. 邮件要求在 24 小时内将样品模具押金 USD 6,200.00 退往对方新设的英国账户：IBAN GB29 NWBK 6016 1331 9268 19（SWIFT: NWBKGB2LXXX），与历史美国备案账户完全不符。\n\n"
            "[四、风控处置建议]\n"
            "严禁直接回复邮件确认新账户！请经办人李明远立即通过历史备案电话与 Sarah Miller 本人视频核实，并在确认货款安全前牢牢控制正本提单权属。"
        ),
    },
]


def get_sample(sample_id: str) -> dict[str, Any] | None:
    for item in HACKATHON_SAMPLES:
        if item["id"] == sample_id:
            return item
    return None


def sample_asset_path(sample: dict[str, Any]) -> Path | None:
    asset = sample.get("asset_file")
    if not asset:
        return None
    path = ASSETS_DIR / str(asset)
    return path if path.is_file() else None


# Backward-compatible alias
sample_pdf_path = sample_asset_path
