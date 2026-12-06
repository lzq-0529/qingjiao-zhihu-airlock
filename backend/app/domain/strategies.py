"""Validated, persisted output decisions; source offsets and tokens never change."""
from __future__ import annotations

import re
import secrets
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation, localcontext
from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Any

from .field_registry import FIELD_REGISTRY

if TYPE_CHECKING:
    from .models import EntityItem, RedactionMap

OUTPUT_MODES = frozenset({"placeholder", "full", "partial", "keep", "blank", "date_shift", "money"})
ENTITY_TYPES = frozenset(field.code for field in FIELD_REGISTRY) | {"CUSTOM"}
_DATE = re.compile(r"(?P<year>\d{4})(?P<sep>[-/.年])(?P<month>\d{1,2})(?P<sep2>[-/.月])(?P<day>\d{1,2})(?P<end>日?)")
_MONEY = re.compile(r"(?P<lead_sign>[+-]?)(?P<prefix>(?:人民币|RMB|CNY|USD|HKD|[¥￥$€£])?\s*)(?P<sign>[+-]?)(?P<number>\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)(?P<suffix>\s*(?:元|万元|亿元|美元|港元|人民币)?)", re.IGNORECASE)


def _integer(value: Any, name: str, low: int, high: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise ValueError(f"{name}必须为 {low} 到 {high} 之间的整数")
    return value


def _decimal(value: Any, name: str) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"[+-]?\d{1,20}(?:\.\d{1,12})?", value):
        raise ValueError(f"{name}必须为十进制字符串")
    try:
        parsed = Decimal(value)
    except InvalidOperation as exc:
        raise ValueError(f"{name}格式无效") from exc
    if not parsed.is_finite() or abs(parsed) > Decimal("1000000000000") or parsed.as_tuple().exponent < -12:
        raise ValueError(f"{name}超出允许范围")
    return str(parsed)


def _validate_strategy(strategy: Any, entity_type: str | None = None) -> dict[str, Any]:
    if not isinstance(strategy, dict):
        raise ValueError("字段输出策略必须为对象")
    mode = strategy.get("mode")
    if not isinstance(mode, str) or mode not in OUTPUT_MODES:
        raise ValueError("字段输出方式无效")
    keys = {"mode"}
    result: dict[str, Any] = {"mode": mode}
    if mode in {"full", "partial"}:
        keys.add("mask")
        mask = strategy.get("mask", "*")
        if not isinstance(mask, str) or len(mask) != 1 or mask.isspace() or not mask.isprintable() or mask in {"/", "\\", "<", ">", "&"}:
            raise ValueError("遮盖字符必须为一个可见字符")
        result["mask"] = mask
    if mode == "partial":
        keys.update({"keep_start", "keep_end"})
        result["keep_start"] = _integer(strategy.get("keep_start", 0), "保留开头字符数", 0, 1000)
        result["keep_end"] = _integer(strategy.get("keep_end", 0), "保留结尾字符数", 0, 1000)
    if mode == "date_shift":
        if entity_type is not None and entity_type != "DATE":
            raise ValueError("日期偏移只适用于日期字段")
        keys.add("days")
        result["days"] = _integer(strategy.get("days"), "日期偏移天数", -36500, 36500)
    if mode == "money":
        if entity_type is not None and entity_type != "MONEY":
            raise ValueError("金额变换只适用于金额字段")
        keys.update({"multiply", "add"})
        result["multiply"] = _decimal(strategy.get("multiply", "1"), "金额倍数")
        result["add"] = _decimal(strategy.get("add", "0"), "金额偏移")
    if set(strategy) - keys:
        raise ValueError("字段输出策略包含不支持的参数")
    return result


def normalize_output_policy(raw: Any) -> dict[str, Any]:
    if raw is None:
        return {}
    if not isinstance(raw, dict) or set(raw) - {"types", "items", "redact_names"}:
        raise ValueError("输出策略格式无效")
    types = raw.get("types", {})
    if not isinstance(types, dict) or len(types) > 100:
        raise ValueError("字段输出策略格式无效")
    raw_items = raw.get("items", {})
    if not isinstance(raw_items, dict) or len(raw_items) > 5000:
        raise ValueError("单字段输出策略格式无效")
    names = raw.get("redact_names", False)
    if not isinstance(names, bool):
        raise ValueError("文件名脱敏选项必须为布尔值")
    normalized: dict[str, Any] = {}
    for entity_type, strategy in types.items():
        if not isinstance(entity_type, str) or (
            entity_type not in ENTITY_TYPES
            and not re.fullmatch(r"CUSTOM_[A-Z0-9_]{1,40}", entity_type)
        ):
            raise ValueError("输出策略包含未知字段类型")
        normalized[entity_type] = _validate_strategy(strategy, entity_type)
    normalized_items: dict[str, Any] = {}
    for item_key, strategy in raw_items.items():
        if not isinstance(item_key, str) or not (1 <= len(item_key.strip()) <= 500):
            raise ValueError("单字段输出策略键名无效")
        normalized_items[item_key] = _validate_strategy(strategy, None)
    if not normalized and not normalized_items and not names:
        return {}
    out: dict[str, Any] = {"types": normalized, "redact_names": names}
    if normalized_items:
        out["items"] = normalized_items
    return out


def _shift_date(original: str, days: int) -> str | None:
    match = _DATE.fullmatch(original)
    if not match:
        return None
    groups = match.groupdict()
    # Reject mixed separators instead of quietly changing an unrecognised value.
    if (groups["sep"], groups["sep2"]) not in {(x, x) for x in "-/."} | {("年", "月")}:
        return None
    try:
        shifted = date(int(groups["year"]), int(groups["month"]), int(groups["day"])) + timedelta(days=days)
    except (ValueError, OverflowError):
        return None
    month = str(shifted.month).zfill(len(groups["month"]))
    day = str(shifted.day).zfill(len(groups["day"]))
    return f"{shifted.year:04d}{groups['sep']}{month}{groups['sep2']}{day}{groups['end']}"


def _transform_money(original: str, strategy: dict[str, Any]) -> str | None:
    accounting = original.startswith("(") and original.endswith(")")
    body = original[1:-1] if accounting else original
    match = _MONEY.fullmatch(body)
    if not match or len(match["number"]) > 100:
        return None
    if match["lead_sign"] and match["sign"] or accounting and (match["lead_sign"] or match["sign"]):
        return None
    with localcontext() as context:
        context.prec = 160
        number = Decimal(match["number"].replace(",", ""))
        original_sign = match["lead_sign"] or match["sign"]
        if accounting or original_sign == "-":
            number = -number
        result = number * Decimal(strategy["multiply"]) + Decimal(strategy["add"])
        places = len(match["number"].split(".")[1]) if "." in match["number"] else 0
        # Decimal arithmetic is exact; never round away a non-zero digit.
        rendered = format(abs(result), "f")
        if "." in rendered:
            whole, fraction = rendered.split(".")
            fraction = fraction.rstrip("0").ljust(places, "0")
            rendered = whole + ("." + fraction if fraction else "")
        elif places:
            rendered += "." + "0" * places
        if "," in match["number"]:
            whole, dot, fraction = rendered.partition(".")
            rendered = format(int(whole), ",") + dot + fraction
        sign = "-" if result < 0 else "+" if original_sign == "+" else ""
        if accounting and result < 0:
            return f"({match['prefix']}{rendered}{match['suffix']})"
        return f"{sign}{match['prefix']}{rendered}{match['suffix']}" if match["lead_sign"] else f"{match['prefix']}{sign}{rendered}{match['suffix']}"


def strategy_replacement(item: EntityItem, strategy: dict[str, Any]) -> tuple[str, str]:
    mode, original = strategy["mode"], item.original_text
    if mode == "placeholder":
        return item.redacted_text, mode
    if mode == "keep":
        return original, mode
    if mode == "blank":
        return "", mode
    if mode in {"full", "partial"}:
        start = strategy.get("keep_start", 0) if mode == "partial" else 0
        end = strategy.get("keep_end", 0) if mode == "partial" else 0
        # Overlapping visible ends must not disclose a short complete value.
        if start + end >= len(original):
            start = end = 0
        return "".join(ch if index < start or index >= len(original) - end or ch.isspace() else strategy["mask"] for index, ch in enumerate(original)), mode
    rendered = _shift_date(original, strategy["days"]) if mode == "date_shift" else _transform_money(original, strategy)
    # Unparseable dates/money remain safely tokenised and are not silently left clear.
    return (rendered, mode) if rendered is not None else (item.redacted_text, "placeholder")


def configure_output_policy(redaction_map: RedactionMap, raw: Any) -> None:
    policy = normalize_output_policy(raw)
    redaction_map.output_policy = policy
    strategies = policy.get("types", {})
    item_strategies = policy.get("items", {})
    items = []
    for item in redaction_map.items:
        chosen = (
            item_strategies.get(item.id)
            or item_strategies.get(item.redacted_text)
            or item_strategies.get(item.original_text)
            or strategies.get(item.entity_type)
        )
        if chosen and chosen.get("mode") == "date_shift" and item.entity_type != "DATE":
            chosen = strategies.get(item.entity_type)
        if chosen and chosen.get("mode") == "money" and item.entity_type != "MONEY":
            chosen = strategies.get(item.entity_type)
        if chosen:
            rendered, mode = strategy_replacement(item, chosen)
            items.append(replace(item, rendered_text=rendered, output_mode=mode))
        else:
            items.append(replace(item, rendered_text=None, output_mode=None))
    redaction_map.items = items


def map_is_restorable(redaction_map: RedactionMap) -> bool:
    if redaction_map.regions and any(region.confirmed and not region.redaction_disabled for region in redaction_map.regions):
        return False
    return all(
        item.output_mode in {"placeholder", "keep"} if item.output_mode else redaction_map.redaction_mode == "placeholder"
        for item in redaction_map.items
    )


def safe_output_name(filename: str, mode: str, suffix: str, policy: dict[str, Any] | None = None) -> str:
    from .redaction_mode import FILENAME_SUFFIX, normalize_mode
    if not isinstance(filename, str) or not filename or any(ch in filename for ch in "/\\\x00") or filename in {".", ".."}:
        raise ValueError("文件名格式无效")
    if not re.fullmatch(r"\.[A-Za-z0-9]{1,10}", suffix):
        raise ValueError("输出文件扩展名无效")
    if (policy or {}).get("redact_names"):
        stem = "文档_" + secrets.token_hex(8)
    else:
        stem = PurePosixPath(filename).stem
    return f"{stem}_{FILENAME_SUFFIX[normalize_mode(mode)]}{suffix}"


def safe_relative_output_parts(relative: str, *, redact_names: bool) -> tuple[str, ...]:
    """For directory/ZIP exporters: reject traversal before generating opaque names."""
    if not isinstance(relative, str) or not relative or "\\" in relative or "\x00" in relative or re.match(r"^[A-Za-z]:", relative):
        raise ValueError("输出相对路径无效")
    path = PurePosixPath(relative)
    if path.is_absolute() or any(part in {"", ".", ".."} for part in relative.split("/")):
        raise ValueError("输出相对路径无效")
    if not redact_names:
        return path.parts
    return tuple(("目录_" if index < len(path.parts) - 1 else "文档_") + secrets.token_hex(8) + (PurePosixPath(part).suffix if index == len(path.parts) - 1 else "") for index, part in enumerate(path.parts))
