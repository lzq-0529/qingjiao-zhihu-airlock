"""Span repairs for UIE and ELECTRA on PDF text that OCR did not fully join.

The fine-tune teaches those two models to keep a name or organisation that still
contains a line break or a space. These repairs cover the breaks the model still
returns as a fragment: a suffix left on the next line, a two-character name split
into one character each, markdown stars stuck to a span, and a city in pinyin
labelled as an organisation.
"""

from __future__ import annotations

import re

_HAN = re.compile(r"[\u4e00-\u9fff]")
_GAP = re.compile(r"[ \t]*\n[ \t]*")
_SUFFIXES = (
    "有限责任公司",
    "股份有限公司",
    "有限公司",
    "责任公司",
    "事务所",
    "检察院",
    "法院",
    "公司",
    "银行",
    "分行",
    "支行",
)
# Letterhead pinyin the models tag as an organisation. A real organisation has a
# company suffix, so a bare city name is dropped.
_CITY_PINYIN = frozenset({
    "BEIJING", "SHANGHAI", "TIANJIN", "CHONGQING", "GUANGZHOU", "SHENZHEN",
    "HANGZHOU", "CHENGDU", "WUHAN", "NANJING", "KUNMING", "XIAN", "XIAN",
    "DALIAN", "QINGDAO", "SUZHOU", "NINGBO", "XIAMEN", "CHANGSHA", "ZHENGZHOU",
    "JINAN", "HEFEI", "FUZHOU", "NANCHANG", "SHIJIAZHUANG", "TAIYUAN", "HOHHOT",
    "SHENYANG", "CHANGCHUN", "HARBIN", "HAIKOU", "NANNING", "GUIYANG", "KUNMING",
    "LHASA", "LANZHOU", "XINING", "YINCHUAN", "URUMQI", "URUMCHI",
})


def repair_ocr(text: str, spans: list[tuple[int, int, str, float]]) -> list[tuple[int, int, str, float]]:
    items = [list(span) for span in spans]
    _strip_edges(text, items)
    _extend_suffix(text, items)
    _extend_split_person(text, items)
    _drop_city_pinyin(text, items)
    return [tuple(span) for span in items if span[0] < span[1]]


def _occupied(items: list[list], start: int, end: int, skip: int) -> bool:
    return any(i != skip and not (end <= item[0] or start >= item[1]) for i, item in enumerate(items))


def _strip_edges(text: str, items: list[list]) -> None:
    for item in items:
        start, end = item[0], item[1]
        while start < end and text[start] in "* \t":
            start += 1
        while end > start and text[end - 1] in "* \t":
            end -= 1
        item[0], item[1] = start, end


def _extend_suffix(text: str, items: list[list]) -> None:
    for index, item in enumerate(items):
        if item[2] != "ORGANIZATION":
            continue
        rest = text[item[1] :]
        matched = _GAP.match(rest) or re.match(r"[ \t]+", rest)
        if not matched:
            continue
        tail = rest[matched.end() :]
        suffix = next((name for name in _SUFFIXES if tail.startswith(name)), "")
        if not suffix:
            continue
        end = item[1] + matched.end() + len(suffix)
        if _occupied(items, item[1], end, index):
            continue
        item[1] = end


def _extend_split_person(text: str, items: list[list]) -> None:
    for index, item in enumerate(items):
        if item[2] != "PERSON":
            continue
        value = text[item[0] : item[1]]
        if len(_HAN.findall(value)) != 1:
            continue
        forward = _GAP.match(text[item[1] :])
        if forward:
            # One character only. Two would swallow the next word (韩 / 昕并未 → 昕并).
            han = re.match(r"[\u4e00-\u9fff]", text[item[1] + forward.end() :])
            if han:
                end = item[1] + forward.end() + han.end()
                if not _occupied(items, item[1], end, index) and 2 <= len(_HAN.findall(text[item[0] : end])) <= 4:
                    item[1] = end
                    continue
        backward = re.search(r"[\u4e00-\u9fff][ \t]*\n[ \t]*$", text[: item[0]])
        if not backward:
            continue
        start = backward.start()
        if _occupied(items, start, item[0], index):
            continue
        if 2 <= len(_HAN.findall(text[start : item[1]])) <= 4:
            item[0] = start


def _drop_city_pinyin(text: str, items: list[list]) -> None:
    kept = []
    for item in items:
        value = re.sub(r"[^A-Za-z]", "", text[item[0] : item[1]]).upper()
        if item[2] == "ORGANIZATION" and value in _CITY_PINYIN:
            continue
        kept.append(item)
    items[:] = kept
