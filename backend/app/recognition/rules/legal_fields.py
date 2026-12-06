from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path

from ...domain.models import EntityItem


def _load_legal_field_lexicon() -> dict:
    path = Path(__file__).resolve().parent.parent / "entity_filters.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data.get("legal_fields", {}) if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


_LEGAL_LEXICON = _load_legal_field_lexicon()

_FULLWIDTH_DIGITS = str.maketrans("０１２３４５６７８９", "0123456789")
_HAN = r"\u3400-\u9fff"

_LAWYER_LICENSE_PATTERN = re.compile(
    r"(?<![0-9０-９])(?P<value>[1１][0-9０-９]{16})(?![0-9０-９])"
)

_POLICY_BRACKET_PATTERN = re.compile(
    rf"(?P<value>(?P<code>[{_HAN}]{{1,14}}(?:发|函|规|释|通|字|令|办))"
    r"\s*[〔﹝［\[（(]\s*(?:19|20)\d{2}\s*[〕﹞］\]）)]"
    r"\s*(?:第)?\s*[1-9]\d{0,5}\s*号)"
)
_POLICY_ORDER_PATTERN = re.compile(
    rf"(?P<value>(?:[{_HAN}]{{1,14}}(?:部|委员会|会|政府|法院|检察院|总局|局|署|银行|办公厅))\s*令\s*第?\s*[1-9]\d{{0,5}}\s*号)"
)
_POLICY_ANNOUNCEMENT_PATTERN = re.compile(
    rf"(?P<value>[{_HAN}][{_HAN}\s]{{1,24}}公告\s*(?:19|20)\d{{2}}\s*年?\s*第\s*[1-9]\d{{0,5}}\s*号)"
)
_POLICY_LEADING_WORDS = tuple(
    _LEGAL_LEXICON.get(
        "policy_leading_words",
        ("依据", "根据", "按照", "参照", "执行", "详见", "见"),
    )
)

_OTHER_NUMBER_LABELS = tuple(
    _LEGAL_LEXICON.get(
        "other_number_labels",
        ("合同编号", "项目编号", "其他编号"),
    )
)
_OTHER_NUMBER_PATTERN = re.compile(
    rf"(?:{'|'.join(map(re.escape, _OTHER_NUMBER_LABELS))})[\s`]*[：:][\s`]*"
    rf"(?P<value>[{_HAN}A-Za-z0-9０-９][{_HAN}A-Za-z0-9０-９_.()（）/—\- ]{{2,63}})"
)

_CLOCK = r"(?:[01]?\d|2[0-3])[:：][0-5]\d(?:[:：][0-5]\d)?"
_DAYPART = r"(?:凌晨|清晨|早上|上午|中午|下午|傍晚|晚上|夜间)"
# [ \t] rather than \s: a clock at the start of a chat line must not take the line break with it.
_TIME_RANGE_PATTERN = re.compile(
    rf"(?<!\d)(?P<value>(?:{_DAYPART})?[ \t]*{_CLOCK}[ \t]*(?:—|–|-|至)[ \t]*(?:{_DAYPART})?[ \t]*{_CLOCK})(?![:：\d])"
)
_TIME_PATTERN = re.compile(
    rf"(?<!\d)(?P<value>(?:{_DAYPART})?[ \t]*{_CLOCK})(?![:：\d])"
)
_TIME_CONTEXT = re.compile(
    r"时间|时刻|开庭|开会|会议|开始|截止|送达|签收|记录|执行|发生|到达|出发|审理|庭审"
)
_TIME_REJECT_CONTEXT = re.compile(r"比例|比分|版本|耗时|持续|分配")

_FILE_NAME_PATTERN = re.compile(
    rf"(?P<value>[{_HAN}A-Za-z0-9][{_HAN}A-Za-z0-9_（）()【】.\-]{{0,119}}"
    r"\.(?i:docx?|xlsx?|pptx?|pdf|txt|md|csv|rtf|odt|zip|rar|7z|eml|msg|jpe?g|png|tiff?|mp3|mp4|wav))"
)

_PROJECT_LABELS = tuple(
    _LEGAL_LEXICON.get(
        "project_labels",
        ("采购项目名称", "招标项目名称", "建设项目名称", "项目全称", "项目名称", "工程名称", "标段名称"),
    )
)
_PROJECT_PATTERN = re.compile(
    rf"(?:{'|'.join(map(re.escape, _PROJECT_LABELS))})[ \t]*[：:][ \t]*"
    r"(?P<value>[^\n\r；;。]{2,160})"
)
_NEXT_INLINE_FIELD_PATTERN = re.compile(
    rf"[，,]\s*[{_HAN}]{{1,12}}(?:名称|编号|地点|负责人|日期|金额|地址|电话|邮箱|账号)\s*[：:]"
)
_EMPTY_PROJECT_VALUES = {"无", "暂无", "待定", "本项目", "该项目", "项目", "不适用"}

_HONORIFICS = tuple(
    _LEGAL_LEXICON.get(
        "honorifics",
        ("先生", "女士", "小姐", "老师", "法官", "审判长", "律师"),
    )
)
_HONORIFIC_LABEL_PATTERN = re.compile(
    rf"(?:称谓|尊称)\s*[：:]\s*(?P<value>{'|'.join(map(re.escape, _HONORIFICS))})"
)
_HONORIFIC_SUFFIX_PATTERN = re.compile(
    rf"[{_HAN}·]{{2,8}}(?P<value>{'|'.join(map(re.escape, _HONORIFICS))})"
    r"(?=已|将|于|在|向|与|和|，|,|。|；|;|\s|$)"
)

_JOB_TITLES = tuple(
    _LEGAL_LEXICON.get(
        "job_titles",
        ("法定代表人", "董事长", "总经理", "律师", "法官"),
    )
)
_JOB_TITLE_PATTERN = re.compile(
    rf"(?:职务|职位|任职)\s*[：:]\s*(?P<value>{'|'.join(map(re.escape, _JOB_TITLES))})"
)
_JOB_TITLE_VERB_PATTERN = re.compile(
    rf"(?:担任|出任|任)\s*(?P<value>{'|'.join(map(re.escape, _JOB_TITLES))})"
)

_COMMON_LAW_TITLES = set(
    _LEGAL_LEXICON.get(
        "common_law_titles",
        ("民法典", "刑法", "公司法", "合同法", "证券法"),
    )
)
# OCR often turns 《》 into look-alike brackets or ASCII doubles.
_BOOK_OPEN = r"(?:《|〈|＜|«|‹|<<)"
_BOOK_CLOSE = r"(?:》|〉|＞|»|›|>>)"
_BOOK_INNER = r"[^《》〈〉＜＞«»‹›]"
# Allow OCR line wraps inside the book-title marks; keep non-greedy so nested
# marks still stop at the first closer.
_LEGAL_REGULATION_PATTERN = re.compile(
    rf"(?P<value>{_BOOK_OPEN}\s*(?P<title>(?:{_BOOK_INNER}|\s){{2,120}}?)\s*{_BOOK_CLOSE})"
)
_LEGAL_AUTHORITY_PREFIXES = (
    "中华人民共和国",
    "最高人民法院",
    "最高人民检察院",
    "全国人民代表大会",
    "国务院",
)
_LEGAL_SUFFIXES = (
    "司法解释",
    "实施细则",
    "实施办法",
    "暂行办法",
    "管理办法",
    "管理规定",
    "实施意见",
    "议事规则",
    "条例",
    "规定",
    "办法",
    "细则",
    "解释",
    "通知",
    "意见",
    "决定",
    "公告",
    "批复",
    "法典",
    "法",
)
# Public-law naming cues for titles that omit the full authority prefix
# (common in contracts: 《政府采购…管理办法》).
_PUBLIC_LAW_HINTS = (
    "人民",
    "政府",
    "人民政府",
    "办公厅",
    "国务院",
    "法院",
    "检察",
    "采购",
    "招标",
    "投标",
    "财政",
    "税务",
    "海关",
    "公安",
    "司法",
    "证券",
    "保险",
    "银行",
    "反垄断",
    "反不正当竞争",
    "知识产权",
    "著作权",
    "专利",
    "商标",
    "劳动",
    "合同",
    "民事",
    "刑事",
    "行政",
    "仲裁",
    "数据安全",
    "个人信息",
    "网络",
    "法律顾问",
    "购买服务",
)
_INTERNAL_LAW_REJECT = (
    "员工",
    "考勤",
    "内部",
    "本单位",
    "本公司",
    "本部门",
    "部门考核",
    "意见书",
    "说明书",
    "告知书",
    # Companies issue announcements, not laws: 《某某股份有限公司关于重大合同的公告》.
    "有限公司",
    "有限责任公司",
    "股份公司",
)


def detect_legal_fields(text: str) -> list[EntityItem]:
    if not text:
        return []

    items: list[EntityItem] = []
    seen: set[tuple[str, int, int]] = set()

    has_digit = any("0" <= c <= "9" or "０" <= c <= "９" for c in text)
    if has_digit:
        for match in _LAWYER_LICENSE_PATTERN.finditer(text):
            value = match.group("value")
            if _valid_lawyer_license(value):
                _append(items, seen, text, "LAWYER_LICENSE_NUMBER", "lawyer-license", 0.99, match.start("value"), match.end("value"))

        if "号" in text:
            for pattern in (
                _POLICY_BRACKET_PATTERN,
                _POLICY_ORDER_PATTERN,
                _POLICY_ANNOUNCEMENT_PATTERN,
            ):
                for match in pattern.finditer(text):
                    start, end = match.span("value")
                    start = _strip_policy_leading_words(text, start, end)
                    if "仲" in text[start:end]:
                        continue  # arbitration case numbers (京劳人仲字〔2023〕第123号) are CASE_NUMBER
                    _append(items, seen, text, "POLICY_DOCUMENT_NUMBER", "policy-number", 0.97, start, end)

        if ":" in text or "：" in text:
            for match in _OTHER_NUMBER_PATTERN.finditer(text):
                start, end = _trim_span(text, *match.span("value"))
                end = _cut_unmatched_bracket(text, start, end)
                if re.match(r"^\s*[：:]", text[end : end + 4]):
                    trail_label = re.search(r"(?<=[0-9A-Za-z])[\u4e00-\u9fff]{2,12}$", text[start:end])
                    if trail_label and not trail_label.group(0).endswith("号"):
                        end = start + trail_label.start()
                value = text[start:end]
                if _valid_other_number(value):
                    _append(items, seen, text, "OTHER_NUMBER", "other-number", 0.94, start, end)

        if "发票号码" in text or "电子发票" in text:
            for match in re.finditer(r"(?<!\d)\d{20}(?!\d)", text):
                s, e = match.span()
                window = text[max(0, s - 60) : min(len(text), e + 60)]
                if "发票号码" in window or "电子发票" in window:
                    _append(items, seen, text, "OTHER_NUMBER", "other-number", 0.95, s, e)

        if ":" in text or "：" in text:
            occupied_times: list[tuple[int, int]] = []
            for match in _TIME_RANGE_PATTERN.finditer(text):
                start, end = _trim_span(text, *match.span("value"))
                if _valid_time_context(text, start, end):
                    _append(items, seen, text, "TIME", "clock-time", 0.94, start, end)
                    occupied_times.append((start, end))
            for match in _TIME_PATTERN.finditer(text):
                start, end = _trim_span(text, *match.span("value"))
                if any(left <= start and end <= right for left, right in occupied_times):
                    continue
                if _valid_time_context(text, start, end):
                    _append(items, seen, text, "TIME", "clock-time", 0.92, start, end)

    if "." in text:
        for match in _FILE_NAME_PATTERN.finditer(text):
            start, end = match.span("value")
            if _valid_file_name_context(text, start):
                _append(items, seen, text, "FILE_NAME", "file-name", 0.93, start, end)

    if "名称" in text and (":" in text or "：" in text):
        for match in _PROJECT_PATTERN.finditer(text):
            start, end = _project_value_span(text, *match.span("value"))
            value = text[start:end]
            if value not in _EMPTY_PROJECT_VALUES and not _looks_like_field_label(value):
                _append(items, seen, text, "PROJECT_NAME", "structured-project", 0.96, start, end)

    for pattern in (_HONORIFIC_LABEL_PATTERN, _HONORIFIC_SUFFIX_PATTERN):
        for match in pattern.finditer(text):
            _append(items, seen, text, "JOB_TITLE", "honorific", 0.92, *match.span("value"))

    for pattern in (_JOB_TITLE_PATTERN, _JOB_TITLE_VERB_PATTERN):
        for match in pattern.finditer(text):
            _append(items, seen, text, "JOB_TITLE", "job-title", 0.94, *match.span("value"))

    if "《" in text or "〈" in text or "＜" in text or "«" in text or "‹" in text or "<<" in text:
        for match in _LEGAL_REGULATION_PATTERN.finditer(text):
            title = match.group("title")
            if _is_policy_document_title(title):
                _append(items, seen, text, "POLICY_DOCUMENT", "policy-document", 0.94, *match.span("value"))
            if _is_legal_title(title):
                _append(items, seen, text, "LEGAL_REGULATION", "legal-regulation", 0.95, *match.span("value"))

    return items


def _append(
    items: list[EntityItem],
    seen: set[tuple[str, int, int]],
    text: str,
    entity_type: str,
    source: str,
    confidence: float,
    start: int,
    end: int,
) -> None:
    key = (entity_type, start, end)
    if start < 0 or end <= start or key in seen:
        return
    seen.add(key)
    items.append(
        EntityItem(
            id="",
            original_text=text[start:end],
            redacted_text="",
            entity_type=entity_type,
            source=source,
            confidence=confidence,
            start=start,
            end=end,
        )
    )


_LAWYER_MAX_YEAR = datetime.now().year + 1


def _valid_lawyer_license(value: str) -> bool:
    digits = value.translate(_FULLWIDTH_DIGITS)
    if not re.fullmatch(r"1\d{16}", digits):
        return False
    year = int(digits[5:9])
    category = digits[9]
    sex = digits[10]
    sequence = digits[11:]
    return (
        1980 <= year <= _LAWYER_MAX_YEAR
        and category in "123456789"
        and sex in "01"
        and sequence != "000000"
    )


def _strip_policy_leading_words(text: str, start: int, end: int) -> int:
    value = text[start:end]
    bracket_at = min(
        (
            index
            for index in (
                value.find("〔"),
                value.find("﹝"),
                value.find("［"),
                value.find("["),
                value.find("令"),
                value.find("公告"),
            )
            if index >= 0
        ),
        default=len(value),
    )
    cuts = [
        value.rfind(prefix, 0, bracket_at) + len(prefix)
        for prefix in _POLICY_LEADING_WORDS
        if value.rfind(prefix, 0, bracket_at) >= 0
    ]
    offset = max(cuts, default=0)
    conn_m = re.match(r"^(?:号?(?:以及|及|和|与|或|并)|[的在由按依见系为]+)+", value[offset:bracket_at])
    if conn_m:
        offset += conn_m.end()
    return start + offset


def _valid_other_number(value: str) -> bool:
    compact = re.sub(r"\s+", "", value).translate(_FULLWIDTH_DIGITS)
    if not re.search(r"\d", compact):
        return False
    if "〔" in compact or re.search(r"[\[［﹝]\d{4}[\]］﹞]", compact):
        return False
    if re.fullmatch(r"\d{15}|\d{17}[\dXx]", compact):
        return False
    if re.fullmatch(r"[0-9A-HJ-NPQRTUWXY]{18}", compact, re.I):
        return False
    if re.fullmatch(r"\d{4}[-/.]\d{1,2}[-/.]\d{1,2}", compact):
        return False
    return True


def _valid_time_context(text: str, start: int, end: int) -> bool:
    before = text[max(0, start - 12) : start]
    after = text[end : min(len(text), end + 10)]
    context = before + after
    if _TIME_REJECT_CONTEXT.search(context):
        return False
    value = text[start:end].strip()
    if re.match(_DAYPART, value):
        return True
    first_hour = int(re.match(r"\d{1,2}", value).group(0))
    return (
        _TIME_CONTEXT.search(context) is not None
        or re.search(r"(?:19|20)\d{2}[-/.年]\d{1,2}", before) is not None
        or value.startswith("0")
        or first_hour >= 13
    )


def _valid_file_name_context(text: str, start: int) -> bool:
    if start > 0 and text[start - 1] in "/\\@":
        return False
    before = text[max(0, start - 12) : start]
    if re.search(r"(?:https?|ftp)://[^\s]*$", before, re.I):
        return False
    if re.search(r"[A-Za-z]:\\[^\s]*$", before):
        return False
    return True


def _cut_unmatched_bracket(text: str, start: int, end: int) -> int:
    """（招标编号：0711-25OTL08411033）的中标人公示 — the value ends at a closer it never opened."""
    depth = 0
    for i in range(start, end):
        if text[i] in "（(":
            depth += 1
        elif text[i] in "）)":
            if depth == 0:
                return _trim_span(text, start, i)[1]
            depth -= 1
    return end


def _trim_span(text: str, start: int, end: int, trailing: str = " \t") -> tuple[int, int]:
    while start < end and text[start] in " \t":
        start += 1
    while end > start and text[end - 1] in trailing:
        end -= 1
    return start, end


def _project_value_span(text: str, start: int, end: int) -> tuple[int, int]:
    value = text[start:end]
    boundary = _NEXT_INLINE_FIELD_PATTERN.search(value)
    if boundary:
        end = start + boundary.start()
    return _trim_span(text, start, end, trailing="，, ")


def _looks_like_field_label(value: str) -> bool:
    compact = re.sub(r"\s+", "", value)
    if re.fullmatch(r"(?:项目|工程|标段)(?:名称|编号|地点|负责人)?[：:]?", compact):
        return True
    # Empty form rows like「合同金额：」「验收金额：」are labels, not values.
    return bool(re.fullmatch(r"[\u4e00-\u9fffA-Za-z0-9]{2,20}[：:]", compact))


def _is_legal_title(title: str) -> bool:
    # OCR often injects Latin noise / slashes inside book titles (昆/L/明市…).
    compact = re.sub(r"[\s/\\|_\-·.]+", "", title)
    compact = re.sub(r"[A-Za-z]", "", compact)
    if len(compact) < 2:
        return False
    if any(token in compact for token in _INTERNAL_LAW_REJECT):
        return False
    if compact in _COMMON_LAW_TITLES:
        return True
    if not compact.endswith(_LEGAL_SUFFIXES):
        return False
    if any(compact.startswith(prefix) for prefix in _LEGAL_AUTHORITY_PREFIXES):
        return True
    # Departmental measures often drop the full authority prefix in contracts.
    if any(hint in compact for hint in _PUBLIC_LAW_HINTS):
        return True
    # Bare national-law style titles: 《网络安全法》《数据安全法》.
    return compact.endswith(("法", "法典", "条例", "司法解释")) and len(compact) >= 4


_POLICY_DOC_SUFFIXES = (
    "通知",
    "意见",
    "决定",
    "批复",
    "公告",
    "通告",
    "方案",
    "指南",
    "指引",
    "纲要",
    "规划",
    "纪要",
    "函",
)


def _is_policy_document_title(title: str) -> bool:
    compact = re.sub(r"[\s/\\|_\-·.]+", "", title)
    compact = re.sub(r"[A-Za-z]", "", compact)
    if len(compact) < 4:
        return False
    if any(token in compact for token in _INTERNAL_LAW_REJECT):
        return False
    if not compact.endswith(_POLICY_DOC_SUFFIXES):
        return False
    return (
        "关于" in compact
        or any(compact.startswith(prefix) for prefix in _LEGAL_AUTHORITY_PREFIXES)
        or any(hint in compact for hint in _PUBLIC_LAW_HINTS)
    )
