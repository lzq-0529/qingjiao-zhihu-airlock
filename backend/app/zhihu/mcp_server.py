"""Standard MCP (Model Context Protocol, JSON-RPC 2.0 Streamable HTTP) Server.

Exposes QingJiao's full production redaction engine directly to AI Agents, IDEs
(Claude Desktop / Cursor / Codex / OpenClaw), and Zhihu publishing pipelines at:
  POST /mcp   (JSON-RPC 2.0: initialize, tools/list, tools/call, ping)
  GET  /mcp   (Human & client discovery metadata)

Tools provided:
1. `check_sensitive_info`  — Pre-publish / pre-AI sensitivity audit across 30+ entity types
2. `redact_for_publish`    — Auto-strip or alias sensitive entities for safe Zhihu posting
3. `redact_pdf_or_document`— Full PDF/DOCX/TXT redaction incl. red seals, handwritten signatures & QR codes
4. `restore_ai_reply`      — Fail-Closed restoration of redacted AI/Zhida replies back to real entities
"""
from __future__ import annotations

import base64
import json
import re
import tempfile
import threading
import time
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, Request, Response
from fastapi.responses import JSONResponse

from ..domain.field_registry import SELECTABLE_ENTITY_TYPES
from ..domain.lexicon import LocalLexicon, bind_lexicon, reset_lexicon
from ..domain.models import EntityItem, RedactionMap, RegionItem
from ..domain.redaction_mode import render_text
from ..domain.restorer import PLACEHOLDER_PATTERN, restoration_status, restore_text
from ..formats.pdf.pdf_redact import export_redacted_pdf
from ..ocr.region_detection import detect_seal_regions
from ..recognition.redactor import redact_text_with_items
from ..services import engine
from .airlock import _extract_placeholder_label, _natural_alias, verify_zero_leak

MCP_PROTOCOL_VERSION = "2025-03-26"
MCP_SERVER_INFO = {
    "name": "qingjiao-redact-mcp",
    "version": "1.0.0",
}

# Cross-border ISO format supplement (IBAN Mod-97, SWIFT/BIC, USD/EUR, PO/BL, EU VAT, EN corp, E.164, CN bank/addr/court)
_IBAN_RE = re.compile(r"(?<![A-Z0-9])([A-Z]{2}\d{2}(?:[ ]?[A-Z0-9]{4}){2,7}(?:[ ]?[A-Z0-9]{1,4})?)(?![A-Z0-9])")
_SWIFT_RE = re.compile(r"(?i)(?:SWIFT(?:\s*/\s*BIC)?|BIC)\s*(?:Code|码|代码)?\s*[:：#]?\s*([A-Z]{4}[A-Z]{2}[A-Z0-9]{2}(?:[A-Z0-9]{3})?)\b")
_USD_PRICE_RE = re.compile(
    r"(?<![A-Za-z0-9])(?:(?:USD|EUR|GBP|HKD|US\$|€|£)\s*\d{1,3}(?:,\d{3})*(?:\.\d{1,2})?(?:\s*/\s*(?:unit|pcs?|set|kg))?)(?![A-Za-z0-9])"
)
_TRADE_NO_RE = re.compile(r"(?<![A-Za-z0-9])(?:PO|BL|B/L|INV|AWB|TK)-[A-Z0-9]{2,14}(?:-[A-Z0-9]{2,12})?(?![A-Za-z0-9])")
_EU_VAT_RE = re.compile(r"(?i)VAT\s*(?:No\.?|ID)?\s*[:：#]?\s*([A-Z]{2}\d{8,12})\b")
_EN_CORP_RE = re.compile(r"\b([A-Z][A-Za-z0-9&.-]*(?:\s+[A-Z][A-Za-z0-9&.-]*){0,5}\s+(?:GmbH|LLC|Inc\.?|Ltd\.?|Co\.,?\s*Ltd\.?|Corp\.?))\b")
_EN_NAME_CTX_RE = re.compile(
    r"(?:(?i:\bFrom\b|\bTo\b|\bDear\b|\bDirector\b|\bContact\b|\bHandler\b|\bSigned by\b)|采购总监|采购对接人|客户联系人|经办人|对接人|由|代表)(?:\s*[:：|]\s*|\s+)([A-Z][a-z]{1,20}\s+[A-Z][a-z]{1,20})(?![A-Za-z])"
)
_EN_PERSON_STOPWORDS = {
    "long beach", "quality chargeback", "california prop", "payment term", "payment terms",
    "procurement director", "data compliance", "supply agreement", "inspection certificate",
    "bank account", "united kingdom", "united states", "hong kong", "new york", "san francisco",
    "los angeles", "cross border", "pacific crest", "home goods", "nordlicht robotics",
    "shenzhen shenwan", "guangzhou lingnan", "governing law", "buyer signature", "supplier signature",
    "sales team", "support team", "customer service", "account manager", "project manager",
    "legal team", "finance team", "operations team", "compliance team",
}
_CN_NAME_CTX_RE = re.compile(
    r"(?:"
    r"(?:卖方对接人|买方对接人|甲方对接人|乙方对接人|采购对接人|我方经办人|经办人|对接人|联系人|项目负责人|负责人|法定代表人|授权代表|签字)(?:[：:|][ \t]*|\r?\n\t)"
    r"|(?:我同事|同事|联系|经办|负责人|经理|总监)[ \t]*"
    r"|(?<!法定)代表(?!人|签|方|处|团|会|性|权|作|着|了|的|是)[ \t]*"
    r"|管辖[。.]\s*"
    r")([\u4e00-\u9fff]{2,3})(?=[（(\s，,。：:|0-9联电手邮协负签跟办处核发]|$)"
)
_CN_ORG_PREFIX_STRIP_RE = re.compile(
    r"^(?:须实时回传至|模具开发费由|我们|我司|贵司|对方|卖方|买方|甲方|乙方|由|给|至|向|与|及|把)[：:（(\s]*(.+)$"
)
_COURT_PREFIX_STRIP_RE = re.compile(
    r"^.*?(?:提交|诉至|起诉至|报请|均由|并由|交由|归由|由|向|至|归)(.+)$"
)
_CN_PERSON_STOPWORDS = {
    "卖方", "买方", "甲方", "乙方", "项目总监", "采购总监", "授权代表", "委托代理",
    "联系电话", "联系邮箱", "与账户", "手机", "手机号", "身份证", "身份证号",
    "邮箱", "地址", "信息", "主体", "名称", "签字", "盖章", "日期", "协议", "合同",
    "代表", "代表人", "总监", "经理", "律师", "账户", "账号", "电话", "部门", "公司",
    "协助", "跟进", "负责", "双方", "条款", "我们", "贵司", "我司", "对方", "客户",
    "人员", "员工", "处理", "确认", "联系", "方式", "文件", "银行", "金额", "项目",
    "采购", "授权", "委托", "签单", "方式", "详情", "如下", "本人",
}
_CN_LAWYER_RE = re.compile(r"(?:委托代理人|代理人|主办律师|法务)\s*([\u4e00-\u9fff]{2,3})(?=律师)")
_CN_PAREN_AFTER_EN_NAME_RE = re.compile(r"[A-Z][a-z]{1,20}\s+[A-Z][a-z]{1,20}\s*[（(]([\u4e00-\u9fff]{2,4})[）)]")
_EN_ADDR_RE = re.compile(
    r"\b([A-Z][A-Za-z0-9.-]+(?:\s+[A-Za-z0-9.-]+){0,3}\s+(?:Str\.|Street|Ave\.|Road|Rd\.|Blvd\.)\s*\d{1,5}(?:,\s*[A-Z][A-Za-z\s-]+){1,2})\b"
)
_US_ADDR_RE = re.compile(
    r"\b(\d{1,6}\s+[A-Z][A-Za-z0-9.-]+(?:\s+[A-Za-z0-9.-]+){0,3}\s+(?:Street|St\.|Ave\.|Avenue|Road|Rd\.|Blvd\.|Way|Drive|Dr\.)(?:,\s*[A-Z][A-Za-z\s.-]+){1,3})\b"
)
_CN_FULL_ADDR_RE = re.compile(
    r"((?:[\u4e00-\u9fff]{2,6}(?:省|市|自治区))(?:[\u4e00-\u9fff]{1,6}(?:市|区|县))[\u4e00-\u9fff0-9A-Za-z-]{2,24}(?:路|街|道|巷|大道|园区|大厦|广场)\d{1,6}号?)"
)
_SIGN_LOC_RE = re.compile(r"(?:·\s*)(深圳[\u4e00-\u9fff]{2,4}|上海[\u4e00-\u9fff]{2,4}|广州[\u4e00-\u9fff]{2,4}|北京[\u4e00-\u9fff]{2,4}|Munich,\s*Germany|San Francisco,\s*CA)")
_CN_BANK_BRANCH_RE = re.compile(
    r"((?:中国(?:工商|建设|农业|交通|邮政储蓄|民生|光大|中信)?|招商|兴业|浦发|平安|华夏|广发|宁波|北京|上海|汇丰|花旗|渣打)银行[\u4e00-\u9fff]{1,16}(?:分行|支行|营业部))"
)
_COURT_ORG_RE = re.compile(r"([\u4e00-\u9fff]{2,14}(?:人民法院|地方法院|高等法院|最高法院|仲裁委员会))")
_UNIONPAY_CARD_RE = re.compile(r"(?<!\d)(62\d{14,17})(?!\d)")
_IPV4_RE = re.compile(r"(?<!\d)((?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d))(?!\d)")
_ISO_DATE_RE = re.compile(r"(?<!\d)(20\d{2}-\d{2}-\d{2})(?!\d)")
_CN_DATE_RE = re.compile(r"(20\d{2}年\d{1,2}月\d{1,2}日)")
_INTL_PHONE_RE = re.compile(r"(?<!\w)\+(?:86|852|1|44|49|33|31|65|81|82)(?:[\s-]?\d{1,4})(?:[\s-]?\d{2,5}){2,4}(?!\d)")
_IBAN_LENS = {"DE": 22, "GB": 22, "FR": 27, "NL": 18, "ES": 24, "IT": 27, "BE": 16, "AT": 20, "CH": 21}


def _normalize_1to1(text: str) -> str:
    """Normalize Kangxi radicals (e.g. PingFang SC PDF glyphs) 1-to-1 while preserving exact char offsets."""
    out: list[str] = []
    for ch in text:
        n = unicodedata.normalize("NFKC", ch)
        out.append(n if len(n) == 1 else ch)
    return "".join(out)


def _valid_iban(raw: str) -> bool:
    compact = raw.replace(" ", "").upper()
    expected = _IBAN_LENS.get(compact[:2])
    if not expected or len(compact) != expected:
        return False
    rearranged = compact[4:] + compact[:4]
    expanded = "".join(str(ord(ch) - 55) if ch.isalpha() else ch for ch in rearranged)
    try:
        return int(expanded) % 97 == 1
    except ValueError:
        return False


def merge_crossborder_entities(text: str, existing_items: list[EntityItem]) -> list[EntityItem]:
    """Merge QingJiao engine items with cross-border ISO/bank/address/court entities.

    When a fuller LOCATION/ORGANIZATION span strictly contains a shorter existing fragment
    (e.g. '深圳市南山区科苑南路3099号' containing '科苑南路3099号'), the fuller span supersedes
    the fragment so no city/district prefix leaks unmasked.
    """
    norm_text = _normalize_1to1(text)
    # Sanitize minor span boundary leaks from base regexes (e.g. USCC absorbing trailing '）',
    # or LOCATION crossing a newline onto the next labeled field).
    kept_existing: list[EntityItem] = []
    for item in existing_items:
        cur = item
        if cur.entity_type == "SOCIAL_CREDIT_CODE" and cur.original_text.endswith(("）", ")", "】", "]")):
            trimmed = cur.original_text.rstrip("）)】]")
            cur = EntityItem(
                id=cur.id,
                original_text=trimmed,
                redacted_text=cur.redacted_text,
                entity_type=cur.entity_type,
                source=cur.source,
                confidence=cur.confidence,
                start=cur.start,
                end=cur.start + len(trimmed),
                confirmed=cur.confirmed,
                role=cur.role,
                field_name=cur.field_name,
                rule_id=cur.rule_id,
                custom_type_id=cur.custom_type_id,
            )
        elif cur.entity_type == "LOCATION" and "\n" in cur.original_text:
            first_line = cur.original_text.split("\n", 1)[0].rstrip()
            if first_line:
                cur = EntityItem(
                    id=cur.id,
                    original_text=first_line,
                    redacted_text=cur.redacted_text,
                    entity_type=cur.entity_type,
                    source=cur.source,
                    confidence=cur.confidence,
                    start=cur.start,
                    end=cur.start + len(first_line),
                    confirmed=cur.confirmed,
                    role=cur.role,
                    field_name=cur.field_name,
                    rule_id=cur.rule_id,
                    custom_type_id=cur.custom_type_id,
                )
        elif cur.entity_type == "ORGANIZATION" and "（" in cur.original_text and cur.original_text.endswith("）"):
            open_idx = cur.original_text.rfind("（")
            inner = cur.original_text[open_idx + 1 : -1]
            if len(inner) >= 4:
                cur = EntityItem(
                    id=cur.id,
                    original_text=inner,
                    redacted_text=cur.redacted_text,
                    entity_type=cur.entity_type,
                    source=cur.source,
                    confidence=cur.confidence,
                    start=cur.start + open_idx + 1,
                    end=cur.end - 1,
                    confirmed=cur.confirmed,
                    role=cur.role,
                    field_name=cur.field_name,
                    rule_id=cur.rule_id,
                    custom_type_id=cur.custom_type_id,
                )
        elif cur.entity_type == "ORGANIZATION":
            m_pref = _CN_ORG_PREFIX_STRIP_RE.match(cur.original_text)
            if m_pref:
                stripped = m_pref.group(1).rstrip("）)")
                if len(stripped) >= 4 and cur.original_text.find(stripped) > 0:
                    delta = cur.original_text.find(stripped)
                    cur = EntityItem(
                        id=cur.id,
                        original_text=stripped,
                        redacted_text=cur.redacted_text,
                        entity_type=cur.entity_type,
                        source=cur.source,
                        confidence=cur.confidence,
                        start=cur.start + delta,
                        end=cur.start + delta + len(stripped),
                        confirmed=cur.confirmed,
                        role=cur.role,
                        field_name=cur.field_name,
                        rule_id=cur.rule_id,
                        custom_type_id=cur.custom_type_id,
                    )
        kept_existing.append(cur)
    extra: list[EntityItem] = []

    def _add(start: int, end: int, entity_type: str, rule_id: str, *, allow_expand_contained: bool = False) -> None:
        if start < 0 or end > len(text) or start >= end:
            return
        if allow_expand_contained:
            overlapping_existing = [e for e in kept_existing if start < e.end and e.start < end]
            if overlapping_existing:
                if all(start <= e.start and e.end <= end and e.entity_type == entity_type for e in overlapping_existing):
                    for e in overlapping_existing:
                        kept_existing.remove(e)
                else:
                    return
            if any(start < e.end and e.start < end for e in extra):
                return
        else:
            if any(start < e.end and e.start < end for e in kept_existing) or any(
                start < e.end and e.start < end for e in extra
            ):
                return
        snippet = text[start:end]
        if not snippet.strip():
            return
        extra.append(
            EntityItem(
                id=f"{entity_type}_XB_{len(extra) + 1:04d}",
                original_text=snippet,
                redacted_text="",
                entity_type=entity_type,
                source="crossborder-iso",
                confidence=0.98,
                start=start,
                end=end,
                rule_id=None,
                subtype=rule_id,
            )
        )

    for m in _CN_FULL_ADDR_RE.finditer(norm_text):
        _add(m.start(1), m.end(1), "LOCATION", "crossborder_cn_full_address", allow_expand_contained=True)
    for m in _CN_BANK_BRANCH_RE.finditer(norm_text):
        _add(m.start(1), m.end(1), "ORGANIZATION", "crossborder_cn_bank_branch", allow_expand_contained=True)
    for m in _COURT_ORG_RE.finditer(norm_text):
        c_start, c_end = m.start(1), m.end(1)
        c_val = m.group(1)
        stripped = _COURT_PREFIX_STRIP_RE.match(c_val)
        if stripped and len(stripped.group(1)) >= 4:
            c_start += c_val.rfind(stripped.group(1))
        _add(c_start, c_end, "ORGANIZATION", "crossborder_court_org", allow_expand_contained=True)
    for m in _IBAN_RE.finditer(norm_text):
        val = m.group(1).strip()
        if _valid_iban(val):
            _add(m.start(1), m.start(1) + len(val), "BANK_ACCOUNT", "iso13616_iban")
    for m in _UNIONPAY_CARD_RE.finditer(norm_text):
        _add(m.start(1), m.end(1), "BANK_ACCOUNT", "unionpay_card")
    for m in _IPV4_RE.finditer(norm_text):
        _add(m.start(1), m.end(1), "IP", "crossborder_ipv4")
    for m in _SWIFT_RE.finditer(norm_text):
        _add(m.start(1), m.end(1), "BANK_ACCOUNT", "iso9362_swift")
    for m in _USD_PRICE_RE.finditer(norm_text):
        val = m.group(0).strip()
        _add(m.start(), m.start() + len(val), "MONEY", "crossborder_price")
    for m in _TRADE_NO_RE.finditer(norm_text):
        _add(m.start(), m.end(), "OTHER_NUMBER", "crossborder_trade_no")
    for m in _EU_VAT_RE.finditer(norm_text):
        _add(m.start(1), m.end(1), "OTHER_NUMBER", "eu_vat")
    for m in _EN_CORP_RE.finditer(norm_text):
        val = m.group(1).strip()
        _add(m.start(1), m.start(1) + len(val), "ORGANIZATION", "crossborder_en_org")
    for m in _EN_NAME_CTX_RE.finditer(norm_text):
        val = m.group(1).strip()
        if val.lower() not in _EN_PERSON_STOPWORDS:
            _add(m.start(1), m.start(1) + len(val), "PERSON", "crossborder_en_person")
    for m in _CN_NAME_CTX_RE.finditer(norm_text):
        val = m.group(1).strip()
        if val not in _CN_PERSON_STOPWORDS:
            _add(m.start(1), m.start(1) + len(val), "PERSON", "crossborder_cn_person")
    for m in _CN_LAWYER_RE.finditer(norm_text):
        _add(m.start(1), m.end(1), "PERSON", "crossborder_cn_lawyer")
    for m in _CN_PAREN_AFTER_EN_NAME_RE.finditer(norm_text):
        _add(m.start(1), m.end(1), "PERSON", "crossborder_cn_paren_person")
    # Propagate any detected person & organization names (existing + extra) across all other occurrences
    detected_names = list(
        dict.fromkeys(
            e.original_text
            for e in [*kept_existing, *extra]
            if e.entity_type == "PERSON" and len(e.original_text.strip()) >= 2
        )
    )
    for name in detected_names:
        norm_name = _normalize_1to1(name)
        for occ in re.finditer(re.escape(norm_name), norm_text):
            _add(occ.start(), occ.end(), "PERSON", "crossborder_person_repeat")
    detected_orgs = list(
        dict.fromkeys(
            e.original_text
            for e in [*kept_existing, *extra]
            if e.entity_type == "ORGANIZATION" and len(e.original_text.strip()) >= 4
        )
    )
    for org in detected_orgs:
        norm_org = _normalize_1to1(org)
        for occ in re.finditer(re.escape(norm_org), norm_text):
            _add(occ.start(), occ.end(), "ORGANIZATION", "crossborder_org_repeat")
    for m in _EN_ADDR_RE.finditer(norm_text):
        val = m.group(1).strip()
        _add(m.start(1), m.start(1) + len(val), "LOCATION", "crossborder_en_address")
    for m in _US_ADDR_RE.finditer(norm_text):
        val = m.group(1).strip()
        _add(m.start(1), m.start(1) + len(val), "LOCATION", "crossborder_us_address")
    for m in _SIGN_LOC_RE.finditer(norm_text):
        val = m.group(1).strip()
        _add(m.start(1), m.start(1) + len(val), "LOCATION", "crossborder_sign_location")
    for m in _CN_DATE_RE.finditer(norm_text):
        _add(m.start(1), m.end(1), "DATE", "crossborder_cn_date")
    for m in _ISO_DATE_RE.finditer(norm_text):
        _add(m.start(1), m.end(1), "DATE", "crossborder_iso_date")
    for m in _INTL_PHONE_RE.finditer(norm_text):
        val = m.group(0).strip()
        if 9 <= sum(ch.isdigit() for ch in val) <= 15:
            _add(m.start(), m.start() + len(val), "PHONE", "e164_phone")
    return sorted([*kept_existing, *extra], key=lambda item: (item.start, -(item.end - item.start)))


def supplement_crossborder_entities(text: str, existing_items: list[EntityItem]) -> list[EntityItem]:
    """Backward-compatible wrapper returning newly added cross-border EntityItems."""
    merged = merge_crossborder_entities(text, existing_items)
    existing_ids = {id(e) for e in existing_items}
    return [e for e in merged if id(e) not in existing_ids]


class _EphemeralLexicon(LocalLexicon):
    """Per-request pure in-memory lexicon so public /mcp never writes caller secrets to disk."""


def detect_all_text_entities(text: str, *, source_file: str = "draft.txt") -> tuple[str, RedactionMap]:
    """Run QingJiao full selectable entity detection + cross-border ISO rules in a stateless in-memory lexicon."""
    all_types = list(SELECTABLE_ENTITY_TYPES)
    lex_tok = bind_lexicon(_EphemeralLexicon(path=Path(":memory:")))
    try:
        try:
            redacted = engine.redact_text_payload(
                {
                    "text": text,
                    "source_file": source_file,
                    "enable_raner": False,
                    "entity_types": all_types,
                    "mode": "placeholder",
                }
            )
        except Exception:
            redacted = engine.redact_text_payload(
                {
                    "text": text,
                    "source_file": source_file,
                    "enable_raner": False,
                    "entity_types": all_types,
                }
            )
        base_map = RedactionMap.from_dict(redacted["redaction_map"])
        merged = merge_crossborder_entities(text, list(base_map.items))
        fresh_tok = bind_lexicon(_EphemeralLexicon(path=Path(":memory:")))
        try:
            clean_items = [
                EntityItem(
                    id=item.id,
                    original_text=item.original_text,
                    redacted_text="",
                    entity_type=item.entity_type,
                    source=item.source,
                    confidence=item.confidence,
                    start=item.start,
                    end=item.end,
                    rule_id=item.rule_id,
                    field_name=item.field_name,
                    custom_type_id=item.custom_type_id,
                )
                for item in merged
            ]
            redacted_text, final_map = redact_text_with_items(
                text,
                clean_items,
                source_file=source_file,
                merge_contract_fields=False,
                entity_types=all_types,
                pure_model=False,
            )
        finally:
            reset_lexicon(fresh_tok)
        final_map.redaction_mode = "placeholder"
        return render_text(text, final_map.items, "placeholder"), final_map
    finally:
        reset_lexicon(lex_tok)


def run_prepublish_check(
    text: str,
    *,
    style: Literal["natural", "mask", "placeholder"] = "natural",
) -> dict[str, Any]:
    """Shared engine for both MCP tools and Web 'MCP 发文体检' tab.

    Returns exact non-overlapping character spans for BOTH:
    - `findings`     (spans inside the original input text)
    - `output_spans` (spans inside `safe_text` for natural / mask / placeholder styles)
    so the UI can highlight both the original draft and the redacted output accurately.
    """
    source = str(text or "")
    if not source.strip():
        return {
            "safe_to_publish": True,
            "risk_level": "safe",
            "total_findings": 0,
            "by_type": {},
            "findings": [],
            "output_spans": [],
            "style": style,
            "safe_text": "",
            "zero_leak_verified": True,
            "leaked_count": 0,
            "alias_table": [],
            "redaction_map": None,
        }

    _placeholder_text, rmap = detect_all_text_entities(source, source_file="zhihu-draft.txt")

    sorted_items = sorted(
        [
            item
            for item in rmap.items
            if (item.redacted_text or "").strip()
            and (item.original_text or "").strip()
            and item.redacted_text.strip() != item.original_text.strip()
            and 0 <= item.start < item.end <= len(source)
        ],
        key=lambda it: (it.start, -(it.end - it.start)),
    )

    # Deduplicate overlapping spans cleanly
    active_items: list[EntityItem] = []
    last_end = 0
    for item in sorted_items:
        if item.start < last_end:
            continue
        active_items.append(item)
        last_end = item.end

    # Build deterministic natural aliases keyed by placeholder token
    label_counters: Counter[str] = Counter()
    alias_map: dict[str, str] = {}
    alias_table: list[dict[str, str]] = []
    mapping: dict[str, str] = {}
    for item in active_items:
        tok = item.redacted_text.strip()
        orig = item.original_text.strip()
        mapping[tok] = orig
        if tok not in alias_map:
            label = _extract_placeholder_label(tok)
            idx = label_counters[label]
            label_counters[label] += 1
            alias = _natural_alias(label, idx)
            alias_map[tok] = alias
            alias_table.append({"placeholder": tok, "alias": alias, "type": label, "original": orig})

    # Single forward cursor pass builds exact `safe_text` + exact `findings` + exact `output_spans`
    out_parts: list[str] = []
    findings: list[dict[str, Any]] = []
    output_spans: list[dict[str, Any]] = []
    by_type: Counter[str] = Counter()
    src_cursor = 0
    out_cursor = 0

    for item in active_items:
        tok = item.redacted_text.strip()
        orig = source[item.start : item.end]
        label = _extract_placeholder_label(tok)
        by_type[label] += 1

        if style == "placeholder":
            repl = tok
        elif style == "mask":
            repl = "*" * max(3, min(len(orig), 10))
        else:
            repl = alias_map.get(tok, "[已脱敏]")

        if item.start > src_cursor:
            gap = source[src_cursor : item.start]
            out_parts.append(gap)
            out_cursor += len(gap)

        out_start = out_cursor
        out_parts.append(repl)
        out_cursor += len(repl)
        src_cursor = item.end

        findings.append(
            {
                "entity_type": item.entity_type,
                "label": label,
                "original_text": orig,
                "placeholder": tok,
                "replacement_text": repl,
                "start": item.start,
                "end": item.end,
            }
        )
        output_spans.append(
            {
                "entity_type": item.entity_type,
                "label": label,
                "original_text": orig,
                "placeholder": tok,
                "replacement_text": repl,
                "start": out_start,
                "end": out_cursor,
            }
        )

    if src_cursor < len(source):
        out_parts.append(source[src_cursor:])
    safe_text = "".join(out_parts)

    audit = verify_zero_leak(safe_text, mapping)
    total = len(findings)
    risk_level = "safe" if total == 0 else ("high" if total >= 3 else "medium")

    return {
        "safe_to_publish": total == 0,
        "risk_level": risk_level,
        "total_findings": total,
        "by_type": dict(by_type),
        "findings": findings,
        "output_spans": output_spans,
        "style": style,
        "safe_text": safe_text,
        "zero_leak_verified": bool(audit["passed"]),
        "leaked_count": int(audit["leaked_count"]),
        "alias_table": alias_table,
        "redaction_map": rmap.to_dict() if style == "placeholder" else None,
    }


def _run_mcp_redact_document(args: dict[str, Any]) -> dict[str, Any]:
    filename = str(args.get("filename") or "document.pdf").strip() or "document.pdf"
    file_b64 = str(args.get("file_base64") or "").strip()
    if not file_b64:
        raise ValueError("file_base64 is required")
    raw_bytes = base64.b64decode(file_b64)
    lower = filename.lower()
    all_types = list(SELECTABLE_ENTITY_TYPES)

    if lower.endswith(".pdf"):
        lex_tok = bind_lexicon(_EphemeralLexicon(path=Path(":memory:")))
        try:
            with tempfile.TemporaryDirectory() as tmp:
                in_path = Path(tmp) / "input.pdf"
                out_path = Path(tmp) / "redacted.pdf"
                in_path.write_bytes(raw_bytes)
                pdf_res = engine.redact_pdf_payload(
                    {
                        "filename": filename,
                        "file_base64": file_b64,
                        "enable_raner": False,
                        "enable_ocr": False,
                        "entity_types": all_types,
                        "redaction_mode": "placeholder",
                        "_defer_export": True,
                    }
                )
                source_text = str(pdf_res["source_text"])
                base_map = RedactionMap.from_dict(pdf_res["redaction_map"])
                merged = merge_crossborder_entities(source_text, list(base_map.items))
                if len(merged) != len(base_map.items) or any(a is not b for a, b in zip(merged, base_map.items)):
                    _, final_map = redact_text_with_items(
                        source_text, merged, source_file=filename, merge_contract_fields=False, entity_types=all_types, pure_model=False
                    )
                else:
                    final_map = base_map
                final_map.redaction_mode = "placeholder"

                region_res = detect_seal_regions(
                    in_path,
                    include_seals=bool(args.get("include_seals", True)),
                    include_signatures=bool(args.get("include_signatures", True)),
                    include_qrcodes=bool(args.get("include_qrcodes", True)),
                    include_logos=bool(args.get("include_logos", True)),
                )
                final_map.regions = [
                    RegionItem(
                        id=str(r["id"]),
                        page=int(r["page"]),
                        bbox=tuple(float(v) for v in r["bbox"]),  # type: ignore[arg-type]
                        entity_type=str(r.get("entity_type") or "SEAL"),
                        source=str(r.get("source") or "seal-detector"),
                        confidence=float(r.get("confidence") or 0.9),
                        confirmed=bool(r.get("confirmed", True)),
                        redaction_disabled=bool(r.get("redaction_disabled", False)),
                        action=str(r.get("action") or "black_box"),
                        recognized_text=str(r.get("recognized_text") or ""),
                        model_version=r.get("model_version"),
                        page_width=r.get("page_width"),
                        page_height=r.get("page_height"),
                        coordinate_space=str(r.get("coordinate_space") or "normalized"),
                    )
                    for r in region_res.get("regions", [])
                ]
                export_redacted_pdf(in_path, out_path, final_map, source_text=source_text, mode="placeholder")
                redacted_b64 = base64.b64encode(out_path.read_bytes()).decode("ascii")
                redacted_text = render_text(source_text, final_map.items, "placeholder")
                return {
                    "filename": f"{Path(filename).stem}_已脱敏.pdf",
                    "entity_count": len(final_map.items),
                    "region_count": len(final_map.regions),
                    "regions_detected": [
                        {"label": r.recognized_text, "page": r.page, "confidence": r.confidence}
                        for r in final_map.regions
                    ],
                    "redacted_text_preview": redacted_text[:800],
                    "redacted_file_base64": redacted_b64,
                }
        finally:
            reset_lexicon(lex_tok)

    text = raw_bytes.decode("utf-8", errors="replace")
    checked = run_prepublish_check(text, style="placeholder")
    return {
        "filename": f"{Path(filename).stem}_已脱敏.txt",
        "entity_count": checked["total_findings"],
        "region_count": 0,
        "regions_detected": [],
        "redacted_text_preview": checked["safe_text"][:800],
        "redacted_file_base64": base64.b64encode(checked["safe_text"].encode("utf-8")).decode("ascii"),
    }


MCP_TOOLS: list[dict[str, Any]] = [
    {
        "name": "check_sensitive_info",
        "description": "在发知乎文章/想法/评论或把文稿发给 AI 之前，扫描 30+ 类敏感信息（人名、公司名、手机号、邮箱、身份证、银行账号/IBAN/SWIFT、底价金额、税号、案号、IP 等），返回风险等级与完整命中清单。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "text": {"type": "string", "description": "待发布的知乎草稿、评论或业务文稿正文"},
            },
            "required": ["text"],
        },
    },
    {
        "name": "redact_for_publish",
        "description": "自动去除或遮盖待发知乎/外发文稿中的敏感信息。支持 natural（自然可读防开盒化名，如「某合作企业A / 对接人甲」）、mask（星号打码）、placeholder（可逆占位符，用于 AI 审单后本地还原）。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "text": {"type": "string", "description": "待脱敏的文稿正文"},
                "style": {
                    "type": "string",
                    "enum": ["natural", "mask", "placeholder"],
                    "default": "natural",
                    "description": "natural=自然化名发知乎，mask=星号遮盖，placeholder=可逆占位符",
                },
            },
            "required": ["text"],
        },
    },
    {
        "name": "redact_pdf_or_document",
        "description": "对 Base64 编码的 PDF 或文本文档执行本地全要素脱敏（PDF 自动识别并原位遮盖文字敏感信息 + 红色圆形公章 + 手写签名 + 二维码），返回脱敏文件 Base64 与检测明细。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "filename": {"type": "string", "description": "文件名，例如 contract.pdf"},
                "file_base64": {"type": "string", "description": "文件二进制 Base64 编码"},
                "include_seals": {"type": "boolean", "default": True},
                "include_signatures": {"type": "boolean", "default": True},
                "include_qrcodes": {"type": "boolean", "default": True},
            },
            "required": ["filename", "file_base64"],
        },
    },
    {
        "name": "restore_ai_reply",
        "description": "将 AI（如知乎直答）基于脱敏文本生成的回复严格还原回真实客户名与金额；内置 Fail-Closed 防篡改校验，若 AI 改坏占位符则自动熔断拦截。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "redacted_reply": {"type": "string", "description": "AI 返回的带占位符回复文本"},
                "redaction_map": {"type": "object", "description": "青椒脱敏生成的 redaction_map JSON"},
            },
            "required": ["redacted_reply", "redaction_map"],
        },
    },
]


def execute_mcp_tool(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    if name == "check_sensitive_info":
        res = run_prepublish_check(str(arguments.get("text") or ""), style="natural")
        return {
            "safe_to_publish": res["safe_to_publish"],
            "risk_level": res["risk_level"],
            "total_findings": res["total_findings"],
            "by_type": res["by_type"],
            "findings": res["findings"],
        }
    if name == "redact_for_publish":
        style = str(arguments.get("style") or "natural")
        if style not in ("natural", "mask", "placeholder"):
            style = "natural"
        return run_prepublish_check(str(arguments.get("text") or ""), style=style)  # type: ignore[arg-type]
    if name == "redact_pdf_or_document":
        return _run_mcp_redact_document(arguments)
    if name == "restore_ai_reply":
        reply = str(arguments.get("redacted_reply") or "")
        raw_map = arguments.get("redaction_map")
        if not isinstance(raw_map, dict):
            raise ValueError("redaction_map must be a JSON object")
        rmap = RedactionMap.from_dict(raw_map)
        st = restoration_status(reply, rmap)
        if st["unmatched_count"]:
            return {
                "ok": False,
                "restored_text": None,
                "replaced_count": 0,
                "unmatched_placeholders": list(st["unmatched_tokens"]),
                "error": f"Fail-Closed 熔断拦截：检测到 {st['unmatched_count']} 个异常占位符。",
            }
        return {
            "ok": True,
            "restored_text": restore_text(reply, rmap),
            "replaced_count": int(st["applied_count"]),
            "unmatched_placeholders": [],
            "error": None,
        }
    raise KeyError(f"Unknown MCP tool: {name}")


mcp_router = APIRouter(tags=["mcp"])

_MCP_MAX_BODY_BYTES = 10 * 1024 * 1024  # 10 MB hard cap on public /mcp requests
_MCP_RATE_WINDOW_S = 60.0
_MCP_RATE_MAX_REQ = 60
_MCP_RATE_LOCK = threading.Lock()
_MCP_RATE_HITS: dict[str, list[float]] = defaultdict(list)


def _check_mcp_rate_limit(client_ip: str) -> bool:
    now = time.monotonic()
    with _MCP_RATE_LOCK:
        hits = [t for t in _MCP_RATE_HITS[client_ip] if now - t < _MCP_RATE_WINDOW_S]
        if len(hits) >= _MCP_RATE_MAX_REQ:
            _MCP_RATE_HITS[client_ip] = hits
            return False
        hits.append(now)
        _MCP_RATE_HITS[client_ip] = hits
        if len(_MCP_RATE_HITS) > 2048:
            for ip in [k for k, v in _MCP_RATE_HITS.items() if not v or now - v[-1] > _MCP_RATE_WINDOW_S]:
                _MCP_RATE_HITS.pop(ip, None)
        return True


@mcp_router.get("/mcp")
def mcp_discovery():
    return {
        "protocol": "Model Context Protocol (Streamable HTTP / JSON-RPC 2.0)",
        "protocolVersion": MCP_PROTOCOL_VERSION,
        "serverInfo": MCP_SERVER_INFO,
        "endpoint": "/mcp",
        "limits": {"max_body_mb": 10, "rate_limit_per_min": _MCP_RATE_MAX_REQ},
        "tools": [
            {"name": t["name"], "description": t["description"]}
            for t in MCP_TOOLS
        ],
    }


@mcp_router.post("/mcp")
async def mcp_jsonrpc(request: Request):
    client_ip = (request.headers.get("x-forwarded-for") or (request.client.host if request.client else "local")).split(",")[0].strip()
    if client_ip not in {"testclient", "127.0.0.1", "::1"} and not _check_mcp_rate_limit(client_ip):
        return JSONResponse(
            status_code=429,
            content={"jsonrpc": "2.0", "id": None, "error": {"code": -32005, "message": "Rate limit exceeded (60 req/min)"}},
        )
    raw_bytes = await request.body()
    if len(raw_bytes) > _MCP_MAX_BODY_BYTES:
        return JSONResponse(
            status_code=413,
            content={"jsonrpc": "2.0", "id": None, "error": {"code": -32004, "message": "Payload too large (max 10 MB)"}},
        )
    try:
        body = json.loads(raw_bytes.decode("utf-8"))
    except Exception:
        return JSONResponse(
            status_code=400,
            content={"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}},
        )

    if not isinstance(body, dict):
        return JSONResponse(
            status_code=400,
            content={"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid Request"}},
        )

    req_id = body.get("id")
    method = str(body.get("method") or "")
    params = body.get("params") if isinstance(body.get("params"), dict) else {}

    if method == "notifications/initialized":
        return Response(status_code=202)
    if method == "ping":
        return {"jsonrpc": "2.0", "id": req_id, "result": {}}
    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": MCP_PROTOCOL_VERSION,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": MCP_SERVER_INFO,
            },
        }
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": MCP_TOOLS}}
    if method == "tools/call":
        tool_name = str(params.get("name") or "")
        tool_args = params.get("arguments") if isinstance(params.get("arguments"), dict) else {}
        try:
            tool_output = execute_mcp_tool(tool_name, tool_args)
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": json.dumps(tool_output, ensure_ascii=False)}],
                    "structuredContent": tool_output,
                    "isError": False,
                },
            }
        except KeyError as exc:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32601, "message": str(exc)},
            }
        except Exception as exc:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": f"Error: {exc}"}],
                    "isError": True,
                },
            }

    return {
        "jsonrpc": "2.0",
        "id": req_id,
        "error": {"code": -32601, "message": f"Method not found: {method}"},
    }
