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
        _s("PHONE", "mobile", "Mobile", "138 1234 5678; +86 13812345678; 138****5678"),
        _s("PHONE", "landline", "Landline (with area code and extension)", "010-12345678-8001; (010) 12345678"),
        _s("PHONE", "international", "Hong Kong, Macau, Taiwan and international", "+852 2345 6789; +1 (415) 555-0123; (415) 555-0123; 020 7946 0958"),
        _s("PHONE", "service", "Service line", "400-123-4567; 95588"),
    ),
    "ID_CARD": (
        _s("ID_CARD", "resident", "Resident ID card", "110101199003071234"),
        _s("ID_CARD", "masked", "Partially masked ID number", "110101********1234"),
    ),
    "INTL_ID": (
        _s("INTL_ID", "us_ssn", "US Social Security number (SSN)", "123-45-6789; SSN: 123456789"),
        _s("INTL_ID", "us_itin", "US individual taxpayer number (ITIN)", "912-70-1234"),
        _s("INTL_ID", "us_mbi", "US Medicare number (MBI)", "1EG4-TE5-MK73"),
        _s("INTL_ID", "uk_nino", "UK National Insurance number (NINO)", "AB 12 34 56 C"),
        _s("INTL_ID", "uk_nhs", "UK NHS number (needs label)", "NHS No: 943 476 5919"),
        _s("INTL_ID", "passport_mrz", "Passport machine-readable zone (MRZ)", "P<GBRSMITH<<JOHN<<<…"),
        _s("INTL_ID", "passport", "Passport number (needs label)", "Passport No.: 123456789"),
        _s("INTL_ID", "ca_sin", "Canadian Social Insurance Number (SIN, needs label)", "SIN: 046 454 286"),
        _s("INTL_ID", "au_tfn", "Australian tax file number (TFN, needs label)", "TFN: 123 456 782"),
        _s("INTL_ID", "de_tax_id", "German tax ID (Steuer-ID, needs label)", "Steuer-ID: 65929970489"),
        _s("INTL_ID", "fr_nir", "French social security number (NIR)", "1 84 12 76 451 089 46"),
        _s("INTL_ID", "es_dni", "Spanish DNI / NIE", "12345678Z; X1234567L"),
        _s("INTL_ID", "it_cf", "Italian tax code (Codice Fiscale)", "RSSMRA85T10A562S"),
        _s("INTL_ID", "nl_bsn", "Dutch BSN (needs label)", "BSN: 111222333"),
        _s("INTL_ID", "be_nrn", "Belgian national number", "85.07.30-033.28"),
        _s("INTL_ID", "pt_nif", "Portuguese NIF (needs label)", "NIF: 123456789"),
        _s("INTL_ID", "pl_pesel", "Polish PESEL (needs label)", "PESEL: 44051401359"),
        _s("INTL_ID", "se_pnr", "Swedish personal identity number", "19811228-9874; personnummer 811228-9874"),
        _s("INTL_ID", "fi_hetu", "Finnish personal identity code (HETU)", "131052-308T"),
        _s("INTL_ID", "ie_ppsn", "Irish PPSN (needs label)", "PPSN: 1234567T"),
        _s("INTL_ID", "ch_ahv", "Swiss social security number (AHV)", "756.9217.0769.85"),
        _s("INTL_ID", "in_pan", "Indian tax number (PAN)", "ABCPE1234F"),
        _s("INTL_ID", "in_aadhaar", "Indian Aadhaar (needs label)", "Aadhaar: 2345 6789 0124"),
        _s("INTL_ID", "sg_nric", "Singapore NRIC / FIN", "S1234567D"),
    ),
    "INTL_ORG_ID": (
        _s("INTL_ORG_ID", "eu_vat", "EU and UK VAT number", "DE136695976; GB 123 4567 89"),
        _s("INTL_ORG_ID", "us_ein", "US employer ID (EIN, needs label)", "EIN: 12-3456789"),
        _s("INTL_ORG_ID", "uk_company", "UK company number (needs label)", "Company No. 01234567"),
        _s("INTL_ORG_ID", "ch_uid", "Swiss business ID (UID)", "CHE-116.281.710"),
        _s("INTL_ORG_ID", "lei", "Legal Entity Identifier (LEI)", "5493001KJTIIGC8Y1R12"),
        _s("INTL_ORG_ID", "duns", "D-U-N-S number (needs label)", "DUNS: 15-048-3782"),
    ),
    "BANK_ACCOUNT": (
        _s("BANK_ACCOUNT", "card", "Card number (check digit)", "6222 0212 3456 7890 128; 4111-1111-1111-1111"),
        _s("BANK_ACCOUNT", "account", "Business account (needs an account label)", "Account number: 31926819"),
        _s("BANK_ACCOUNT", "masked", "Masked card number", "6222****0123"),
        _s("BANK_ACCOUNT", "iban", "IBAN (check digit)", "DE89 3704 0044 0532 0130 00"),
        _s("BANK_ACCOUNT", "swift", "SWIFT / BIC (needs label)", "SWIFT: DEUTDEFF500"),
        _s("BANK_ACCOUNT", "uk_sort_code", "UK sort code (needs label)", "Sort code: 12-34-56"),
        _s("BANK_ACCOUNT", "us_routing", "US ABA routing number (needs label)", "Routing number: 021000021"),
    ),
    "POSTAL_CODE": (
        _s("POSTAL_CODE", "cn", "Chinese postal code (needs postal code context)", "Postal code: 100101"),
        _s("POSTAL_CODE", "uk", "UK postcode", "SW1A 1AA"),
        _s("POSTAL_CODE", "us", "US ZIP code (needs state abbreviation or label)", "CA 94103; ZIP: 10001-1234"),
        _s("POSTAL_CODE", "ca", "Canadian postal code", "M5V 3L9"),
    ),
    "STOCK_CODE": (
        _s("STOCK_CODE", "a_share", "A-share code (Shanghai, Shenzhen, Beijing)", "300224.SZ; 600519.SH"),
        _s("STOCK_CODE", "hk", "Hong Kong stock code", "00700.HK; 03996.HK"),
        _s("STOCK_CODE", "bond", "Bond, convertible bond and fund code", "Bond code: 127072"),
    ),
    "CASE_NUMBER": (
        _s("CASE_NUMBER", "court", "Court case number", "(2023) Civil Case No. 12345"),
        _s("CASE_NUMBER", "arbitration", "Arbitration case number", "ARB [2023] No. 123"),
    ),
    "POLICY_DOCUMENT_NUMBER": (
        _s("POLICY_DOCUMENT_NUMBER", "document", "Document number", "Order [2020] No. 5; Circular (2011) No. 100"),
        _s("POLICY_DOCUMENT_NUMBER", "order", "Ministerial or government order", "CSRC Order No. 182"),
    ),
    "OTHER_NUMBER": (
        _s("OTHER_NUMBER", "announcement", "Announcement number", "Notice No.: 2025-051"),
        _s("OTHER_NUMBER", "contract", "Contract, project, tender or batch number", "Contract No.: HT-2025-001"),
        _s("OTHER_NUMBER", "internal", "Internal case number (needs label or side-by-side listing)", "(3M20231267, 3Z20240091)"),
        _s("OTHER_NUMBER", "report", "Appraisal, audit or capital verification report number", "Audit Report [2025] No. 3344"),
        _s("OTHER_NUMBER", "property", "Real estate certificate number", "Deed No. (2023) 0012345"),
        _s("OTHER_NUMBER", "vin", "Vehicle identification number (VIN, check digit or label)", "1M8GDM9AXKP042788"),
        _s("OTHER_NUMBER", "labelled", "Other labelled number", "Order No.: 2026050112345678"),
    ),
    "MONEY": (
        _s("MONEY", "amount", "RMB amount", "¥1,234.56; RMB 1,200,000"),
        _s("MONEY", "upper", "Written-out or capital-numeral amount (with numeric equivalent)", "Five Million Dollars ($5,000,000); RMB 1,200,000.00"),
        _s("MONEY", "foreign", "Foreign currency amount", "$1,000,000; HK$5,000; €1.234,56; 1,234.56 USD"),
        _s("MONEY", "range", "Amount range", "$120,000-$150,000; ¥1.2M-¥1.5M"),
        _s("MONEY", "unit_price", "Unit price, rate or per-share amount", "$500/hr; ¥51.66/share"),
        _s("MONEY", "bare", "Bare or tabular amount", "125,000.00; Purchase Price: 50,000; 18,200.00"),
    ),
    "DATE": (
        _s("DATE", "full", "Full date", "2026-05-01; 31.12.2026; 05/01/2026"),
        _s("DATE", "year_month", "Year and month", "2026-05; May 2026"),
        _s("DATE", "month_day", "Month and day", "05-01; May 12"),
        _s("DATE", "english", "English date", "May 1, 2026"),
        _s("DATE", "compact", "Compact date (needs context)", "Date: 20260501"),
        _s("DATE", "datetime", "Date and time", "2026-05-01 10:30:00"),
    ),
    "TIME": (
        _s("TIME", "clock", "Clock time", "10:30; 10:30 AM"),
        _s("TIME", "chinese", "Chinese clock time", "3:00 PM; 10:30"),
        _s("TIME", "range", "Time range", "10:30-11:30; 09:30-12:15"),
    ),
    "URL": (
        _s("URL", "http", "URL with protocol", "https://www.example.com/path"),
        _s("URL", "www", "URL starting with www", "www.example.com"),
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
_EN_WRITTEN_MONEY = re.compile(
    r"(?is:\b(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|"
    r"fifteen|sixteen|seventeen|eighteen|nineteen|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety)\b"
    r".{0,120}\b(?:dollars?|euros?|pounds?\s+sterling|francs?|yen)\b)"
)
_FOREIGN = re.compile(
    r"美元|欧元|英镑|日元|港元|港币|澳门元|新台币|"
    r"USD|EUR|GBP|JPY|HKD|SGD|AUD|CAD|CHF|NZD|SEK|NOK|DKK|INR|KRW|MXN|BRL|ZAR|AED|SAR|PLN|CZK|MOP|TWD|"
    r"U\.S\.\s*\$|US\s*\$|HK\$|NT\$|SG?\$|CA?\$|AU?\$|NZ\$|MX\$|R\$|[$€£₹₩]|"
    r"(?i:\b(?:dollars?|euros?|pounds?\s+sterling|francs?|yen|cents?)\b)"
)
_RANGE = re.compile(
    r"\d[^\d]{0,16}?(?:(?:-|－|—|–|~|～|至|到)\s*[¥￥$€£₹₩]?\s*\d|(?i:\s+(?:to|through)\s+)(?:[A-Z]{0,3}\s*[¥￥$€£₹₩]?\s*)\d)"
)
_EN_PER_UNIT = re.compile(
    r"(?i:/\s*(?:hr|hrs|hour|mo|mos|month|yr|yrs|year|annum|day|wk|week|qtr|quarter|share|sh|unit|ton|tonne|kg|lb|lbs|sqft|sq\.?\s*ft\.?|sf|m2|m²|acre|seat|user|license|employee|person|page|word|item|piece|visit|session|mile|km)\b"
    r"|\bper\s+(?:hour|month|year|annum|day|week|quarter|share|unit|ton|tonne|kilogram|pound|square\s+(?:foot|feet|meter|metre)|sq\.?\s*ft\.?|acre|seat|user|license|employee|person|head|page|item|piece|visit|transaction|call|diem)\b)"
)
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
    if entity_type in ("INTL_ID", "INTL_ORG_ID"):
        from .intl_rules import subtype_of

        return subtype_of(entity_type, text.strip())
    if entity_type == "BANK_ACCOUNT":
        if re.fullmatch(r"[A-Z]{2}\d{2}[A-Z0-9]{11,30}", value):
            return "BANK_ACCOUNT.iban"
        if re.fullmatch(r"[A-Z]{6}[A-Z0-9]{2}(?:[A-Z0-9]{3})?", value):
            return "BANK_ACCOUNT.swift"
        if re.fullmatch(r"\d{2}-\d{2}-\d{2}", value):
            return "BANK_ACCOUNT.uk_sort_code"
        if re.search(r"[*＊×xX]", value):
            return "BANK_ACCOUNT.masked"
        return "BANK_ACCOUNT.card" if 16 <= len(digits) <= 19 and _luhn(digits) else "BANK_ACCOUNT.account"
    if entity_type == "POSTAL_CODE":
        if re.fullmatch(r"\d{6}", value):
            return "POSTAL_CODE.cn"
        if re.fullmatch(r"\d{5}(?:-\d{4})?", value):
            return "POSTAL_CODE.us"
        if re.fullmatch(r"[A-Z]\d[A-Z]\d[A-Z]\d", value):
            return "POSTAL_CODE.ca"
        return "POSTAL_CODE.uk" if re.fullmatch(r"[A-Z]{1,2}\d[A-Z\d]?\d[A-Z]{2}", value) else None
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
        if re.fullmatch(r"(?=[A-HJ-NPR-Z0-9]*[A-HJ-NPR-Z])(?=[A-HJ-NPR-Z0-9]*\d)[A-HJ-NPR-Z0-9]{17}", value):
            return "OTHER_NUMBER.vin"
        return "OTHER_NUMBER.labelled"
    if entity_type == "MONEY":
        if _UPPER_DIGITS.search(value) or _EN_WRITTEN_MONEY.search(text):
            return "MONEY.upper"
        if re.search(r"/|每(?:小时|人|个|件|台|套|次|天|日|月|年|吨|平|股|份)", value) or _EN_PER_UNIT.search(text):
            return "MONEY.unit_price"
        if _RANGE.search(text) or _RANGE.search(value):
            return "MONEY.range"
        if (_FOREIGN.search(text) or _FOREIGN.search(value)) and "人民币" not in value:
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
        if re.search(r"(?:-|－|—|–|~|～|至|到|\bto\b|\bthrough\b)", text, re.I):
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
