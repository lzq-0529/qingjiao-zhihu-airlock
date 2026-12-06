"""Small, bounded header rule language. Matching is performed once per column."""
from __future__ import annotations

import fnmatch
import re
from typing import Any

from .strategies import ENTITY_TYPES, _integer


def compile_header_pattern(kind: str, pattern: str):
    if not isinstance(pattern, str) or not pattern or len(pattern) > 128:
        raise ValueError("表头匹配内容须为 1 到 128 个字符")
    if kind == "literal":
        return lambda text: text == pattern
    if kind == "wildcard":
        # fnmatch's atomic star groups avoid pathological wildcard backtracking.
        compiled = re.compile(fnmatch.translate(pattern))
    elif kind == "regex":
        try:
            from re import _parser, _constants
            tree = _parser.parse(pattern, 0)
            repeats = 0

            def inspect(nodes):
                nonlocal repeats
                for op, value in nodes:
                    if op in {_constants.MAX_REPEAT, _constants.MIN_REPEAT, _constants.POSSESSIVE_REPEAT}:
                        repeats += 1
                        _minimum, maximum, children = value
                        if repeats > 1 or maximum > 1000 and maximum != _constants.MAXREPEAT:
                            raise ValueError("表头正则最多允许一个简单重复，重复上限为 1000")
                        if any(child_op not in {_constants.LITERAL, _constants.NOT_LITERAL, _constants.IN, _constants.ANY, _constants.CATEGORY} for child_op, _ in children):
                            raise ValueError("表头正则不允许重复分组或嵌套重复")
                    elif op is _constants.SUBPATTERN:
                        inspect(value[-1])
                    elif op is _constants.BRANCH:
                        for branch in value[1]:
                            inspect(branch)
                    elif op not in {_constants.LITERAL, _constants.NOT_LITERAL, _constants.IN, _constants.ANY, _constants.AT, _constants.CATEGORY}:
                        raise ValueError("表头正则不支持前后查找、回溯引用或条件表达式")

            inspect(tree)
            compiled = re.compile(pattern)
        except (re.error, OverflowError, RecursionError) as exc:
            raise ValueError("表头正则表达式无效") from exc
    else:
        raise ValueError("表头匹配方式无效")
    return lambda text: len(text) <= 512 and compiled.fullmatch(text) is not None


def normalize_column_rules(raw: Any) -> list[dict[str, Any]]:
    if raw is None:
        return []
    if not isinstance(raw, list) or len(raw) > 100:
        raise ValueError("列规则必须为列表，最多 100 条")
    result = []
    ids = set()
    for index, rule in enumerate(raw):
        if not isinstance(rule, dict) or set(rule) - {"id", "action", "header", "entity_type", "sheets", "header_row", "start_row", "end_row"}:
            raise ValueError("列规则格式无效")
        rule_id = rule.get("id", f"column_{index + 1}")
        if not isinstance(rule_id, str) or not rule_id or len(rule_id) > 100 or rule_id in ids:
            raise ValueError("列规则标识无效或重复")
        ids.add(rule_id)
        action = rule.get("action")
        if not isinstance(action, str) or action not in {"redact", "skip"}:
            raise ValueError("列规则操作无效")
        header = rule.get("header")
        if not isinstance(header, dict) or set(header) != {"match", "pattern"}:
            raise ValueError("列规则表头格式无效")
        if not isinstance(header["match"], str):
            raise ValueError("表头匹配方式无效")
        compile_header_pattern(header["match"], header["pattern"])
        entity_type = rule.get("entity_type", "CUSTOM")
        if not isinstance(entity_type, str) or entity_type not in ENTITY_TYPES:
            raise ValueError("列规则字段类型无效")
        if action == "redact" and "entity_type" not in rule:
            raise ValueError("整列脱敏须指定字段类型")
        sheets = rule.get("sheets", [])
        if not isinstance(sheets, list) or len(sheets) > 100 or any(not isinstance(sheet, str) or not sheet or len(sheet) > 128 for sheet in sheets):
            raise ValueError("列规则工作表范围无效")
        header_row = _integer(rule.get("header_row", 1), "表头行号", 1, 1048576)
        start_row = _integer(rule.get("start_row", header_row + 1), "数据起始行号", 1, 1048576)
        end_row = _integer(rule.get("end_row", 1048576), "数据结束行号", 1, 1048576)
        if start_row <= header_row or end_row < start_row:
            raise ValueError("列规则数据范围须在表头下方，且结束行不早于起始行")
        result.append({"id": rule_id, "action": action, "header": dict(header), "entity_type": entity_type, "sheets": list(dict.fromkeys(sheets)), "header_row": header_row, "start_row": start_row, "end_row": end_row})
    return result
