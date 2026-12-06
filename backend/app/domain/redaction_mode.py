"""How a redacted value is written into the output, the same for every file type.

placeholder  the restorable token, e.g. {{人名_0001}}
black_box    each character becomes █ (irreversible)
asterisk     each character becomes * (irreversible)

The redaction map always keeps the tokens, so the lexicon and the mapping table do not depend
on the mode; only what is written into the output changes. Masks keep whitespace and have the
same length as the original, so positions in the output match the source.
"""
from __future__ import annotations

from dataclasses import replace
from typing import Any, Iterable

from ..core.config import is_global_region
from .models import EntityItem, RedactionMap
from .span_contract import validate_map

MODES = ("placeholder", "black_box", "asterisk")
DEFAULT_MODE = "placeholder"
_MASK_CHARACTER = {"black_box": "█", "asterisk": "*"}
FILENAME_SUFFIX = (
    {"placeholder": "redacted", "black_box": "blacked_out", "asterisk": "masked"}
    if is_global_region()
    else {"placeholder": "脱敏", "black_box": "涂黑", "asterisk": "星号脱敏"}
)


def normalize_mode(value: object) -> str:
    mode = str(value or "").strip().lower()
    if mode == "word_placeholder":
        return "placeholder"
    return mode if mode in MODES else DEFAULT_MODE


def is_restorable(mode: object) -> bool:
    return normalize_mode(mode) == "placeholder"


def mask_text(original: str, mode: object) -> str:
    character = _MASK_CHARACTER.get(normalize_mode(mode))
    if character is None:
        raise ValueError("占位符模式没有遮盖字符")
    return "".join(value if value.isspace() else character for value in str(original or ""))


def replacement_for(item: EntityItem, mode: object) -> str:
    if item.rendered_text is not None and item.output_mode is not None:
        return item.rendered_text
    mode = normalize_mode(mode)
    return item.redacted_text if mode == "placeholder" else mask_text(item.original_text, mode)


def rendered_items(items: Iterable[EntityItem], mode: object) -> list[EntityItem]:
    """Copies whose redacted_text is what the output shows, for writers and highlighters."""
    mode = normalize_mode(mode)
    items = list(items)
    if mode == "placeholder" and not any(item.rendered_text is not None for item in items):
        return list(items)
    return [replace(item, redacted_text=replacement_for(item, mode)) for item in items]


def rendered_replacements(text: str, redaction_map: RedactionMap, mode: object = None) -> list[tuple[int, int, str]]:
    """validate_map, then the replacement each item writes under the map's (or the given) mode."""
    validate_map(text, redaction_map)
    mode = normalize_mode(mode if mode is not None else redaction_map.redaction_mode)
    return [(item.start, item.end, replacement_for(item, mode)) for item in redaction_map.items]


def render_text(source: str, items: Iterable[Any], mode: object) -> str:
    """The redacted text for EntityItems or item dicts; items that no longer match are skipped."""
    mode = normalize_mode(mode)
    ordered = sorted((_as_item(value) for value in items), key=lambda value: (value.start, value.end))
    valid = []
    boundary = 0
    for item in ordered:
        if not 0 <= item.start < item.end <= len(source) or source[item.start : item.end] != item.original_text:
            continue
        if item.start < boundary:
            continue
        valid.append(item)
        boundary = item.end
    parts, cursor = [], 0
    for item in valid:
        parts.extend((source[cursor:item.start], replacement_for(item, mode)))
        cursor = item.end
    parts.append(source[cursor:])
    return "".join(parts)


def _as_item(value: Any) -> EntityItem:
    if isinstance(value, EntityItem):
        return value
    return EntityItem(
        id=str(value.get("id") or ""),
        original_text=str(value.get("original_text") or ""),
        redacted_text=str(value.get("redacted_text") or ""),
        entity_type=str(value.get("entity_type") or ""),
        source=str(value.get("source") or ""),
        confidence=float(value.get("confidence") or 0),
        start=int(value.get("start") or 0),
        end=int(value.get("end") or 0),
        rendered_text=value.get("rendered_text"),
        output_mode=value.get("output_mode"),
    )
