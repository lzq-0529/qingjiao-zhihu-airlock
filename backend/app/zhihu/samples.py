"""Synthetic multi-format demo documents (PDF / Word / Excel / PPT / TXT) for Zhihu Hackathon S3.

All 5 samples are 100% fictional and showcase QingJiao's full commercial multi-format engine:
1. PDF  — Bilingual OEM contract with red circular seal, 2 blue handwritten signatures & QR code
2. DOCX — Cross-border agency & NDA agreement (Word tables, pricing, IBAN/SWIFT, ID card, IP)
3. XLSX — Cross-border customer pricing & payment ledger (5 accounts, IBAN/bank, FOB prices)
4. PPTX — Q4 European customer & GDPR compliance executive deck (3 slides)
5. TXT  — English overseas buyer RFQ / D/P chargeback & BEC bank-change fraud email
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

ASSETS_DIR = Path(__file__).resolve().parent / "assets"

HACKATHON_SAMPLES: list[dict[str, Any]] = [
    {
        "id": "crossborder-oem-contract",
        "kind": "pdf",
        "asset_file": "crossborder-oem-contract-sealed.pdf",
        "title": "PDF 合同（含红章 / 手写签名 / 二维码）",
        "filename": "跨境OEM供货合同-含红章手写签名.pdf",
        "category": "PDF · 推荐",
        "description": "100% 虚构中德双语合同 PDF：自动识别文字 + 红色圆形公章 + 蓝黑手写签名 + 查验二维码并原位遮盖",
        "recommended_focus": "审阅这份跨境 OEM 合同里的 OA 90 天账期、信用证软条款、模具知识产权归属及欧盟 GDPR 数据传输风险，给出可直接发给买家的谈判修改建议。",
        "text": "",
    },
    {
        "id": "crossborder-word-nda",
        "kind": "docx",
        "asset_file": "crossborder-agency-nda.docx",
        "title": "Word 协议（代理保密与底价条款）",
        "filename": "跨境软件代理与保密协议-Word示例.docx",
        "category": "Word",
        "description": "含双语表格、底价授权费、统一社会信用代码、身份证号、IBAN/SWIFT 与服务器 IP 的 Word 文档",
        "recommended_focus": "审查这份 Word 代理保密协议中的 OA 90 天赊账条款、欧盟客户数据回传合规风险与违约赔偿边界，给出修改建议。",
        "text": "",
    },
    {
        "id": "crossborder-excel-ledger",
        "kind": "xlsx",
        "asset_file": "crossborder-pricing-ledger.xlsx",
        "title": "Excel 表格（客户底价与收款账期）",
        "filename": "跨境大客户底价与收款账期表-Excel示例.xlsx",
        "category": "Excel",
        "description": "含 5 家中欧美客户名称、对接人、电话、邮箱、银行卡/IBAN、FOB 底价与订单金额的 Excel 台账",
        "recommended_focus": "分析这份跨境客户账期与底价台账中暴露的高危回款风险（OA 账期、BEC 变更收款账号、Prop 65 索赔），按优先级给出风控清单。",
        "text": "",
    },
    {
        "id": "crossborder-ppt-deck",
        "kind": "pptx",
        "asset_file": "crossborder-q4-review.pptx",
        "title": "PPT 汇报（Q4 客户复盘与报价方案）",
        "filename": "出海硬件Q4大客户复盘与报价-PPT示例.pptx",
        "category": "PPT",
        "description": "3 页商业复盘 PPT：含公司全称、汇报人手机邮箱、客户底价、收款账号、律师执业证与服务器 IP",
        "recommended_focus": "复核这份 Q4 出海大客户复盘 PPT 里的欧洲客户信用证条款和 GDPR 整改方案，指出对外汇报前的合规漏洞。",
        "text": "",
    },
    {
        "id": "overseas-rfq-dispute",
        "kind": "text",
        "title": "TXT 邮件（海外买家 D/P 拒付与 BEC 诈骗）",
        "filename": "海外买家付款变更与BEC风险邮件-TXT示例.txt",
        "category": "TXT",
        "description": "欧美买家发货前突然要求改 100% D/P 托收、倒扣索赔并变更英国收款 IBAN（典型外贸 BEC 诈骗）",
        "recommended_focus": "分析这封英文外贸邮件中的 D/P 托收风险、追溯扣款陷阱与收款账户变更诈骗（BEC）信号，起草专业且强硬的应对回复策略。",
        "text": (
            "Subject: URGENT Payment Term Change & Quality Chargeback - PO-2026-US4419 / BL-SZX26091842\n"
            "From: Sarah Miller <sarah.miller@pacificcrest-example.com> (+1-415-555-0198)\n"
            "To: Li Mingyuan <mingyuan.li@lingnan-example.cn> (+86 13900139922)\n"
            "Company: Pacific Crest Home Goods LLC (San Francisco, CA) -> 广州岭南精密制造有限公司 (Guangzhou Lingnan Precision Co., Ltd.)\n\n"
            "Dear Li Mingyuan (李明远),\n\n"
            "Regarding shipment BL-SZX26091842 under PO-2026-US4419 (total invoice USD 86,400.00 / 人民币622,000元):\n"
            "1. Our CFO requires changing the balance term from 70% T/T before shipment to 100% D/P at sight after cargo arrival in Long Beach, otherwise Pacific Crest Home Goods LLC will hold all future Q1 orders.\n"
            "2. Because packaging labels missed our updated California Prop 65 wording, we are applying a retroactive chargeback of USD 15,500.00 deducted directly from this invoice.\n"
            "3. Please also refund the sample tooling deposit of USD 6,200.00 immediately to our new UK treasury account IBAN GB29 NWBK 6016 1331 9268 19 (SWIFT: NWBKGB2LXXX) instead of our previous US account.\n\n"
            "Please confirm within 24 hours.\n"
            "Best regards,\n"
            "Sarah Miller, Procurement Director, Pacific Crest Home Goods LLC"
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
