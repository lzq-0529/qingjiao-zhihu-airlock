"""Synthetic cross-border & legal demo documents for Zhihu Hackathon S3 (100% fictional)."""
from __future__ import annotations

HACKATHON_SAMPLES: list[dict[str, str]] = [
    {
        "id": "crossborder-oem-contract",
        "title": "跨境 OEM 供货与收款合同（中英双语）",
        "filename": "跨境OEM供货合同-深湾智造xNordlicht.txt",
        "category": "AI×出海·核心样稿",
        "description": "深圳智能硬件出海合同：含工厂底价、德国买家税号/IBAN/SWIFT、OA 90天账期、L/C 软条款与欧盟 GDPR 数据出境陷阱",
        "recommended_focus": "审阅这份跨境 OEM 合同里的 OA 90 天账期、信用证软条款、模具知识产权归属及欧盟 GDPR 数据传输风险，给出可直接发给买家的谈判修改建议。",
        "text": (
            "CROSS-BORDER OEM SUPPLY & DATA COMPLIANCE AGREEMENT（跨境 OEM 供货协议）\n\n"
            "合同编号：PO-2026-DE8841\n"
            "卖方（Supplier）：深圳深湾智造科技有限公司（Shenzhen Shenwan Robotics Co., Ltd.）\n"
            "卖方地址：深圳市南山区科苑南路3099号\n"
            "卖方项目负责人：陈启明，联系电话：13800138899，邮箱：qiming.chen@shenwan-example.cn\n"
            "卖方收款银行账号：6222021001123456789（招商银行深圳南山支行）\n\n"
            "买方（Buyer）：Nordlicht Robotics GmbH\n"
            "买方地址：Landsberger Str. 110, Munich, Germany\n"
            "买方采购总监：Klaus Weber，电话：+49 89 4120 7788，邮箱：klaus.weber@nordlicht-example.de\n"
            "买方欧盟税号 VAT No.: DE298471653\n"
            "买方指定结算账户：IBAN DE89 3704 0044 0532 0130 00，SWIFT/BIC: COBADEFFXXX\n\n"
            "一、报价与结算条款（Pricing & Payment）\n"
            "1. 出厂底价：FOB Shenzhen USD 42.50/unit（折合人民币306元/台），首批 5,000 台总货值人民币1,530,000元（USD 212,500.00），模具开发费由深圳深湾智造科技有限公司垫付人民币130,000元。\n"
            "2. 付款方式：20% T/T 预付定金，剩余 80% 货款采用 OA 90 天远期信用证（L/C）结算，且议付单据必须附带由 Klaus Weber 个人亲笔签发的《最终检验放行函（Inspection Certificate）》。\n\n"
            "二、知识产权与跨境数据合规（IP & GDPR Cross-Border Transfer）\n"
            "3. 所有基于本订单开发的模具、固件源码及改进专利，无论开发费用由哪方承担，全部归 Nordlicht Robotics GmbH 独占所有，深圳深湾智造科技有限公司不得向任何第三方展示或复用。\n"
            "4. 设备在欧盟终端运行产生的用户定位与诊断日志（含欧盟消费者手机号与家庭 Wi-Fi MAC），须实时回传至深圳深湾智造科技有限公司内网服务器 192.168.10.25 进行云端 AI 排障；若因此触发 GDPR 监管罚款，全部连带赔偿由卖方承担。\n\n"
            "三、争议解决\n"
            "5. 本协议受德国法律管辖，任何争议仅提交慕尼黑地方法院排他审理，陈启明须代表卖方在收到通知后 7 日内提交全部成本明细。"
        ),
    },
    {
        "id": "overseas-rfq-dispute",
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
        "title": "涉密技术合作纠纷起诉状（中文法务）",
        "filename": "涉密技术合作起诉状-演示.txt",
        "category": "中文法务·防开盒",
        "description": "展示商业引擎 30+ 类中文法务实体识别（案号/律师执业证/身份证/银行卡/金额/机构全简称）+ 防开盒发知乎",
        "recommended_focus": "核查这份技术服务合同起诉状的管辖权、违约证据链、金额追索与主体表述一致性，给出诉讼补强建议。",
        "text": (
            "民事起诉状\n\n"
            "案号：（2026）粤0305民初12886号\n"
            "原告：林嘉禾，公民身份号码：110105199003070016，住址：广东省深圳市南山区粤海街道高新南九道45号，联系电话：13900001234，邮箱：linjiahe@example.com。\n"
            "委托诉讼代理人：周明远，深圳星桥律师事务所律师，律师执业证号：14403201810327645。\n"
            "被告：杭州云帆智能科技有限公司，统一社会信用代码：91330106MA2H3K5X7R，法定代表人：沈知行，住所地：浙江省杭州市余杭区文一西路969号。\n\n"
            "诉讼请求：\n"
            "1. 判令被告杭州云帆智能科技有限公司向原告林嘉禾支付拖欠的技术咨询服务费人民币286,400元（收款账号：6225880212345678）；\n"
            "2. 本案诉讼费由云帆公司承担。\n\n"
            "事实与理由：\n"
            "原告林嘉禾与被告杭州云帆智能科技有限公司签署技术咨询协议。项目交付验收后，云帆公司法定代表人沈知行以内部审批流程未完成为由迟迟未付款。现原告依法向深圳市南山区人民法院提起诉讼，望判如所请。"
        ),
    },
]


def get_sample(sample_id: str) -> dict[str, str] | None:
    for item in HACKATHON_SAMPLES:
        if item["id"] == sample_id:
            return item
    return None
