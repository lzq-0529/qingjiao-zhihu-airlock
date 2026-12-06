"""Subtypes of the structured fields (docs/structured-fields-regex-design.md section 3).

Users pick types and may switch individual subtypes off (单价, 服务热线 …). A switched-off subtype
travels inside the entity-type list as "-<TYPE>.<subtype>", so every path that already carries
the list (text, Office, PDF, recognition snapshots) carries the choice; type filters simply never
match such a token. Every subtype is on by default, so masking stays as it was until the user
narrows it. Placeholders keep the type label; the subtype goes into EntityItem.subtype.
"""

from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Subtype:
    id: str
    label: str
    example: str


def _s(type_id: str, key: str, label: str, example: str) -> Subtype:
    return Subtype(f"{type_id}.{key}", label, example)


SUBTYPES: dict[str, tuple[Subtype, ...]] = {
    "PHONE": (
        _s("PHONE", "mobile", "手机号", "138 1234 5678、+86 13812345678、138****5678"),
        _s("PHONE", "landline", "座机（含区号、分机）", "010-12345678-8001、（010）12345678"),
        _s("PHONE", "international", "港澳台及国际号码", "+852 2345 6789、+1 (415) 555-0123"),
        _s("PHONE", "service", "服务热线", "400-123-4567、95588"),
    ),
    "ID_CARD": (
        _s("ID_CARD", "resident", "居民身份证", "110101199003071234"),
        _s("ID_CARD", "masked", "部分打码的身份证", "110101********1234"),
    ),
    "BANK_ACCOUNT": (
        _s("BANK_ACCOUNT", "card", "银行卡号（校验位）", "6222 0212 3456 7890 128"),
        _s("BANK_ACCOUNT", "account", "对公账户（需账号等标签）", "账号：11001234567890123456"),
        _s("BANK_ACCOUNT", "masked", "打码卡号", "6222****0123"),
    ),
    "STOCK_CODE": (
        _s("STOCK_CODE", "a_share", "A 股代码（沪深北）", "300224.SZ、股票代码：600519"),
        _s("STOCK_CODE", "hk", "港股代码", "00700.HK、H 股代码：03996"),
        _s("STOCK_CODE", "bond", "债券、转债、基金代码", "债券代码：127072"),
    ),
    "CASE_NUMBER": (
        _s("CASE_NUMBER", "court", "法院案号", "（2023）京0105民初12345号"),
        _s("CASE_NUMBER", "arbitration", "仲裁案号", "京劳人仲字〔2023〕第123号"),
    ),
    "POLICY_DOCUMENT_NUMBER": (
        _s("POLICY_DOCUMENT_NUMBER", "document", "发文字号", "国发〔2020〕5号、财税（2011）100号"),
        _s("POLICY_DOCUMENT_NUMBER", "order", "部令、政府令", "证监会令第182号"),
    ),
    "OTHER_NUMBER": (
        _s("OTHER_NUMBER", "announcement", "公告编号", "公告编号：临2025-051"),
        _s("OTHER_NUMBER", "contract", "合同、项目、招标、批次编号", "合同编号：HT-2025-001"),
        _s("OTHER_NUMBER", "internal", "内部案件编号（需标签或并列出现）", "（3M20231267、3Z20240091）"),
        _s("OTHER_NUMBER", "report", "评估、审计、验资报告编号", "中联评报字[2025]第3344号"),
        _s("OTHER_NUMBER", "property", "不动产权证号", "京（2023）朝阳区不动产权第0012345号"),
        _s("OTHER_NUMBER", "labelled", "其他有标签的编号", "订单号：2026050112345678"),
    ),
    "MONEY": (
        _s("MONEY", "amount", "人民币金额", "120万元、人民币1,234.56元、¥1234"),
        _s("MONEY", "upper", "大写金额（含大小写对照）", "人民币壹佰贰拾万元整（¥1,200,000.00）"),
        _s("MONEY", "foreign", "外币金额", "100万美元、HK$5,000、EUR 3,000"),
        _s("MONEY", "range", "金额区间", "120万-150万元"),
        _s("MONEY", "unit_price", "单价、费率、每股金额", "500元/小时、51.66元/股"),
        _s("MONEY", "bare", "无单位/表格内金额", "125,000.00、合同金额：50000、报表内 18,200.00"),
    ),
    "DATE": (
        _s("DATE", "full", "完整日期", "2026年5月1日、2026-05-01、二〇二六年五月一日"),
        _s("DATE", "year_month", "年月", "2026年5月"),
        _s("DATE", "month_day", "月日", "5月1日、同年5月12日"),
        _s("DATE", "english", "英文日期", "May 1, 2026"),
        _s("DATE", "compact", "紧凑日期（需语境）", "签订日期：20260501"),
        _s("DATE", "datetime", "日期时间", "2026-05-01 10:30:00"),
    ),
    "TIME": (
        _s("TIME", "clock", "时刻", "10:30、上午10:30"),
        _s("TIME", "chinese", "中文时刻", "下午三点、10点30分"),
        _s("TIME", "range", "时间区间", "10:30-11:30、上午9时30分至12时15分"),
    ),
    "URL": (
        _s("URL", "http", "带协议的网址", "https://www.example.com/path"),
        _s("URL", "www", "www 开头的网址", "www.example.com"),
    ),
}
SUBTYPE_IDS = frozenset(sub.id for subs in SUBTYPES.values() for sub in subs)

# Subtypes the detectors name directly where the text alone cannot tell (OTHER_NUMBER).
_DETECTOR_HINTS = {
    "number.announcement": "OTHER_NUMBER.announcement",
    "number.contract": "OTHER_NUMBER.contract",
    "number.internal": "OTHER_NUMBER.internal",
    "number.report": "OTHER_NUMBER.report",
    "number.labelled": "OTHER_NUMBER.labelled",
    "property.real_estate": "OTHER_NUMBER.property",
    "money.bare": "MONEY.bare",
}
_UPPER_DIGITS = re.compile(r"[壹贰叁肆伍陆柒捌玖拾佰仟]")
_FOREIGN = re.compile(r"美元|欧元|英镑|日元|港元|港币|澳门元|新台币|USD|EUR|GBP|JPY|HKD|SGD|AUD|CAD|CHF|MOP|TWD|HK\$|US\$|NT\$|[$€£]")
_RANGE = re.compile(r"\d[^\d]{0,6}?(?:-|－|—|–|~|～|至|到)\s*[¥￥$]?\s*\d")
_ENGLISH_MONTH = re.compile(r"[A-Za-z]{3,}")


def _luhn(digits: str) -> bool:
    total = 0
    for i, ch in enumerate(reversed(digits)):
        d = int(ch)
        if i % 2:
            d = d * 2 - 9 if d > 4 else d * 2
        total += d
    return total % 10 == 0


def classify(entity_type: str, text: str, hint: str | None = None) -> str | None:
    """Subtype id of a detected value, or None when the type has no subtypes."""
    if entity_type not in SUBTYPES:
        return None
    if hint in SUBTYPE_IDS and hint.startswith(entity_type + "."):
        return hint
    if hint in _DETECTOR_HINTS and _DETECTOR_HINTS[hint].startswith(entity_type + "."):
        return _DETECTOR_HINTS[hint]
    value = "".join(text.split())
    digits = re.sub(r"\D", "", value)
    if entity_type == "PHONE":
        if re.match(r"(?:400|800|95\d|96\d|12\d{3}$)", value):
            return "PHONE.service"
        if value.startswith("+") and not value.startswith("+86") or (value.startswith("00") and not value.startswith("0086")):
            return "PHONE.international"
        if re.match(r"(?:\+?86|0086)?-?1[3-9]", value):
            return "PHONE.mobile"
        return "PHONE.landline"
    if entity_type == "ID_CARD":
        return "ID_CARD.masked" if re.search(r"[*＊×]", value) else "ID_CARD.resident"
    if entity_type == "BANK_ACCOUNT":
        if re.search(r"[*＊×xX]", value):
            return "BANK_ACCOUNT.masked"
        return "BANK_ACCOUNT.card" if 16 <= len(digits) <= 19 and _luhn(digits) else "BANK_ACCOUNT.account"
    if entity_type == "STOCK_CODE":
        if "HK" in value.upper() or len(digits) in (4, 5):
            return "STOCK_CODE.hk"
        if re.search(r"\.(SH|SZ|BJ|SS)$|^(SH|SZ|BJ)", value, re.I) or digits[:3] in {
            "600", "601", "603", "605", "688", "689", "000", "001", "002", "003", "300", "301"
        } or digits[:2] in {"43", "83", "87", "88", "92"}:
            return "STOCK_CODE.a_share"
        return "STOCK_CODE.bond"
    if entity_type == "CASE_NUMBER":
        return "CASE_NUMBER.arbitration" if "仲" in value else "CASE_NUMBER.court"
    if entity_type == "POLICY_DOCUMENT_NUMBER":
        return "POLICY_DOCUMENT_NUMBER.order" if "令" in value else "POLICY_DOCUMENT_NUMBER.document"
    if entity_type == "OTHER_NUMBER":
        if "不动产" in value:
            return "OTHER_NUMBER.property"
        if re.search(r"(?:评报|评咨|评估|审计|审|验|鉴|估|阅|专|咨)字", value):
            return "OTHER_NUMBER.report"
        if re.fullmatch(r"临?\d{4}[\-—–]?临?[\-—–]?\d{1,4}号?", value):
            return "OTHER_NUMBER.announcement"
        return "OTHER_NUMBER.labelled"
    if entity_type == "MONEY":
        if _UPPER_DIGITS.search(value):
            return "MONEY.upper"
        if re.search(r"/|每(?:小时|人|个|件|台|套|次|天|日|月|年|吨|平|股|份)", value):
            return "MONEY.unit_price"
        if _RANGE.search(value):
            return "MONEY.range"
        if _FOREIGN.search(value) and "人民币" not in value:
            return "MONEY.foreign"
        if re.fullmatch(r"-?\d+(?:,\d{3})*(?:\.\d+)?", value):
            return "MONEY.bare"
        return "MONEY.amount"
    if entity_type == "DATE":
        if re.search(r"\d{1,2}:\d{2}", value):
            return "DATE.datetime"
        if _ENGLISH_MONTH.search(value):
            return "DATE.english"
        if re.fullmatch(r"\d{8}", value):
            return "DATE.compact"
        if "年" in value and "月" in value and not re.search(r"[日号]", value):
            return "DATE.year_month"
        if "年" not in value and "月" in value:
            return "DATE.month_day"
        return "DATE.full"
    if entity_type == "TIME":
        if re.search(r"(?:-|－|—|–|~|～|至|到)", value):
            return "TIME.range"
        if re.search(r"[点时]", value):
            return "TIME.chinese"
        return "TIME.clock"
    if entity_type == "URL":
        return "URL.http" if re.match(r"(?:https?|ftp)://", value, re.I) else "URL.www"
    return None


def excluded_subtypes(entity_types: object | None) -> frozenset[str]:
    if not isinstance(entity_types, (list, tuple, set, frozenset)):
        return frozenset()
    return frozenset(
        str(token)[1:] for token in entity_types if str(token).startswith("-") and str(token)[1:] in SUBTYPE_IDS
    )


def is_subtype_token(token: object) -> bool:
    return str(token).startswith("-") and str(token)[1:] in SUBTYPE_IDS


def item_excluded(entity_type: str, text: str, hint: str | None, excluded: frozenset[str]) -> bool:
    return bool(excluded) and classify(entity_type, text, hint) in excluded


def catalog_subtypes(type_id: str) -> list[dict[str, str]]:
    return [{"id": sub.id, "label": sub.label, "example": sub.example} for sub in SUBTYPES.get(type_id, ())]


from ...core.config import is_global_region as _is_global_region

if _is_global_region():
    from .field_subtypes_global import (  # noqa: F401, F811
        SUBTYPE_IDS,
        SUBTYPES,
        Subtype,
        catalog_subtypes,
        classify,
        excluded_subtypes,
        is_subtype_token,
        item_excluded,
    )
