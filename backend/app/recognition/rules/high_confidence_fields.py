"""Conservative detectors for optional structured fields.

These fields are intentionally recognized from validated syntax rather than an
open-ended NER model.  Precision is preferred over recall: bare domains and
unlabelled dotted numbers, for example, are not treated as sensitive values.
"""

from __future__ import annotations

import ipaddress
import re
from urllib.parse import urlsplit

from ...domain.models import EntityItem


_IPV4_CANDIDATE = re.compile(
    r"(?<![A-Za-z0-9.])(?:\d{1,3}\.){3}\d{1,3}(?![A-Za-z0-9]|\.\d)"
)
_IPV6_CANDIDATE = re.compile(
    r"(?<![A-Za-z0-9:])[0-9A-Fa-f:]{2,45}(?![A-Za-z0-9:])"
)
_IP_CONTEXT_LABEL = re.compile(
    r"(?:"
    r"IP(?:v[46])?(?:地址)?|IPv[46](?:地址)?|"
    r"内网(?:IP|地址)?|外网(?:IP|地址)?|"
    r"源IP|目的IP|目标IP|"
    r"主机(?:IP|地址)?|服务器(?:IP|地址)?|"
    r"网关(?:地址)?|DNS(?:服务器)?(?:地址)?|"
    r"监听地址|绑定地址|客户端地址|服务端地址"
    r")",
    re.I,
)
_IP_CONTEXT_FILLER = re.compile(
    r"(?:(?:备用|主用|备份|候选)|[\s:=：为是分别包括包含含、，,/及和或至~\-→0-9.])*"
)
_IP_RIGHT_CONTEXT = re.compile(
    r"^\s*(?:为|是)?\s*(?:该|本)?"
    r"(?:IP(?:v[46])?(?:地址)?|内网地址|外网地址|主机地址|服务器地址)"
    r"(?![A-Za-z0-9])",
    re.I,
)

_PLATE_PREFIX = "京津沪渝冀豫云辽黑湘皖鲁新苏浙赣鄂桂甘晋蒙陕吉闽贵粤青藏川宁琼使领"
_LICENSE_PLATE_PATTERN = re.compile(
    rf"(?<![{_PLATE_PREFIX}A-HJ-NP-Z0-9])"
    rf"(?:"
    rf"[{_PLATE_PREFIX}][A-HJ-NP-Z](?:[DF][A-HJ-NP-Z0-9]\d{{4}}|\d{{5}}[DF])"
    rf"|"
    rf"[{_PLATE_PREFIX}][A-HJ-NP-Z][A-HJ-NP-Z0-9]{{4}}[A-HJ-NP-Z0-9挂学警港澳]"
    rf")"
    rf"(?![A-HJ-NP-Z0-9挂学警港澳])",
    re.I,
)
_PLATE_CONTEXT_LABEL = re.compile(
    r"(?:新能源车牌|机动车号牌|车辆号牌|车牌号?|号牌|牌照)"
)
_PLATE_CONTEXT_FILLER = re.compile(
    r"^(?:(?:备用|主用|登记为)|[\s:=：为是分别包括包含含、，,/及和或至~\-→0-9.])*$"
)
_PLATE_RIGHT_CONTEXT = re.compile(
    r"^\s*(?:为|是)?\s*(?:该|本)?(?:新能源车牌|机动车号牌|车辆号牌|车牌号?|号牌|牌照)"
)

_POSTAL_CODE_PATTERN = re.compile(
    r"(?<!\d)(?:0[1-7]|1[0-356]|2[0-7]|3[0-6]|4[0-7]|5[1-7]|6[1-7]|7[0-5]|8[013-6])\d{4}(?!\d)"
)
_POSTAL_CONTEXT_LABEL = re.compile(r"(?:邮政编码|邮编|邮码)")
_POSTAL_CONTEXT_FILLER = re.compile(
    r"^(?:(?:写成|填写为|分别为)|[\s:=：为是分别包括包含含、，,/及和或至~\-→0-9.])*$"
)
_POSTAL_RIGHT_CONTEXT = re.compile(
    r"^\s*(?:为|是)?\s*(?:该|本)?(?:邮政编码|邮编|邮码)"
)

_MAC_PATTERN = re.compile(
    r"(?<![0-9A-Fa-f:-])"
    r"[0-9A-Fa-f]{2}(?P<separator>[:-])"
    r"[0-9A-Fa-f]{2}(?P=separator)"
    r"[0-9A-Fa-f]{2}(?P=separator)"
    r"[0-9A-Fa-f]{2}(?P=separator)"
    r"[0-9A-Fa-f]{2}(?P=separator)"
    r"[0-9A-Fa-f]{2}"
    r"(?![0-9A-Fa-f:-])"
)

_URL_CANDIDATE = re.compile(
    r"(?i)(?<![A-Za-z0-9])"
    r"https?://[A-Za-z0-9._~:/?#\[\]@!$&'()*+,;=%-]+"
)
_DOMAIN = re.compile(
    r"(?=.{1,253}\Z)"
    r"(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+"
    r"(?:[A-Za-z]{2,63}|xn--[A-Za-z0-9-]{2,59})"
)
_URL_TRAILING = ".,;:!?)]}，。；！？）】》"


def detect_high_confidence_fields(text: str) -> list[EntityItem]:
    if not text:
        return []

    items: list[EntityItem] = []

    if "://" in text:
        for match in _URL_CANDIDATE.finditer(text):
            start, end = match.span()
            end = _trim_url_end(text, start, end)
            value = text[start:end]
            if _valid_http_url(value):
                _append(items, text, "URL", start, end, "validated-url", 0.995)

    has_hex_sep = ":" in text or "-" in text
    if has_hex_sep:
        for match in _MAC_PATTERN.finditer(text):
            _append(
                items,
                text,
                "MAC",
                match.start(),
                match.end(),
                "validated-mac",
                0.995,
            )

    has_digit = any("0" <= c <= "9" for c in text)
    if has_digit:
        for match in _LICENSE_PLATE_PATTERN.finditer(text):
            if not _has_plate_context(text, match.start(), match.end()):
                continue
            _append(
                items,
                text,
                "LICENSE_PLATE",
                match.start(),
                match.end(),
                "validated-license-plate",
                0.99,
            )

        for match in _POSTAL_CODE_PATTERN.finditer(text):
            if not _has_postal_context(text, match.start(), match.end()):
                continue
            _append(
                items,
                text,
                "POSTAL_CODE",
                match.start(),
                match.end(),
                "validated-postal-code",
                0.995,
            )

        if "." in text:
            for match in _IPV4_CANDIDATE.finditer(text):
                if not _has_ip_context(text, match.start(), match.end()):
                    continue
                try:
                    ipaddress.IPv4Address(match.group(0))
                except ipaddress.AddressValueError:
                    continue
                _append(
                    items,
                    text,
                    "IP",
                    match.start(),
                    match.end(),
                    "validated-ip",
                    0.995,
                )

    if ":" in text:
        for match in _IPV6_CANDIDATE.finditer(text):
            value = match.group(0)
            if value.count(":") < 2 or not _has_ip_context(text, match.start(), match.end()):
                continue
            try:
                ipaddress.IPv6Address(value)
            except ipaddress.AddressValueError:
                continue
            _append(
                items,
                text,
                "IP",
                match.start(),
                match.end(),
                "validated-ip",
                0.995,
            )

    return items


def valid_high_confidence_value(entity_type: str, value: str) -> bool:
    candidate = value.strip()
    if entity_type == "IP":
        candidate = candidate.strip("[]")
        try:
            ipaddress.ip_address(candidate)
            return True
        except ValueError:
            return False
    if entity_type == "LICENSE_PLATE":
        return bool(_LICENSE_PLATE_PATTERN.fullmatch(candidate))
    if entity_type == "POSTAL_CODE":
        return bool(_POSTAL_CODE_PATTERN.fullmatch(candidate))
    if entity_type == "MAC":
        return bool(_MAC_PATTERN.fullmatch(candidate))
    if entity_type == "URL":
        return _valid_http_url(candidate)
    return False


def _has_ip_context(text: str, start: int, end: int) -> bool:
    left = text[max(0, start - 64) : start]
    labels = list(_IP_CONTEXT_LABEL.finditer(left))
    if labels and _IP_CONTEXT_FILLER.fullmatch(left[labels[-1].end() :]):
        return True
    return bool(_IP_RIGHT_CONTEXT.match(text[end : end + 24]))


def _has_plate_context(text: str, start: int, end: int) -> bool:
    left = text[max(0, start - 48) : start]
    labels = list(_PLATE_CONTEXT_LABEL.finditer(left))
    if labels and _PLATE_CONTEXT_FILLER.fullmatch(left[labels[-1].end() :]):
        return True
    return bool(_PLATE_RIGHT_CONTEXT.match(text[end : end + 24]))


def _has_postal_context(text: str, start: int, end: int) -> bool:
    left = text[max(0, start - 48) : start]
    labels = list(_POSTAL_CONTEXT_LABEL.finditer(left))
    if labels and _POSTAL_CONTEXT_FILLER.fullmatch(left[labels[-1].end() :]):
        return True
    return bool(_POSTAL_RIGHT_CONTEXT.match(text[end : end + 24]))


def _valid_http_url(value: str) -> bool:
    try:
        parsed = urlsplit(value)
        if parsed.scheme.lower() not in {"http", "https"} or not parsed.hostname:
            return False
        _ = parsed.port
    except ValueError:
        return False

    hostname = parsed.hostname
    try:
        ipaddress.ip_address(hostname)
        return True
    except ValueError:
        return bool(_DOMAIN.fullmatch(hostname))


def _trim_url_end(text: str, start: int, end: int) -> int:
    while end > start and text[end - 1] in _URL_TRAILING:
        end -= 1
    return end


def _append(
    items: list[EntityItem],
    text: str,
    entity_type: str,
    start: int,
    end: int,
    source: str,
    confidence: float,
) -> None:
    if end <= start:
        return
    key = (entity_type, start, end)
    if any((item.entity_type, item.start, item.end) == key for item in items):
        return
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
