"""Synthetic cross-border & legal demo documents for Zhihu Hackathon S3 (100% fictional).

Sample #1 is a realistic 1-page bilingual PDF contract complete with:
- Red circular official corporate seal (detected by OpenCV seal-v3)
- Two blue-ink cursive handwritten signatures (detected by sig-v1)
- Real scannable verification QR code (detected by qr-v1)
- Bilingual corporate/banking/pricing/GDPR sensitive entities (IBAN, SWIFT, VAT, USD, IP, ID card)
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
        "title": "跨境 OEM 合同 PDF（含红章 / 手写签名 / 二维码）",
        "filename": "跨境OEM供货合同-含红章手写签名.pdf",
        "category": "PDF 原位脱敏·推荐",
        "description": "100% 虚构中德双语正式合同 PDF：含红色圆形公章、中英文蓝黑手写签名、查验二维码、工厂底价、IBAN/SWIFT、EU VAT 与 GDPR 服务器 IP",
        "recommended_focus": "审阅这份跨境 OEM 合同里的 OA 90 天账期、信用证软条款、模具知识产权归属及欧盟 GDPR 数据传输风险，给出可直接发给买家的谈判修改建议。",
        "text": "",
    },
    {
        "id": "overseas-rfq-dispute",
        "kind": "text",
        "title": "海外买家 RFQ 与信用证拒付风险邮件（英文）",
        "filename": "海外买家付款变更与BEC风险邮件-PacificCrest.txt",
        "category": "AI×出海·英文询盘",
        "description": "欧美买家发货前突然要求改 100% D/P 托收、倒扣索赔并变更英国收款 IBAN（典型外贸 BEC 诈骗场景）",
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
    {
        "id": "legal-nda-case",
        "kind": "text",
        "title": "涉密技术合作纠纷起诉状（中文法务）",
        "filename": "涉密技术合作起诉状-演示.txt",
        "category": "中文法务·全要素",
        "description": "展示商业引擎 30+ 类中文法务实体识别（案号 / 律师执业证 / 身份证 / 银行卡 / 金额 / 机构全简称）与发知乎前体检去敏",
        "recommended_focus": "核查这份技术服务合同起诉状的管辖权、违约证据链、金额追索与主体表述一致性，给出诉讼补强建议。",
        "text": (
            "民事起诉状\n\n"
            "案号：（2026）粤0305民初12886号\n"
            "原告：深圳市云桥数据科技有限公司（统一社会信用代码：91440300MA5D78219X）\n"
            "法定代表人：林志远，身份证号：440305198805123418，电话：13700137766\n"
            "委托诉讼代理人：周明律师（执业证号：14403201810092831），邮箱：zhouming.law@example.cn\n"
            "住所地：深圳市南山区高新南九道45号\n\n"
            "被告：上海星澜智能装备有限公司\n"
            "法定代表人：赵建国，电话：13600136655\n"
            "收款核对账户：6228480018827364512（中国农业银行上海浦东分行）\n\n"
            "诉讼请求：\n"
            "1. 判令被告支付拖欠的技术服务尾款人民币860,000元及逾期违约金人民币92,400元；\n"
            "2. 本案诉讼费由被告承担。\n\n"
            "事实与理由：\n"
            "双方于2025年11月签署《工业视觉质检算法开发协议》，原告已于2026年3月完成交付并部署至被告内网服务器 10.24.88.16，但被告以内部审批未走完为由长期拖欠尾款。"
        ),
    },
]


def get_sample(sample_id: str) -> dict[str, Any] | None:
    for item in HACKATHON_SAMPLES:
        if item["id"] == sample_id:
            return item
    return None


def sample_pdf_path(sample: dict[str, Any]) -> Path | None:
    asset = sample.get("asset_file")
    if not asset:
        return None
    path = ASSETS_DIR / str(asset)
    return path if path.is_file() else None
