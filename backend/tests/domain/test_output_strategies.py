from __future__ import annotations

import random
from dataclasses import replace
from decimal import Decimal

import pytest

from app.domain.models import EntityItem, RedactionMap
from app.domain.redaction_mode import render_text, rendered_replacements
from app.domain.strategies import configure_output_policy, normalize_output_policy, safe_output_name, safe_relative_output_parts
from app.domain.column_rules import normalize_column_rules, compile_header_pattern
from app.domain.restorer import restore_text


def item(original, kind="PHONE", start=0):
    return EntityItem("item", original, "{{电话_0001}}", kind, "manual", 1.0, start, start + len(original))


def rendered(original, strategy, kind="PHONE"):
    mapping = RedactionMap(None, items=[item(original, kind)])
    configure_output_policy(mapping, {"types": {kind: strategy}})
    return render_text(original, mapping.items, "placeholder"), mapping


@pytest.mark.parametrize("strategy,expected,restorable", [
    ({"mode": "placeholder"}, "{{电话_0001}}", True),
    ({"mode": "full"}, "***********", False),
    ({"mode": "partial", "keep_start": 3, "keep_end": 4}, "138****8000", False),
    ({"mode": "keep"}, "13800138000", True),
    ({"mode": "blank"}, "", False),
])
def test_modes_keep_tokens_and_source_offsets(strategy, expected, restorable):
    shown, mapping = rendered("13800138000", strategy)
    assert shown == expected
    assert mapping.items[0].redacted_text == "{{电话_0001}}"
    assert mapping.items[0].end == 11
    assert mapping.restorable is restorable
    restored = RedactionMap.from_dict(mapping.to_dict())
    assert rendered_replacements("13800138000", restored) == [(0, 11, expected)]
    assert restored.to_dict() == mapping.to_dict()


def test_legacy_defaults_clear_policy_and_placeholder_restore():
    shown, mapping = rendered("13800138000", {"mode": "partial", "keep_start": 3})
    assert shown == "138********"
    configure_output_policy(mapping, {})
    token = render_text("13800138000", mapping.items, "placeholder")
    assert restore_text(token, mapping) == "13800138000"
    assert mapping.restorable
    old = mapping.to_dict()
    for field in ("output_policy", "column_rules", "restorable"):
        old.pop(field)
    assert RedactionMap.from_dict(old).output_policy == {}


def test_item_level_output_override_beats_type_strategy():
    mapping = RedactionMap(
        None,
        items=[
            EntityItem("p1", "13800138000", "{{电话_0001}}", "PHONE", "manual", 1.0, 0, 11),
            EntityItem("p2", "13900139000", "{{电话_0002}}", "PHONE", "manual", 1.0, 12, 23),
        ],
    )
    configure_output_policy(
        mapping,
        {
            "types": {"PHONE": {"mode": "full", "mask": "*"}},
            "items": {"{{电话_0001}}": {"mode": "partial", "keep_start": 3, "keep_end": 4, "mask": "*"}},
        },
    )
    assert render_text("13800138000 13900139000", mapping.items, "placeholder") == "138****8000 ***********"
    assert not mapping.restorable


@pytest.mark.parametrize("original,days,expected", [
    ("2024-02-28", 1, "2024-02-29"),
    ("2024年12月31日", 1, "2025年01月01日"),
    ("2025/1/1", -1, "2024/12/31"),
    ("2024.03.01", -1, "2024.02.29"),
    ("0001-01-01", -1, "{{电话_0001}}"),
    ("2024-02/01", 10, "{{电话_0001}}"),
    ("2024-02-30", 10, "{{电话_0001}}"),
])
def test_date_shift_is_deterministic_safe_and_calendar_aware(original, days, expected):
    assert rendered(original, {"mode": "date_shift", "days": days}, "DATE")[0] == expected


@pytest.mark.parametrize("original,multiply,add,expected", [
    ("￥1,234.50元", "1.1", "0", "￥1,357.95元"),
    ("-123.45", "1.1", "0.01", "-135.785"),
    ("USD +10.00", "-2", "1", "USD -19.00"),
    ("(￥10.00元)", "2", "0", "(￥20.00元)"),
    ("￥-10.00", "0", "0", "￥0.00"),
    ("-￥1,234.50元", "1.1", "0", "-￥1,357.95元"),
    ("100万元", "0.01", "0.1", "1.1万元"),
    ("大约一万元", "1.1", "0", "{{电话_0001}}"),
])
def test_money_exact_currency_sign_and_no_silent_rounding(original, multiply, add, expected):
    assert rendered(original, {"mode": "money", "multiply": multiply, "add": add}, "MONEY")[0] == expected


def test_decimal_property_and_unicode_offset_boundaries():
    rng = random.Random(19229)
    for _ in range(200):
        original = f"{rng.randrange(-10**10, 10**10) / 100:.2f}"
        result, _mapping = rendered(original, {"mode": "money", "multiply": "1.125", "add": "0.001"}, "MONEY")
        assert Decimal(result) == Decimal(original) * Decimal("1.125") + Decimal("0.001")
    prefix = "👩‍💻e\u0301\n"
    mapping = RedactionMap(None, items=[item("张 三", "PERSON", len(prefix)), item("13800138000", start=len(prefix) + 4)])
    configure_output_policy(mapping, {"types": {"PERSON": {"mode": "partial", "keep_start": 1}, "PHONE": {"mode": "blank"}}})
    source = prefix + "张 三 13800138000 完"
    assert render_text(source, mapping.items, "placeholder") == prefix + "张 *  完"
    assert rendered("张三", {"mode": "partial", "keep_start": 1, "keep_end": 1}, "PERSON")[0] == "**"


@pytest.mark.parametrize("raw", [[], "full", {"types": []}, {"redact_names": "yes"}, {"evil": 1}, {"types": {"PHONE": []}}, {"types": {"PHONE": {"mode": []}}}, {"types": {"PHONE": {"mode": "partial", "keep_start": True}}}, {"types": {"PHONE": {"mode": "partial", "keep_end": -1}}}, {"types": {"PERSON": {"mode": "date_shift", "days": 1}}}, {"types": {"DATE": {"mode": "date_shift", "days": "1"}}}, {"types": {"MONEY": {"mode": "money", "multiply": "NaN"}}}, {"types": {"MONEY": {"mode": "money", "add": "1e999999999"}}}, {"types": {"MONEY": {"mode": "money", "multiply": 1.1}}}, {"types": {"PHONE": {"mode": "full", "mask": "\n"}}}, {"types": {"PHONE": {"mode": "keep", "extra": True}}}, {"types": {"NOT_A_FIELD": {"mode": "keep"}}},
])
def test_policy_rejects_invalid_or_ambiguous_input(raw):
    with pytest.raises(ValueError):
        normalize_output_policy(raw)


def rule(**extra):
    return {"action": "redact", "header": {"match": "literal", "pattern": "手机号"}, "entity_type": "PHONE", **extra}


@pytest.mark.parametrize("pattern", ["(a+)+$", "(a|aa)+$", "a*a*$", r"(a)\1", "(?=a)a", "a{999999999}", "[", "(" * 128])
def test_header_regex_rejects_redos_and_invalid_syntax(pattern):
    with pytest.raises(ValueError):
        normalize_column_rules([rule(header={"match": "regex", "pattern": pattern})])


def test_header_languages_and_scoped_rule_validation():
    for kind, pattern in (("literal", "手机号"), ("wildcard", "*号"), ("regex", "(?:手机|联系)号")):
        assert compile_header_pattern(kind, pattern)("手机号")
        assert not compile_header_pattern(kind, pattern)("项目名称")
    for bad in (None, [], True, "1"):
        with pytest.raises(ValueError):
            normalize_column_rules([rule(start_row=bad)])
    for bad in (rule(action=[]), rule(header=[]), rule(sheets="客户"), rule(start_row=1), rule(end_row=1), rule(entity_type="BOGUS")):
        with pytest.raises(ValueError):
            normalize_column_rules([bad])


def test_opaque_names_and_relative_path_safety():
    names = {safe_output_name("张三_13800138000.xlsx", "placeholder", ".xlsx", {"redact_names": True}) for _ in range(1000)}
    assert len(names) == 1000
    assert all("张三" not in name and "13800138000" not in name and name.endswith("_脱敏.xlsx") for name in names)
    parts = safe_relative_output_parts("客户张三/13800138000/合同.xlsx", redact_names=True)
    assert len(parts) == 3 and parts[-1].endswith(".xlsx")
    assert not any("张三" in part or "13800138000" in part for part in parts)
    for path in ("../x", "a/../x", "/tmp/x", "a\\x", "C:/x", "a//x", "a/./x"):
        with pytest.raises(ValueError):
            safe_relative_output_parts(path, redact_names=True)
