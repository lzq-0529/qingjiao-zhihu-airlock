"""High recall structured identifiers with exact source spans.
This detects sensitive candidates, not the validity of an identity or account.
"""
import re
from ...domain.models import EntityItem

_TRANSLATION = str.maketrans({**{chr(0xFF10+i):str(i) for i in range(10)}, '＋':'+', '－':'-', 'Ｘ':'X', 'ｘ':'x', '＠':'@', '．':'.', '：':':'})
_PATTERNS = (
 ('SOCIAL_CREDIT_CODE', re.compile(r'(?:统一社会信用代码|社会信用代码|信用代码)\s*[:：]\s*(?P<value>[0-9A-Za-z]{15,20})(?![0-9A-Za-z])'), .92),
 ('PHONE', re.compile(r'(?<![\dA-Za-z])(?:\+?86[ -]?)?1[3-9]\d[ -]?\d{4}[ -]?\d{4}(?![\dA-Za-z])(?![件个元台套份次笔吨箱只张人位条项万])'), .97),
 ('ID_CARD', re.compile(r'(?<![\dA-Za-z])\d{6}[ ]?(?:18|19|20)\d{2}[ ]?(?:0[1-9]|1[0-2])[ ]?(?:0[1-9]|[12]\d|3[01])[ ]?\d{3}[\dXx](?![\dA-Za-z])'), .95),
 ('BANK_ACCOUNT', re.compile(r'(?:银行卡号?|银行账号|收款账号|开户账号|账号栏|收款账户|收款户|工资卡)\s*(?:[:：]|为|是)?\s*(?P<value>\d(?:[ -]?\d){9,29})(?![\dA-Za-z])'), .97),
 ('ID_CARD', re.compile(r'(?:身份证号?码?|证件号码)\s*[:：]\s*(?P<value>\d(?:[ -]?[\dXx]){14,17})(?![\dA-Za-z])'), .92),
)

def detect_structured(text):
    from .format_rules import _valid_date

    # Fast prefilter: structured patterns all require digits (or fullwidth digits).
    if not any("0" <= c <= "9" or "０" <= c <= "９" for c in text):
        return []
    # Full-width digits are length-preserving; offsets remain in source space.
    normalized = text.translate(_TRANSLATION)
    items=[]
    for kind, pattern, confidence in _PATTERNS:
        for m in pattern.finditer(normalized):
            start,end=m.span('value') if 'value' in pattern.groupindex else m.span()
            if kind == 'ID_CARD':
                compact = re.sub(r'[ -]+', '', normalized[start:end])
                if len(compact) == 18 and compact[:14].isdigit():
                    if not _valid_date(int(compact[6:10]), int(compact[10:12]), int(compact[12:14])):
                        continue
                elif len(compact) == 15 and compact.isdigit():
                    if not _valid_date(1900 + int(compact[6:8]), int(compact[8:10]), int(compact[10:12])):
                        continue
            items.append(EntityItem('',text[start:end],'',kind,'structured-rule',confidence,start,end))
    return items
