from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Rule:
    entity_type: str
    pattern: re.Pattern[str]
    confidence: float = 1.0
    rule_id: str | None = None


RULES: tuple[Rule, ...] = (
    Rule(
        entity_type="ID_CARD",
        pattern=re.compile(
            r"(?:"
            r"(?<!\d)"
            r"\d{6}(?:18|19|20)\d{2}"
            r"(?:0[1-9]|1[0-2])"
            r"(?:0[1-9]|[12]\d|3[01])"
            r"\d{3}[\dXx]"
            r"|"
            r"(?<![0-9A-Za-z])"
            r"\d{6}\d{2}"
            r"(?:0[1-9]|1[0-2])"
            r"(?:0[1-9]|[12]\d|3[01])"
            r"\d{3}"
            r")"
            r"(?![0-9A-Za-z])"
        ),
    ),
    Rule(
        entity_type="PHONE",
        # Eleven digits followed by a quantity word are a count (订单数量13812345678件).
        pattern=re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)(?![件个元台套份次笔吨箱只张人位条项万])"),
    ),
    Rule(
        entity_type="PHONE",
        pattern=re.compile(r"(?<!\d)1[3-9]\d[×xX＊*]{4}\d{4}(?!\d)"),
        confidence=0.9,
    ),
    Rule(
        entity_type="PHONE",
        pattern=re.compile(r"(?<!\d)0\d{2,3}-\d{7,8}(?!\d)"),
        confidence=0.9,
    ),
    Rule(
        entity_type="PHONE",
        # Letterheads write landlines with the country code: "Tel: 86871-60000000".
        pattern=re.compile(r"(?<![\d+])\+?86[- ]?0?\d{2,3}-\d{7,8}(?!\d)"),
        confidence=0.9,
    ),
    Rule(
        entity_type="PHONE",
        pattern=re.compile(r"(?<!\d)[48]00(?:-?\d){7}(?!\d)"),
        confidence=0.9,
    ),
    Rule(
        entity_type="EMAIL",
        pattern=re.compile(
            r"(?<![A-Za-z0-9_.}-])"
            r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"
            # A full stop may end the sentence right after the address.
            r"(?![A-Za-z0-9_{-]|\.[A-Za-z0-9])"
        ),
    ),
    Rule(
        entity_type="SOCIAL_CREDIT_CODE",
        pattern=re.compile(r"(?<![0-9A-Za-z])[0-9A-HJ-NPQRTUWXY]{2}\d{6}[0-9A-HJ-NPQRTUWXY]{10}(?![0-9A-Za-z])", re.I),
    ),
    Rule(
        entity_type="CASE_NUMBER",
        pattern=re.compile(
            r"【\s*"
            r"[（(]\s*\d{4}\s*[）)]\s*"
            r"[\u4e00-\u9fa5]{1,4}\s*"
            r"\d{0,4}\s*"
            r"[\u4e00-\u9fa5]{1,6}\s*"
            r"\d{1,8}\s*号"
            r"\s*】"
        ),
        confidence=0.95,
    ),
    Rule(
        entity_type="CASE_NUMBER",
        pattern=re.compile(
            r"[（(]\d{4}[）)]"
            r"[\u4e00-\u9fa5]{1,6}"
            r"\d{1,4}"
            r"[\u4e00-\u9fa5]{1,6}"
            r"\d{1,8}号"
        ),
        confidence=0.95,
    ),
    Rule(
        entity_type="CASE_NUMBER",
        pattern=re.compile(
            r"[（(]\s*\d{4}\s*[）)]\s*"
            r"[\u4e00-\u9fa5]{1,4}\s*"
            r"\d{0,4}\s*"
            r"[\u4e00-\u9fa5]{1,6}\s*"
            r"\d{1,8}\s*号"
        ),
        confidence=0.9,
    ),
    Rule(
        entity_type="MONEY",
        pattern=re.compile(
            r"(?:(?:人民币|RMB|¥|USD|VND|US\$|\$)\s*|(?<!\d))"
            r"[0-9]+(?:,[0-9]{3})*(?:\.[0-9]{1,6})?\s*(?:万|亿)?"
            r"\s*(?:-|－|—|至)\s*"
            r"[0-9]+(?:,[0-9]{3})*(?:\.[0-9]{1,6})?\s*"
            r"(?:万\s*人民币|亿\s*人民币|万\s*元|亿\s*元|元|万元|亿元|千元|万美元|亿美元|美元|欧元|港元|日元|英镑)"
            r"(?:\s*人民币)?"
            r"|"
            r"(?:(?:人民币|RMB|¥|USD|VND|US\$|\$)\s*|(?<!\d))"
            r"[0-9]+(?:,[0-9]{3})*(?:\.[0-9]{1,6})?\s*(?:万|亿)?"
            r"\s*至\s*"
            r"[0-9]+(?:,[0-9]{3})*(?:\.[0-9]{1,6})?\s*(?:元|万元|亿元|千元|万|亿|美元|欧元|港元|日元|英镑)"
            r"|"
            r"(?:人民币|RMB|¥|USD|VND|US\$|\$)\s*"
            r"[0-9]+(?:,[0-9]{3})*(?:\.[0-9]{1,6})?\s*"
            r"(?:万\s*人民币|亿\s*人民币|万\s*元|亿\s*元|元|万元|亿元|千元|万美元|亿美元|美元|欧元|港元|日元|英镑)"
            r"(?:\s*人民币)?"
            r"|"
            r"(?<!\d)[0-9]+(?:,[0-9]{3})*(?:\.[0-9]{1,6})?\s*"
            r"(?:万\s*人民币|亿\s*人民币|万\s*元|亿\s*元|元|万元|亿元|千元|万美元|亿美元|美元|欧元|港元|日元|英镑)"
            r"(?:\s*人民币)?"
            r"|"
            r"[【（(]\s*(?=[零壹贰叁肆伍陆柒捌玖拾佰仟])"
            r"[零壹贰叁肆伍陆柒捌玖拾佰仟万亿角分]+(?:[元圆万亿])?(?:[整正])?\s*[】）)]"
            r"|"
            r"[【（(]\s*[0-9]+(?:,[0-9]{3})*(?:\.[0-9]{1,6})?\s*[】）)](?=\s*[（(]\s*大写)"
            r"|"
            r"[【（(]\s*[0-9]+(?:,[0-9]{3})*(?:\.[0-9]{1,6})?\s*[】）)]\s*(?:元|万元|亿元|千元|万|亿|美元|欧元|港元|日元|英镑)"
            r"|"
            r"(?:人民币|RMB|¥|USD|VND|US\$|\$)\s*[【（(]\s*"
            r"(?:[0-9]+(?:,[0-9]{3})*(?:\.[0-9]{1,6})?\s*"
            r"(?:元|万元|亿元|千元|万|亿|美元|欧元|港元|日元|英镑)?"
            r"|[零壹贰叁肆伍陆柒捌玖拾佰仟万亿角分]+(?:[元圆万亿])?(?:[整正])?)"
            r"\s*[】）)]"
            r"|"
            r"(?:人民币|RMB|¥|USD|VND|US\$|\$)\s*[0-9]+(?:,[0-9]{3})*(?:\.[0-9]{1,6})?"
            r"(?:\s*(?:元|万元|亿元|千元))?"
            r"|"
            r"(?<!\d)[0-9]+(?:,[0-9]{3})*(?:\.[0-9]{1,6})?\s*(?:美元|欧元|港元|日元|英镑|万美元|亿美元|万欧元|亿欧元)"
            r"|"
            r"(?<!\d)[0-9]+(?:,[0-9]{3})*(?:\.[0-9]{1,6})?\s*(?:元|万元|亿元|千元)"
            r"|"
            r"人\s*民\s*币\s*[（(]\s*大\s*写\s*[）)]\s*"
            r"[零壹贰叁肆伍陆柒捌玖拾佰仟万亿角分\s]+(?:[元圆])"
            r"(?:\s*[零壹贰叁肆伍陆柒捌玖拾佰仟万亿\s]+角)?"
            r"(?:\s*[零壹贰叁肆伍陆柒捌玖拾佰仟万亿\s]+分)?"
            r"(?:[整正])?"
            r"(?:\s*[（(]\s*[¥￥]?[0-9]+(?:,[0-9]{3})*(?:\.[0-9]{1,6})?\s*元?\s*[）)])?"
            r"|"
            r"(?<![零壹贰叁肆伍陆柒捌玖拾佰仟万亿角分])(?:(?:大写|人民币)\s*)*(?=[零壹贰叁肆伍陆柒捌玖拾佰仟])"
            r"[零壹贰叁肆伍陆柒捌玖拾佰仟万亿角分]+(?:[元圆])(?:[整正])?"
        ),
        confidence=0.9,
    ),
    Rule(
        entity_type="MONEY",
        pattern=re.compile(
            r"[¥￥]\s*[:：]\s*[0-9]+(?:,[0-9]{3})*(?:\.[0-9]{1,6})?"
            r"|(?<!\d)[0-9]+(?:\.[0-9]{1,6})?\s*万亿(?:元|人民币)?"
        ),
        confidence=0.9,
    ),
    Rule(
        entity_type="DATE",
        # Numeric dates must be valid: catalogue part numbers read 0245-91-45 or 1632-02-10.
        # No digit boundary: OCR glues footnote marks onto real dates (注32004-12-01).
        pattern=re.compile(
            r"(?:19|20)\d{2}年\d{1,2}月\d{1,2}日|(?<!\d)\d{4}年\d{1,2}月\d{1,2}日|"
            r"(?:19|20)\d{2}([-/.])(?:1[0-2]|0?[1-9])\1(?:3[01]|[12]\d|0?[1-9])(?!\d)"
        ),
        confidence=0.85,
    ),
    Rule(
        entity_type="DATE",
        # Certificates print dates in Chinese numerals: 一九九七年十月十二日, 二〇二二年七月.
        pattern=re.compile(
            r"[〇零一二三四五六七八九]{4}年"
            r"(?:十[一二]?|[一二三四五六七八九])月"
            r"(?:(?:[一二]?十[一二三四五六七八九]?|三十一?|[一二三四五六七八九])日)?"
        ),
        confidence=0.85,
    ),
)


def _valid_rule_match(entity_type: str, value: str) -> bool:
    if entity_type == "ID_CARD":
        from .format_rules import _valid_date
        compact = re.sub(r"\s+", "", value)
        if len(compact) == 18 and compact[:14].isdigit():
            return _valid_date(int(compact[6:10]), int(compact[10:12]), int(compact[12:14]))
        if len(compact) == 15 and compact.isdigit():
            return _valid_date(1900 + int(compact[6:8]), int(compact[8:10]), int(compact[10:12]))
        return True
    if entity_type == "DATE":
        from .format_rules import _valid_date
        m_zh = re.fullmatch(r"(\d{4})年(\d{1,2})月(\d{1,2})日", value)
        if m_zh:
            return _valid_date(int(m_zh.group(1)), int(m_zh.group(2)), int(m_zh.group(3)))
        m_num = re.fullmatch(r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})", value)
        if m_num:
            return _valid_date(int(m_num.group(1)), int(m_num.group(2)), int(m_num.group(3)))
    return True


def iter_rule_matches(text: str):
    has_digit = any("0" <= c <= "9" for c in text)
    has_at = "@" in text
    for rule in RULES:
        if rule.entity_type == "EMAIL":
            if not has_at:
                continue
        elif rule.entity_type in {"ID_CARD", "PHONE", "SOCIAL_CREDIT_CODE", "CASE_NUMBER"}:
            if not has_digit:
                continue
        for match in rule.pattern.finditer(text):
            if _valid_rule_match(rule.entity_type, match.group(0)):
                yield rule, match
    from .any_rules import iter_extra_rule_matches

    for extra, match in iter_extra_rule_matches(text):
        yield Rule(
            entity_type=extra.entity_type,
            pattern=extra.pattern,
            confidence=extra.confidence,
            rule_id=extra.id,
        ), match
