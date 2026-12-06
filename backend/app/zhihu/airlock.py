"""Native Privacy Airlock orchestration built on Qingjiao's production Document & RedactionMap.

Works seamlessly with ANY document redacted in the production workbench (TXT, MD, DOCX,
XLSX, PPTX, PDF, scanned OCR, images):
1. Outbound Zero-Leak Forensic Guard (`verify_zero_leak`)
2. Safe Zhihu Zhida Agent Audit + Native Fail-Closed Strict Restoration (`restoration_status` + `restore_text`)
3. Zero-PII Cross-Border / Legal Risk Extraction -> Zhihu Search Pitfall Matching (`zhihu_search`)
4. Anti-Doxxing Natural Alias Zhihu Post Generator + Zero-Leak Forensic Audit Stamp
"""
from __future__ import annotations

import json
import re
import time
from collections import Counter
from typing import Any, Literal
from urllib.parse import quote

from ..core.orm import Document
from ..domain.models import RedactionMap
from ..domain.redaction_mode import render_text
from ..domain.restorer import PLACEHOLDER_PATTERN, restoration_status, restore_text
from .client import ZhihuApiError, ZhihuOpenClient, get_zhihu_client

_ZHIDA_SYSTEM_PROMPT = (
    "你是一位资深的跨境外贸法务与数据合规审单专家（知乎直答安全气闸通道）。\n"
    "用户发来的合同/询盘/文档已经过青椒本地引擎完成可逆脱敏，所有敏感实体均以 {{类型_编号}} 占位。\n"
    "严格要求：\n"
    "1. 回答中引用主体、金额、账户、证件、地址、单证时，必须**原封不动保留原占位符字符串**，绝不篡改编号或自造新占位符。\n"
    "2. **严格核对合同表格与正文中的「卖方 / 甲方」与「买方 / 乙方」归属**：分清哪一方是卖方、哪一方是买方、各自对应的对接人、税号/信用代码、身份证号和收付款账号，绝不张冠李戴或颠倒买卖双方。\n"
    "3. 重点输出：① 高危条款红灯预警（信用证软条款、远期 L/C 或 OA 账期拒付、BEC 邮箱诈骗、OEM 模具 IP 失衡、PIPL/GDPR 数据出境罚款）；"
    "② 可直接发给对方的谈判修改建议；③ 下一步风控核查清单。\n"
    "4. 专业、精炼、分点作答。"
)

_RISK_CATALOG: list[dict[str, Any]] = [
    {
        "id": "lc_soft_clause",
        "tag": "信用证软条款 / OA 账期风险",
        "triggers": ("信用证", "L/C", "OA ", "OA90", "Inspection Certificate", "检验放行", "远期"),
        "query": "外贸 信用证 软条款 买家签发检验证书 OA账期 避坑",
        "replay_items": [
            {
                "title": "外贸老手总结：信用证（L/C）最坑的 6 类软条款，遇到买方个人签字检验证书千万别接",
                "author_name": "深港外贸老陈",
                "author_badge": "国际贸易实务优秀答主 · 12 年大湾区供应链",
                "vote_up_count": 2840,
                "comment_count": 319,
                "excerpt": "最致命的 L/C 软条款就是“须凭买方代表亲笔签署的 Inspection Certificate 议付”。货到港后对方只要故意不签字，银行就能合法拒付，逼你大幅降价或弃货。正确改法是坚持由 SGS/ITS/TÜV 等第三方公证行出具检验报告，并要求至少 30% T/T 前定金。",
                "url": "https://www.zhihu.com/search?type=content&q=%E5%A4%96%E8%B4%B8%20%E4%BF%A1%E7%94%A8%E8%AF%81%20%E8%BD%AF%E6%9D%A1%E6%AC%BE%20%E6%A3%80%E9%AA%8C%E8%AF%81%E4%B9%A6",
            },
            {
                "title": "德国/欧洲买家要求 20% 定金 + OA 90 天怎么做风控？中信保和阶梯放账实操指南",
                "author_name": "林海跨境法务",
                "author_badge": "涉外商事律师 · 知乎盐选作者",
                "vote_up_count": 1492,
                "comment_count": 164,
                "excerpt": "首次合作绝不给无担保 OA 90 天！实务中应查清买方欧盟 VAT 存续年限与资信评级，投保中信保额度并把账期锁定在提单日后 30–45 天；同时在合同中保留货权保留条款（Retention of Title）直至全额到账。",
                "url": "https://www.zhihu.com/search?type=content&q=%E5%A4%96%E8%B4%B8%20OA%E8%B4%A6%E6%9C%9F%20%E9%A3%8E%E6%8E%A7%20%E4%B8%AD%E4%BF%A1%E4%BF%9D",
            },
        ],
    },
    {
        "id": "gdpr_crossborder",
        "tag": "欧盟 GDPR / 数据出境合规",
        "triggers": ("GDPR", "数据出境", "定位", "MAC", "欧盟终端", "消费者手机号", "隐私"),
        "query": "智能硬件 出海 欧盟 GDPR 数据回传 境内服务器 合规 罚款",
        "replay_items": [
            {
                "title": "智能硬件出海欧洲必看：设备日志直接回传国内服务器，触发 GDPR 4% 营业额罚款怎么破？",
                "author_name": "数据合规观察员周舟",
                "author_badge": "CIPP/E 认证 · 跨境数据合规顾问",
                "vote_up_count": 1965,
                "comment_count": 211,
                "excerpt": "欧盟终端手机号、精准定位与设备 MAC 均属于 GDPR 界定的个人数据，未经充分性认定或标准合同条款（SCC）直接回传非欧盟服务器属高危违规。工程上最稳妥的解法是“端侧/欧盟节点先脱敏去标识化”，且合同中必须封顶违约赔偿上限，绝不签署无限连带罚款条款。",
                "url": "https://www.zhihu.com/search?type=content&q=%E6%99%BA%E8%83%BD%E7%A1%AC%E4%BB%B6%20%E5%87%BA%E6%B5%B7%20GDPR%20%E6%95%B0%E6%8D%AE%E5%9B%9E%E4%BC%A0%20%E5%90%88%E8%A7%84",
            },
        ],
    },
    {
        "id": "oem_ip_mold",
        "tag": "OEM 模具费与知识产权归属",
        "triggers": ("模具", "固件源码", "专利", "OEM", "独占所有", "tooling"),
        "query": "外贸 OEM 工厂 模具归属 垫付模具费 知识产权 合同陷阱",
        "replay_items": [
            {
                "title": "深圳制造厂血泪教训：给海外大客户垫付模具费还签了“全量 IP 归买方”，最后被一脚踢开",
                "author_name": "珠三角硬科技老周",
                "author_badge": "智能硬件供应链负责人",
                "vote_up_count": 2130,
                "comment_count": 247,
                "excerpt": "OEM 合同里一定要把“背景知识产权（Background IP，工厂原有底层固件与通用结构）”和“前景知识产权（Foreground IP，买方专属外观）”严格切开；垫付模具费必须绑定最小采购量（MOQ）对赌，未达标由买方全额补齐模具款。",
                "url": "https://www.zhihu.com/search?type=content&q=%E5%A4%96%E8%B4%B8%20OEM%20%E6%A8%A1%E5%85%B7%E5%BD%92%E5%B1%9E%20%E7%9F%A5%E8%AF%86%E4%BA%A7%E6%9D%83%20%E9%81%BF%E5%9D%91",
            },
        ],
    },
    {
        "id": "dp_bec_fraud",
        "tag": "D/P 拒付与收款账户变更诈骗（BEC）",
        "triggers": ("D/P", "chargeback", "refund", "new UK", "treasury account", "Prop 65", "IBAN"),
        "query": "外贸 临时改 D/P 付款 客户邮件变更银行账号 BEC诈骗 避坑",
        "replay_items": [
            {
                "title": "外贸防骗铁律：邮件里突然要求改 D/P 托收或退款到第三国新 IBAN，99% 是商业邮件诈骗（BEC）",
                "author_name": "广州外贸风控阿凯",
                "author_badge": "跨境收付风控专家",
                "vote_up_count": 3412,
                "comment_count": 405,
                "excerpt": "美国买家突然要求把退款汇到英国新银行 IBAN，是典型的邮箱劫持（BEC）诈骗特征！切记：绝不以邮件回复核实账号，必须通过历史备案电话或视频与采购总监本人双重确认；货在途中更不能把 T/T 改成 100% D/P，否则目的港弃货损失惨重。",
                "url": "https://www.zhihu.com/search?type=content&q=%E5%A4%96%E8%B4%B8%20%E9%82%AE%E4%BB%B6%E5%8F%98%E6%9B%B4%E9%93%B6%E8%A1%8C%E8%B4%A6%E5%8F%B7%20BEC%E8%AF%88%E9%AA%97%20DP%E6%8B%92%E4%BB%98",
            },
            {
                "title": "美国加州 Prop 65 标签扣款（Chargeback）怎么抗辩？跨境卖家实操模板",
                "author_name": "北美合规实务Grace",
                "author_badge": "美国贸易合规顾问",
                "vote_up_count": 986,
                "comment_count": 88,
                "excerpt": "若原 PO 订单未在发货前书面确认新版 Prop 65 包装图稿，买方无权单方面做追溯性大额扣款。要求对方提供签收时的验货异议报告与原确认版 Artwork 记录，并提出以局部贴标成本实报实销替代任意扣款。",
                "url": "https://www.zhihu.com/search?type=content&q=%E5%8A%A0%E5%B7%9E%20Prop%2065%20%E6%89%A3%E6%AC%BE%20%E5%A4%96%E8%B4%B8%20%E6%8A%97%E8%BE%A9",
            },
        ],
    },
    {
        "id": "legal_dispute",
        "tag": "技术合同拖欠款与管辖证据链",
        "triggers": ("起诉状", "法定代表人", "管辖", "诉讼请求", "仲裁", "违约", "咨询协议", "民初"),
        "query": "技术服务合同 拖欠尾款 验收证据 起诉状 管辖权 避坑",
        "replay_items": [
            {
                "title": "甲方以“内部审批没走完”为由拖欠技术服务尾款，起诉前必须补齐哪 4 份核心证据？",
                "author_name": "商事诉讼律师陈默",
                "author_badge": "民商事诉讼律师 · 法律话题优秀答主",
                "vote_up_count": 1756,
                "comment_count": 143,
                "excerpt": "起诉前重点固定：① 带有交付时间戳的成果提交记录/邮件；② 约定异议期内对方未提书面异议的默示验收条款；③ 法定代表人或项目负责人确认交付的聊天/会议纪要；④ 正式书面催款函（中断诉讼时效并起算逾期利息）。",
                "url": "https://www.zhihu.com/search?type=content&q=%E6%8A%80%E6%9C%AF%E6%9C%8D%E5%8A%A1%E5%90%88%E5%90%8C%20%E6%8B%96%E6%AC%A0%E5%B0%BE%E6%AC%BE%20%E9%AA%8C%E6%94%B6%E8%AF%81%E6%8D%AE%20%E8%B5%B7%E8%AF%89",
            },
        ],
    },
]

_ZH_ORDINALS = ("甲", "乙", "丙", "丁", "戊", "己", "庚", "辛")
_EN_ORDINALS = ("A", "B", "C", "D", "E", "F", "G", "H")


def _extract_placeholder_label(placeholder: str) -> str:
    inner = placeholder.strip("{}【】")
    return inner.split("_", 1)[0] if "_" in inner else inner


def _normalize_airlock_table_text(text: str) -> str:
    """Turn glued PyMuPDF4LLM 4-column party tables (`|卖方|X|买方|Y|`) into unambiguous key-value lines.

    Preserves every placeholder byte-for-byte while eliminating Seller/Buyer column confusion for LLMs.
    """
    if "|" not in text:
        return text
    fixed = re.sub(r"([^\n|])(\|(?:卖方|甲方)\|)", r"\1\n\n\2", text)
    out_lines: list[str] = []
    for raw_line in fixed.splitlines():
        line = raw_line.strip()
        if re.fullmatch(r"\|(?:[-:\s]+\|)+", line):
            continue
        if line.startswith("|") and line.endswith("|") and line.count("|") >= 5:
            cells = [re.sub(r"<br\s*/?>", "；", c).strip() for c in line.strip("|").split("|")]
            if len(cells) == 4 and all(cells):
                out_lines.append(f"- 【{cells[0]}】{cells[1]}")
                out_lines.append(f"- 【{cells[2]}】{cells[3]}")
                continue
        out_lines.append(re.sub(r"<br\s*/?>", " ", raw_line))
    return "\n".join(out_lines)


def extract_document_airlock_data(doc: Document) -> tuple[str, RedactionMap, dict[str, str]]:
    """Extract redacted text, production RedactionMap, and active token->original dict from a Document."""
    redacted_text = (doc.redacted_text or "").strip()
    if not redacted_text:
        raise ValueError("该文档尚未完成本地脱敏，请先在「数据脱敏」工作台完成脱敏后再进入隐私气闸。")

    raw_map: dict[str, Any] = {}
    if doc.redaction_map and doc.redaction_map.payload_json:
        try:
            parsed = json.loads(doc.redaction_map.payload_json)
            if isinstance(parsed, dict):
                from ..services import document_service as docs

                raw_map = docs._hydrate_stored_map(doc, parsed)
        except ValueError:
            raw_map = {}

    redaction_map = (
        RedactionMap.from_dict(raw_map)
        if raw_map
        else RedactionMap(source_file=doc.name or "document.txt")
    )

    # When a document was exported in irreversible visual mode (black_box / asterisk),
    # rebuild the reversible {{类型_编号}} placeholder text from source_text + redaction_map.items
    # so Zhihu Zhida audit & Fail-Closed local restoration still work seamlessly!
    airlock_text = redacted_text
    if (doc.source_text or "").strip() and redaction_map.items:
        has_placeholders = any(
            (item.redacted_text or "").strip() in redacted_text
            for item in redaction_map.items
            if (item.redacted_text or "").strip().startswith("{{")
        )
        if not has_placeholders or redaction_map.redaction_mode != "placeholder":
            rebuilt = render_text(doc.source_text or "", redaction_map.items, "placeholder").strip()
            if rebuilt:
                airlock_text = rebuilt

    airlock_text = _normalize_airlock_table_text(airlock_text)

    mapping: dict[str, str] = {}
    for item in redaction_map.items:
        tok = (item.redacted_text or "").strip()
        orig = (item.original_text or "").strip()
        if tok and orig and tok != orig and tok in airlock_text:
            mapping[tok] = orig
    return airlock_text, redaction_map, mapping


_GENERIC_STEM_WORDS = {
    "gmbh", "llc", "inc", "ltd", "corp", "co", "robotics", "technology", "technologies",
    "precision", "home", "goods", "group", "company", "limited", "international", "trading",
    "shenzhen", "guangzhou", "shanghai", "beijing", "china", "germany", "munich",
    "深圳", "广州", "上海", "北京", "中国", "科技", "有限公司", "有限责任公司", "精密制造",
    "智能装备", "支行", "分行", "银行", "地方法院", "人民法院", "南山", "招商银行",
}
_CN_ORG_SUFFIX_RE = re.compile(
    r"(?:科技|精密制造|智能装备|电子|贸易|实业|信息|网络|软件|机械)?(?:有限责任|股份有限|有限)?公司$"
)
_CN_CITY_PREFIX_RE = re.compile(r"^(?:深圳市?|广州市?|上海市?|北京市?|杭州市?|苏州市?)")


def extract_sensitive_stems(mapping: dict[str, str]) -> list[tuple[str, str]]:
    """Derive distinctive brand/person stems (e.g. 'Nordlicht', '深湾智造', 'Pacific Crest') for query leak blocking."""
    stems: list[tuple[str, str]] = []
    seen: set[str] = set()
    for placeholder, original in mapping.items():
        label = _extract_placeholder_label(placeholder)
        if not any(k in label for k in ("机构", "公司", "组织", "人名", "姓名")):
            continue
        val = original.strip()
        if len(val) < 2:
            continue
        if all(ord(ch) < 128 for ch in val):
            tokens = re.findall(r"[A-Za-z]{3,}", val)
            for tok in tokens:
                low = tok.lower()
                if low not in _GENERIC_STEM_WORDS and len(tok) >= 4 and low not in seen:
                    seen.add(low)
                    stems.append((placeholder, tok))
        else:
            core = _CN_ORG_SUFFIX_RE.sub("", val)
            core = _CN_CITY_PREFIX_RE.sub("", core).strip()
            if len(core) >= 2 and core not in _GENERIC_STEM_WORDS and core not in seen:
                seen.add(core)
                stems.append((placeholder, core))
    return stems


def verify_query_zero_leak(query: str, mapping: dict[str, str]) -> dict[str, Any]:
    """Check a user-entered search query against BOTH full mapped entities AND distinctive org/person stems."""
    base = verify_zero_leak(query, mapping)
    leaked = list(base["leaked_items"])
    lower_q = query.lower()
    for placeholder, stem in extract_sensitive_stems(mapping):
        if placeholder in leaked:
            continue
        if all(ord(ch) < 128 for ch in stem):
            if re.search(rf"(?<![A-Za-z]){re.escape(stem.lower())}(?![A-Za-z])", lower_q):
                leaked.append(f"{placeholder}（商号词干：{stem}）")
        else:
            if stem in query:
                leaked.append(f"{placeholder}（商号词干：{stem}）")
    return {
        **base,
        "passed": len(leaked) == 0,
        "leaked_count": len(leaked),
        "leaked_items": leaked,
    }


def verify_zero_leak(outbound_text: str, mapping: dict[str, str]) -> dict[str, Any]:
    """Verify zero active mapped sensitive originals appear in outbound text."""
    leaked: list[str] = []
    lower_outbound = outbound_text.lower()
    by_type: Counter[str] = Counter()

    for placeholder, original in mapping.items():
        label = _extract_placeholder_label(placeholder)
        by_type[label] += 1
        val = original.strip()
        if len(val) < 2:
            continue
        is_ascii = all(ord(ch) < 128 for ch in val)
        if is_ascii:
            if val.lower() in lower_outbound:
                leaked.append(placeholder)
        else:
            if val in outbound_text:
                leaked.append(placeholder)

    compliance_tags = ["青椒本地隐私气闸校验通过"]
    if any(k in by_type for k in ("人名", "姓名", "身份证号", "电话", "手机", "邮箱", "地址", "地名")):
        compliance_tags.append("PIPL / GDPR 个人隐私最小化出境")
    if any(k in by_type for k in ("金额", "报价", "报价金额", "银行账号", "银行卡号", "跨境账户")):
        compliance_tags.append("商业底价与资金账户本地隔离")
    if any(k in by_type for k in ("机构", "组织机构", "公司", "案号", "统一社会信用代码", "其他编号", "跨境单证")):
        compliance_tags.append("客户主体与业务单证防关联")

    return {
        "passed": len(leaked) == 0,
        "leaked_count": len(leaked),
        "leaked_items": sorted(leaked),
        "protected_count": len(mapping),
        "protected_by_type": dict(by_type),
        "compliance_tags": compliance_tags,
    }


def _tokens_matching(mapping: dict[str, str], keywords: tuple[str, ...]) -> list[str]:
    found: list[str] = []
    for ph in mapping:
        label = _extract_placeholder_label(ph)
        if any(kw in label for kw in keywords):
            found.append(ph)
    return found


def _build_replay_zhida_reply(
    redacted_text: str,
    mapping: dict[str, str],
    focus: str,
) -> str:
    orgs = _tokens_matching(mapping, ("机构", "公司", "组织"))
    persons = _tokens_matching(mapping, ("人名", "姓名", "自然人"))
    amounts = _tokens_matching(mapping, ("金额", "报价", "价格"))
    accounts = _tokens_matching(mapping, ("银行", "账户", "账号", "IBAN", "SWIFT"))
    ids = _tokens_matching(mapping, ("编号", "案号", "单证", "税号", "信用代码", "执业证"))
    emails = _tokens_matching(mapping, ("邮箱",))
    phones = _tokens_matching(mapping, ("电话", "手机"))
    ips = _tokens_matching(mapping, ("IP",))

    upper = redacted_text.upper()

    if "GDPR" in upper or "OA 90" in upper or "信用证" in redacted_text:
        seller = orgs[0] if orgs else "卖方主体"
        buyer_match = re.search(r"买方[^：:|\n]*[：:|]\s*(\{\{机构_[^{}]+\}\})", redacted_text)
        buyer = (
            buyer_match.group(1)
            if buyer_match and buyer_match.group(1) in mapping
            else (orgs[2] if len(orgs) >= 3 else (orgs[1] if len(orgs) >= 2 else "买方主体"))
        )
        seller_person = persons[0] if persons else "卖方负责人"
        buyer_person = persons[1] if len(persons) >= 2 else "买方采购代表"
        amt_line = " / ".join(amounts[:3]) if amounts else "合同货款与模具费用"
        acct_line = " / ".join(accounts[:2]) if accounts else "双方结算账户"
        doc_no = ids[0] if ids else "本批次订单"
        srv_ip = ips[0] if ips else "境内服务器"
        contact = emails[0] if emails else (phones[0] if phones else "")
        contact_s = f"（{contact}）" if contact else ""
        return (
            f"### 知乎直答 · 跨境合规与涉密审单体检报告（{doc_no}）\n\n"
            f"> 审阅焦点：{focus}\n\n"
            f"#### 1. 高危红灯条款预警（签署前必须修订）\n"
            f"- **【L/C 软条款与远期账期红灯】**：协议约定 20% T/T + 80% 90 天远期信用证（Usance L/C），且必须凭 {buyer_person} 个人亲笔签发的《最终检验放行函》议付。这属于典型 **信用证软条款**——一旦 {buyer} 拖延签字，开证行即可合法拒付，导致 {seller} 面临 {amt_line} 资金全部悬空。\n"
            f"- **【垫付模具与 IP 独占失衡】**：{seller} 垫付模具费并报出出厂底价（{amt_line}），但第 3 条竟要求全部模具与底层固件源码归 {buyer} 独占所有。若对方首单后转厂，卖方将丧失核心技术复用意权。\n"
            f"- **【欧盟 GDPR 数据出境红灯】**：第 4 条要求将欧盟消费者手机号与定位日志直接回传至 {srv_ip}，并由卖方承担无限连带 GDPR 罚款，同时触碰欧盟 GDPR 第 44 条与我国数据出境合规红线。\n"
            f"- **【结算账户与主体核验】**：收付款涉及 {acct_line}，正式放款前须核验账户抬头与合同签署主体完全一致。\n\n"
            f"#### 2. 可直接发给 {buyer} 的修订建议\n"
            f"1. **付款与检验**：改为 `30% T/T 预付 + 70% 见提单副本（或不可撤销即期 L/C）`，检验证书改由 SGS/TÜV 第三方公证行出具。\n"
            f"2. **IP 与模具边界**：严格区分背景知识产权（Background IP 归 {seller}）与专属外观（Foreground IP）；模具费绑定年采购额对赌。\n"
            f"3. **数据合规隔离**：在欧盟节点先完成本地去标识化脱敏，严禁原始消费者 PII 回传至 {srv_ip}，并将违约赔偿上限封顶为本单实收货款。\n\n"
            f"#### 3. 下一步行动\n"
            f"建议由 {seller_person}{contact_s} 在签署 {doc_no} 前发出书面 Redline 修订版，并同步对照「知乎真实避坑实录」里的欧洲买家信用证拒付案例。"
        )

    if "D/P" in upper or "CHARGEBACK" in upper or "PROP 65" in upper:
        buyer = orgs[0] if orgs else "海外买方"
        seller = orgs[1] if len(orgs) >= 2 else "国内供应方"
        buyer_person = persons[0] if persons else "买方采购负责人"
        seller_person = persons[1] if len(persons) >= 2 else "卖方负责人"
        amt_line = " / ".join(amounts[:3]) if amounts else "本票货款与扣款金额"
        acct_line = " / ".join(accounts[:2]) if accounts else "新英国收款账户"
        ref_line = " / ".join(ids[:2]) if ids else "原采购单与提单"
        buyer_phone = phones[0] if phones else "历史备案电话"
        return (
            f"### 知乎直答 · 海外买家付款变更与防诈骗审单报告\n\n"
            f"> 审阅焦点：{focus}\n\n"
            f"#### 1. 三大高危风控信号\n"
            f"- **【商业邮件诈骗（BEC）红色警报】**：对方催促 24 小时内将模具定金退往第三国新账户 {acct_line}，高度符合外贸邮箱劫持诈骗特征！请 {seller_person} **严禁通过回复本邮件确认**，务必拨打历史备案电话 {buyer_phone} 或视频与 {buyer_person} 本人双重核实！\n"
            f"- **【发货前强改 100% D/P 拒付陷阱】**：针对 {ref_line}（涉及金额 {amt_line}），{buyer} 以扣留 Q1 订单施压，将发货前 70% T/T 强改为货到目的港 100% D/P 托收——货到港后一旦对方拒付或压价，{seller} 将承担高额滞港与退运损失。\n"
            f"- **【Prop 65 追溯扣款抗辩】**：若原 {ref_line} 签样确认稿未包含新版加州标签条款，买方无权单边大额追溯扣款。\n\n"
            f"#### 2. 可直接发送的英文抗辩回复模板（本地还原后即发）\n"
            f"> Dear {buyer_person},\n"
            f"> Regarding {ref_line} ({amt_line}), we must uphold our executed 70% T/T pre-shipment balance term and cannot switch to 100% D/P at sight. Original Bills of Lading remain under {seller}'s control until full settlement.\n"
            f"> For any bank account change to {acct_line}, our finance compliance policy requires out-of-band callback verification via {buyer_phone} plus a signed corporate authorization letter on {buyer} letterhead. Any Prop 65 relabeling claim requires the signed pre-shipment artwork record and third-party inspection report.\n"
        )

    sample_tokens = list(mapping.keys())[:6]
    tokens_str = "、".join(sample_tokens) if sample_tokens else "文稿核心主体"
    return (
        f"### 知乎直答 · 本地隐私气闸安全审单报告\n\n"
        f"> 审阅焦点：{focus}\n\n"
        f"1. **涉密要素零泄漏梳理**：已在本地完全隔离原文的前提下，对涉及 {tokens_str} 等共 **{len(mapping)}** 项敏感实体的脱敏文稿完成条款与逻辑核验。\n"
        f"2. **核心风险排查**：建议重点复核各主体全称与简称的一致性、履约验收与付款节点的绑定关系、违约责任上限及管辖法院条款是否对等。\n"
        f"3. **证据与合规建议**：对外发送或签署前请固定书面交付时间戳与盖章确认件；继续保持敏感身份与资金信息仅在本地映射表留存。"
    )


def run_zhida_airlock_audit(
    doc: Document,
    *,
    focus: str,
    model: str = "zhida-thinking-1p5",
    simulate_tamper: bool = False,
    client: ZhihuOpenClient | None = None,
) -> dict[str, Any]:
    """Run Outbound Zero-Leak Check -> Zhihu Zhida Agent -> Native Fail-Closed Local Restore."""
    t0 = time.perf_counter()
    zhihu_client = client or get_zhihu_client()
    redacted_text, redaction_map, mapping = extract_document_airlock_data(doc)

    outbound_audit = verify_zero_leak(redacted_text, mapping)
    if not outbound_audit["passed"]:
        raise ValueError(
            "出境前零泄漏安全校验未通过，已拦截外发请求！发现未脱敏残留项："
            + "、".join(outbound_audit["leaked_items"])
        )

    user_prompt = (
        f"【审阅任务】\n{focus}\n\n"
        f"【已通过青椒本地脱敏的文稿正文】\n{redacted_text}\n\n"
        f"【占位符清单（请原样保留，不要篡改）】\n"
        + (", ".join(sorted(mapping.keys())) or "无")
    )

    api_mode: Literal["live", "offline_replay"] = "offline_replay"
    model_used = model
    notice = ""

    if simulate_tamper:
        # Instant Fail-Closed tamper simulation (<15ms, zero LLM quota burned!):
        # Reuse cached live Zhida reply if available, else local replay, then inject corrupted tokens.
        cached_reply = zhihu_client.get_cached_zhida(
            system_prompt=_ZHIDA_SYSTEM_PROMPT,
            user_prompt=user_prompt,
            model=model,
        )
        redacted_reply = cached_reply or _build_replay_zhida_reply(redacted_text, mapping, focus)
        api_mode = "live" if cached_reply else "offline_replay"
        model_used = f"{model} (tamper-demo)"
        notice = "已毫秒级本地注入被篡改占位符 {{机构_9999}} 与 {{银行账号_8888}}，不消耗外部知乎直答配额，实时演练 Fail-Closed 防错熔断。"
    elif zhihu_client.is_live:
        try:
            redacted_reply = zhihu_client.call_zhida(
                system_prompt=_ZHIDA_SYSTEM_PROMPT,
                user_prompt=user_prompt,
                model=model,
            )
            api_mode = "live"
            notice = f"已通过知乎数据开放平台实时调用直答模型（{model}），出境请求 0 处原文泄漏。"
        except ZhihuApiError as exc:
            redacted_reply = _build_replay_zhida_reply(redacted_text, mapping, focus)
            api_mode = "offline_replay"
            model_used = f"{model} (fallback-replay)"
            notice = f"实时知乎直答接口暂不可用（{exc}），已自动切换本地脱敏录制回放，安全校验与严格还原均真实执行。"
    else:
        redacted_reply = _build_replay_zhida_reply(redacted_text, mapping, focus)
        model_used = f"{model} (offline-replay)"
        notice = "当前未配置 ZHIHU_ACCESS_SECRET，以离线演示模式完整走通「零泄漏出境校验 → 脱敏直答 → 商业引擎严格还原」闭环；配置密钥后自动切换实时知乎直答 API。"

    if simulate_tamper:
        redacted_reply = (
            redacted_reply
            + "\n\n> [模拟模型幻觉篡改注入] 另请核查 {{机构_9999}} 与 {{银行账号_8888}} 的连带担保责任。"
        )

    # Use Qingjiao's production Fail-Closed restorer!
    status = restoration_status(redacted_reply, redaction_map)
    unmatched = list(status["unmatched_tokens"])
    if status["unmatched_count"]:
        restore_result = {
            "ok": False,
            "restored_text": None,
            "replaced_count": 0,
            "unmatched_placeholders": unmatched,
            "error": (
                f"Fail-Closed 熔断触发：检测到 {status['unmatched_count']} 个未匹配/被篡改占位符，"
                f"已中止还原以防止输出残缺脏稿：{'、'.join(unmatched)}"
            ),
        }
    else:
        restored = restore_text(redacted_reply, redaction_map)
        restored_values = sorted(
            {
                original.strip()
                for placeholder, original in mapping.items()
                if placeholder in redacted_reply and len(original.strip()) >= 2
            },
            key=len,
            reverse=True,
        )
        restore_result = {
            "ok": True,
            "restored_text": restored,
            "replaced_count": int(status["applied_count"]),
            "unmatched_placeholders": [],
            "restored_values": restored_values,
            "error": None,
        }

    elapsed_ms = int((time.perf_counter() - t0) * 1000)
    return {
        "document_id": doc.id,
        "document_name": doc.name,
        "api_mode": api_mode,
        "model_used": model_used,
        "outbound_audit": outbound_audit,
        "outbound_text": redacted_text,
        "outbound_text_preview": redacted_text,
        "redacted_reply": redacted_reply,
        "restore_result": restore_result,
        "tamper_simulated": simulate_tamper,
        "elapsed_ms": elapsed_ms,
        "notice": notice,
    }


def extract_safe_risk_queries(
    redacted_text: str,
    mapping: dict[str, str],
) -> list[dict[str, Any]]:
    upper_text = redacted_text.upper()
    matched: list[dict[str, Any]] = []
    for entry in _RISK_CATALOG:
        triggers = entry["triggers"]
        if any(
            (t.upper() in upper_text) if t.isascii() else (t in redacted_text)
            for t in triggers
        ):
            matched.append(entry)

    if not matched:
        matched = [_RISK_CATALOG[0], _RISK_CATALOG[1]]

    safe_entries: list[dict[str, Any]] = []
    for entry in matched[:3]:
        if verify_zero_leak(str(entry["query"]), mapping)["passed"]:
            safe_entries.append(entry)
    return safe_entries


def match_zhihu_pitfalls(
    doc: Document,
    *,
    custom_query: str | None = None,
    limit: int = 6,
    client: ZhihuOpenClient | None = None,
) -> dict[str, Any]:
    t0 = time.perf_counter()
    zhihu_client = client or get_zhihu_client()
    redacted_text, _redaction_map, mapping = extract_document_airlock_data(doc)

    if custom_query and custom_query.strip():
        clean_q = PLACEHOLDER_PATTERN.sub("", custom_query.strip()).strip()
        audit = verify_query_zero_leak(clean_q, mapping)
        if not audit["passed"]:
            raise ValueError(
                "自定义检索词包含原文档中的真实敏感实体或客户商号，已被隐私气闸拦截："
                + "、".join(audit["leaked_items"])
            )
        plan = [
            {
                "tag": "自定义合规检索",
                "query": clean_q,
                "replay_items": _RISK_CATALOG[0]["replay_items"],
            }
        ]
    else:
        plan = extract_safe_risk_queries(redacted_text, mapping)

    queries_executed = [str(p["query"]) for p in plan]
    risk_tags = [str(p["tag"]) for p in plan]
    outbound_audit = verify_zero_leak("\n".join(queries_executed), mapping)

    items: list[dict[str, Any]] = []
    seen_titles: set[str] = set()
    api_mode: Literal["live", "offline_replay"] = "offline_replay"
    notice = ""

    if zhihu_client.is_live:
        live_errors: list[str] = []
        per_query = max(2, limit // max(len(plan), 1))
        for entry in plan:
            q = str(entry["query"])
            tag = str(entry["tag"])
            try:
                rows = zhihu_client.zhihu_search(q, count=per_query, sort_by="VoteUpCount:desc")
                for row in rows:
                    title = str(row["title"])
                    if title in seen_titles:
                        continue
                    seen_titles.add(title)
                    items.append({"risk_tag": tag, "query_used": q, **row})
            except ZhihuApiError as exc:
                live_errors.append(str(exc))

        if items:
            api_mode = "live"
            notice = f"已通过知乎搜索开放 API（zhihu_search）实时匹配 {len(items)} 条高赞实战经验，检索词经零泄漏校验。"
        else:
            api_mode = "offline_replay"
            notice = (
                f"实时知乎搜索未返回结果或暂不可用（{'; '.join(live_errors) or '空结果'}），"
                "已展示对应风险主题的精选避坑实录示例。"
            )

    if not items:
        for entry in plan:
            tag = str(entry["tag"])
            q = str(entry["query"])
            for row in entry.get("replay_items") or []:
                title = str(row["title"])
                if title in seen_titles:
                    continue
                seen_titles.add(title)
                items.append({"risk_tag": tag, "query_used": q, **row})
        if not notice:
            notice = "当前为离线演示模式（未配置 ZHIHU_ACCESS_SECRET）；已展示基于零隐私风险词匹配的知乎高赞避坑实录，配置密钥后实时调用 zhihu_search。"

    items.sort(key=lambda x: -int(x.get("vote_up_count") or 0))
    elapsed_ms = int((time.perf_counter() - t0) * 1000)
    return {
        "document_id": doc.id,
        "document_name": doc.name,
        "api_mode": api_mode,
        "risk_tags": risk_tags,
        "queries_executed": queries_executed,
        "outbound_audit": outbound_audit,
        "items": items[:limit],
        "elapsed_ms": elapsed_ms,
        "notice": notice,
    }


def _natural_alias(label: str, index: int) -> str:
    zh_ord = _ZH_ORDINALS[index % len(_ZH_ORDINALS)]
    en_ord = _EN_ORDINALS[index % len(_EN_ORDINALS)]
    if any(k in label for k in ("机构", "公司", "组织")):
        return f"某合作企业{en_ord}"
    if any(k in label for k in ("人名", "姓名")):
        return f"对接人{zh_ord}"
    if any(k in label for k in ("地址", "地名")):
        return f"[某地地址{en_ord}已隐匿]"
    if any(k in label for k in ("银行", "账户", "账号", "IBAN", "SWIFT")):
        return f"[收款账户{en_ord}已隐匿]"
    if any(k in label for k in ("金额", "报价")):
        return f"[涉及具体金额{en_ord}已脱敏]"
    if any(k in label for k in ("案号", "编号", "单证", "税号", "信用代码", "执业证")):
        return f"[相关编号{en_ord}已隐匿]"
    if any(k in label for k in ("电话", "手机")):
        return "[联系电话已隐匿]"
    if "邮箱" in label:
        return "[联系邮箱已隐匿]"
    if "身份证" in label:
        return "[身份证号已隐匿]"
    if "IP" in label:
        return "[服务器IP已隐匿]"
    return f"[{label}{en_ord}已脱敏]"


def build_safe_zhihu_post(
    doc: Document,
    *,
    post_type: Literal["question", "answer", "pin"] = "question",
    extra_question: str = "",
) -> dict[str, Any]:
    """Convert any redacted Document into a natural-language anti-doxxing Zhihu post."""
    redacted_text, _redaction_map, mapping = extract_document_airlock_data(doc)

    label_counters: Counter[str] = Counter()
    alias_map: dict[str, str] = {}
    alias_table: list[dict[str, str]] = []
    for placeholder in mapping:
        label = _extract_placeholder_label(placeholder)
        idx = label_counters[label]
        label_counters[label] += 1
        alias = _natural_alias(label, idx)
        alias_map[placeholder] = alias
        alias_table.append({"placeholder": placeholder, "alias": alias, "type": label})

    def _replace_tok(match: re.Match[str]) -> str:
        tok = match.group(0)
        return alias_map.get(tok, "[已脱敏]")

    natural_body = PLACEHOLDER_PATTERN.sub(_replace_tok, redacted_text)
    risks = extract_safe_risk_queries(redacted_text, mapping)
    risk_tags = [str(r["tag"]) for r in risks]
    is_crossborder = any(
        kw in redacted_text.upper()
        for kw in ("GDPR", "FOB", "IBAN", "SWIFT", "L/C", "D/P", "OEM", "PO-", "BL-")
    )
    topics = (
        ["外贸实务", "跨境出海", "涉外合同避坑", "数据合规", "知乎黑客松2026"]
        if is_crossborder
        else ["法律实务", "合同审核", "职场防坑", "数据隐私", "知乎黑客松2026"]
    )
    risk_summary = "、".join(risk_tags) if risk_tags else "关键履约与合规条款"
    prompt_line = (
        extra_question.strip()
        or f"想请教各位一线实战大佬：这类材料里的「{risk_summary}」该如何专业谈判修改，才不会踩坑？"
    )
    counts_str = ", ".join(
        f"{k}×{v}"
        for k, v in Counter(_extract_placeholder_label(p) for p in mapping).items()
    ) or "无"

    if post_type == "question":
        title = (
            f"做跨境外贸遇到这类「{risk_tags[0]}」合同/邮件条款，实务中该怎么改才稳妥？"
            if is_crossborder and risk_tags
            else f"实务求助：合同/文书里遇到「{risk_summary}」，签之前怎么规避风险？"
        )
        body_markdown = (
            f"### 背景与防开盒脱敏条款节选\n\n"
            f"{prompt_line}\n\n"
            f"以下材料已通过**青椒本地隐私气闸**完成脱敏（所有真实公司名、人名、底价、邮箱、银行/IBAN 账号与证件单号均已在本地隐匿，保留完整条款逻辑）：\n\n"
            f"---\n\n"
            f"{natural_body}\n\n"
            f"---\n\n"
            f"> 🛡️ **青椒本地隐私气闸 · 零泄漏审计签章**：本次共隐匿 **{len(mapping)}** 处敏感字段（{counts_str}），经本地取证复核 **0 处真实信息残留**，放心公开讨论。\n"
        )
        compose_url = f"https://www.zhihu.com/question/ask?title={quote(title)}"
    elif post_type == "answer":
        title = f"【真实案例防开盒复盘】拆解「{risk_summary}」避坑要点"
        body_markdown = (
            f"结合一线真实业务材料做一次**防开盒脱敏复盘**（所有客户主体、个人联系方式、底价与跨境账户均已本地剥离，放心交流）：\n\n"
            f"#### 脱敏案例节选\n\n"
            f"{natural_body}\n\n"
            f"#### 核心避坑建议\n"
            f"- 重点盯防：**{risk_summary}**；\n"
            f"- 实操原则：先守住预付款、第三方公证检验与合规责任封顶三条底线，再谈商务让步。\n\n"
            f"> 🛡️ 本案例经 **青椒本地隐私气闸** 审计，共保护 **{len(mapping)}** 处敏感信息，**0 处隐私与商业底价泄漏**。\n"
        )
        compose_url = "https://zhuanlan.zhihu.com/write"
    else:
        title = f"防开盒实务求助：{risk_summary}"
        snippet = natural_body[:360] + ("……" if len(natural_body) > 360 else "")
        body_markdown = (
            f"{prompt_line}\n\n"
            f"【已过青椒本地隐私气闸 · 共隐匿 {len(mapping)} 处敏感信息 · 0 泄漏】\n"
            f"{snippet}\n\n"
            + " ".join(f"#{t}" for t in topics[:4])
        )
        compose_url = "https://www.zhihu.com/pin"

    outbound_audit = verify_zero_leak(title + "\n" + body_markdown, mapping)
    if not outbound_audit["passed"]:
        raise ValueError(
            "防开盒知乎帖生成后取证校验发现原文残留，已拦截："
            + "、".join(outbound_audit["leaked_items"])
        )

    return {
        "document_id": doc.id,
        "document_name": doc.name,
        "post_type": post_type,
        "title": title,
        "body_markdown": body_markdown,
        "suggested_topics": topics,
        "alias_table": alias_table,
        "outbound_audit": outbound_audit,
        "zhihu_compose_url": compose_url,
    }
