from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import replace

from .lexicon import get_lexicon, restore_mapping, token_aliases
from .models import RedactionMap


PLACEHOLDER_PATTERN = re.compile(
    r"(?:【[^【】\r\n]{1,48}\d+】|\{\{[^{}\r\n]{1,64}\d+\}\})"
)


def restore_text(redacted_text: str, redaction_map: RedactionMap | None = None) -> str:
    replacements = (
        token_replacements_from_map(redacted_text, redaction_map)
        if redaction_map is not None
        else token_replacements(redacted_text, restore_mapping(None))
    )
    return _apply_replacements(redacted_text, replacements)


def token_replacements(text, mapping):
    keys = sorted((key for key in mapping if key), key=len, reverse=True)
    if not keys: return []
    pattern = re.compile("|".join(re.escape(key) for key in keys))
    return [(m.start(), m.end(), mapping[m.group()]) for m in pattern.finditer(text)]


def token_replacements_from_map(text: str, redaction_map: RedactionMap):
    """Restore repeated alias tokens by their original document occurrence."""
    originals: dict[str, list[str]] = defaultdict(list)
    alias_to_token: dict[str, str] = {}
    for item in sorted(redaction_map.items, key=lambda value: (value.start, value.end)):
        if (
            item.redacted_text
            and item.original_text
            and item.redacted_text != item.original_text
        ):
            aliases = token_aliases(item.redacted_text)
            canonical = next((token for token in aliases if token.startswith("{{")), aliases[0])
            originals[canonical].append(item.original_text)
            for token in aliases:
                alias_to_token[token] = canonical
    keys = sorted(alias_to_token, key=len, reverse=True)
    if not keys:
        return []
    pattern = re.compile("|".join(re.escape(key) for key in keys))
    indexes: dict[str, int] = defaultdict(int)
    replacements = []
    for match in pattern.finditer(text):
        token = alias_to_token[match.group()]
        values = originals[token]
        index = indexes[token]
        indexes[token] += 1
        if index < len(values):
            replacement = values[index]
        elif len(set(values)) == 1:
            replacement = values[0]
        else:
            continue
        replacements.append((match.start(), match.end(), replacement))
    return replacements


def replace_tokens_once(text, mapping):
    return _apply_replacements(text, token_replacements(text, mapping))


def restoration_status(text: str, redaction_map: RedactionMap) -> dict[str, object]:
    """Report whether every intact placeholder in text has an exact local replacement."""
    replacements = token_replacements_from_map(text, redaction_map)
    replaced_spans = {(start, end) for start, end, _replacement in replacements}
    placeholders = list(PLACEHOLDER_PATTERN.finditer(text or ""))
    unmatched = [
        match.group(0)
        for match in placeholders
        if (match.start(), match.end()) not in replaced_spans
    ]
    return {
        "complete": not unmatched,
        "placeholder_count": len(placeholders),
        "applied_count": len(replacements),
        "unmatched_count": len(unmatched),
        "unmatched_tokens": list(dict.fromkeys(unmatched)),
    }


def require_complete_restoration(text: str, redaction_map: RedactionMap) -> dict[str, object]:
    status = restoration_status(text, redaction_map)
    if status["unmatched_count"]:
        raise ValueError(
            f"检测到 {status['unmatched_count']} 个占位符不在当前账号的映射表里；"
            "为避免生成不完整还原稿，本次操作已中止。"
        )
    return status


def with_account_lexicon(redaction_map: RedactionMap | None, source_file: str) -> RedactionMap:
    """Every placeholder the account ever issued restores, whichever file it came
    from; a document's own map, when given, still decides how its tokens read
    (one placeholder spelled two ways inside that document)."""
    base = redaction_map or RedactionMap(source_file=source_file)
    known = {alias for item in base.items for alias in token_aliases(item.redacted_text)}
    known_originals = {str(item.original_text or "") for item in base.items if item.original_text}
    extra = [
        item
        for item in get_lexicon().to_map(source_file).items
        if not known.intersection(token_aliases(item.redacted_text))
        and str(item.original_text or "") not in known_originals
    ]
    return replace(base, items=[*base.items, *extra])


def _apply_replacements(text, replacements):
    parts, cursor = [], 0
    for start, end, replacement in replacements:
        parts.extend([text[cursor:start], replacement])
        cursor = end
    parts.append(text[cursor:])
    return "".join(parts)


def applied_restore_map(
    source_file: str, redacted_text: str, redaction_map: RedactionMap | None = None
) -> RedactionMap:
    if redaction_map is not None:
        items_by_canonical: dict[str, list] = defaultdict(list)
        alias_to_token: dict[str, str] = {}
        for item in sorted(redaction_map.items, key=lambda value: (value.start, value.end)):
            if (
                item.redacted_text
                and item.original_text
                and item.redacted_text != item.original_text
            ):
                aliases = token_aliases(item.redacted_text)
                canonical = next((token for token in aliases if token.startswith("{{")), aliases[0])
                items_by_canonical[canonical].append(item)
                for token in aliases:
                    alias_to_token[token] = canonical
        keys = sorted(alias_to_token, key=len, reverse=True)
        if not keys or not redacted_text:
            return RedactionMap(source_file=source_file, items=[])
        pattern = re.compile("|".join(re.escape(key) for key in keys))
        indexes: dict[str, int] = defaultdict(int)
        found = []
        used_ids: set[str] = set()
        for match in pattern.finditer(redacted_text):
            matched_token = match.group(0)
            canonical = alias_to_token[matched_token]
            candidates = items_by_canonical[canonical]
            index = indexes[canonical]
            indexes[canonical] += 1
            if index < len(candidates):
                base_item = candidates[index]
            elif len({c.original_text for c in candidates}) == 1:
                base_item = candidates[-1]
            else:
                continue
            item_id = base_item.id
            if item_id in used_ids:
                item_id = f"{base_item.id}_{index + 1}"
            used_ids.add(item_id)
            found.append(
                replace(
                    base_item,
                    id=item_id,
                    redacted_text=matched_token,
                    start=match.start(),
                    end=match.end(),
                )
            )
        return RedactionMap(source_file=source_file, items=found)
    items = get_lexicon().items_in(redacted_text)
    if items:
        return RedactionMap(source_file=source_file, items=items)
    return RedactionMap(source_file=source_file)

