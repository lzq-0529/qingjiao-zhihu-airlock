from __future__ import annotations

import json
import re
import unicodedata
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Iterable, Iterator

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import EntityItem
from ..core.orm import BlacklistEntry, CustomEntityTypeRow, WhitelistEntry


@dataclass(frozen=True)
class CustomTypeSpec:
    id: str
    code: str
    name: str
    definition: str
    examples: tuple[str, ...]
    pattern: str = ""
    enabled: bool = True


@dataclass(frozen=True)
class WhitelistSpec:
    id: str
    value: str
    normalized_value: str
    entity_type: str = "ORGANIZATION"


@dataclass(frozen=True)
class BlacklistSpec:
    id: str
    value: str
    normalized_value: str
    entity_type: str
    field_name: str = ""
    custom_type_id: str = ""


_custom_types: ContextVar[tuple[CustomTypeSpec, ...]] = ContextVar(
    "szzz_custom_entity_types", default=()
)
_whitelist: ContextVar[frozenset[str]] = ContextVar(
    "szzz_redaction_whitelist", default=frozenset()
)
_whitelist_specs: ContextVar[tuple[WhitelistSpec, ...]] = ContextVar(
    "szzz_redaction_whitelist_specs", default=()
)
_blacklist: ContextVar[tuple[BlacklistSpec, ...]] = ContextVar(
    "szzz_redaction_blacklist", default=()
)


_ZERO_WIDTH_RE = re.compile(r"[\u00ad\u200b\u200c\u200e\u200f\u202a-\u202e\u2060-\u206f\ufeff]+")
_BRACKET_VARIANTS: dict[str, str] = {
    "(": r"[(（]",
    "（": r"[(（]",
    ")": r"[)）]",
    "）": r"[)）]",
    "[": r"[\[【]",
    "【": r"[\[【]",
    "]": r"[\]】]",
    "】": r"[\]】]",
    ":": r"[:：]",
    "：": r"[:：]",
}


def normalize_whitelist_value(value: str) -> str:
    cleaned = _ZERO_WIDTH_RE.sub("", str(value or ""))
    normalized = unicodedata.normalize("NFKC", cleaned)
    return re.sub(r"\s+", " ", normalized).strip().casefold()


def compact_whitelist_value(value: str) -> str:
    cleaned = _ZERO_WIDTH_RE.sub("", str(value or ""))
    normalized = unicodedata.normalize("NFKC", cleaned).strip().casefold()
    normalized = re.sub(
        r"(?:(?<=[^\x00-\x7f])\s+|\s+(?=[^\x00-\x7f])|(?<=[()[\]:,])\s+|\s+(?=[()[\]:,])|\r?\n\s*)",
        "",
        normalized,
    )
    return re.sub(r"\s+", " ", normalized).strip()


def _build_literal_pattern(term: str) -> str:
    cleaned = _ZERO_WIDTH_RE.sub("", str(term or "")).strip()
    if not cleaned:
        return ""
    tokens: list[str] = []
    i = 0
    n = len(cleaned)
    while i < n:
        ch = cleaned[i]
        if ch.isspace():
            while i < n and cleaned[i].isspace():
                i += 1
            tokens.append(r"\s+")
            continue
        if ch in _BRACKET_VARIANTS:
            tokens.append(_BRACKET_VARIANTS[ch])
        else:
            tokens.append(re.escape(ch))
        i += 1
        if i < n and not cleaned[i].isspace():
            tokens.append(r"(?:[\u00ad\u200b\u200c\u200e\u200f\u202a-\u202e\u2060-\u206f\ufeff]*|\r?\n[ \t]*)")
    return "".join(tokens)


def parse_examples(raw: str | None) -> tuple[str, ...]:
    try:
        values = json.loads(raw or "[]")
    except json.JSONDecodeError:
        values = []
    if not isinstance(values, list):
        return ()
    return tuple(
        dict.fromkeys(
            str(value).strip()
            for value in values
            if isinstance(value, str) and str(value).strip()
        )
    )


def serialize_examples(values: Iterable[str]) -> str:
    cleaned = list(
        dict.fromkeys(
            str(value).strip()
            for value in values
            if str(value).strip()
        )
    )
    return json.dumps(cleaned, ensure_ascii=False)


def custom_spec_from_row(row: CustomEntityTypeRow) -> CustomTypeSpec:
    return CustomTypeSpec(
        id=row.id,
        code=row.code,
        name=row.name,
        definition=row.definition,
        examples=parse_examples(row.examples_json),
        pattern=row.pattern or "",
        enabled=bool(row.enabled),
    )


def load_custom_types(db: Session, user_id: str, *, include_disabled: bool = False) -> tuple[CustomTypeSpec, ...]:
    stmt = select(CustomEntityTypeRow).where(CustomEntityTypeRow.user_id == user_id)
    if not include_disabled:
        stmt = stmt.where(CustomEntityTypeRow.enabled.is_(True))
    rows = db.scalars(stmt.order_by(CustomEntityTypeRow.created_at)).all()
    return tuple(custom_spec_from_row(row) for row in rows)


def load_whitelist(db: Session, user_id: str) -> frozenset[str]:
    rows = db.scalars(
        select(WhitelistEntry.normalized_value).where(
            WhitelistEntry.user_id == user_id,
            WhitelistEntry.enabled.is_(True),
        )
    ).all()
    return frozenset(str(value) for value in rows if value)


def load_whitelist_specs(db: Session, user_id: str) -> tuple[WhitelistSpec, ...]:
    rows = db.scalars(
        select(WhitelistEntry)
        .where(
            WhitelistEntry.user_id == user_id,
            WhitelistEntry.enabled.is_(True),
        )
        .order_by(WhitelistEntry.created_at.asc())
    ).all()
    specs: list[WhitelistSpec] = []
    for row in rows:
        value = str(row.value or "").strip()
        norm = str(row.normalized_value or "").strip() or normalize_whitelist_value(value)
        if not value or not norm:
            continue
        entity_type = str(row.entity_type or "ORGANIZATION").strip() or "ORGANIZATION"
        specs.append(
            WhitelistSpec(
                id=row.id,
                value=value,
                normalized_value=norm,
                entity_type=entity_type,
            )
        )
    return tuple(specs)


def load_blacklist(db: Session, user_id: str) -> tuple[BlacklistSpec, ...]:
    custom_by_code = {
        spec.code: spec for spec in load_custom_types(db, user_id, include_disabled=True)
    }
    rows = db.scalars(
        select(BlacklistEntry)
        .where(
            BlacklistEntry.user_id == user_id,
            BlacklistEntry.enabled.is_(True),
        )
        .order_by(BlacklistEntry.created_at.asc())
    ).all()
    specs: list[BlacklistSpec] = []
    for row in rows:
        value = str(row.value or "").strip()
        norm = str(row.normalized_value or "").strip() or normalize_whitelist_value(value)
        if not value or not norm:
            continue
        entity_type = str(row.entity_type or "PERSON").strip() or "PERSON"
        custom = custom_by_code.get(entity_type)
        specs.append(
            BlacklistSpec(
                id=row.id,
                value=value,
                normalized_value=norm,
                entity_type=entity_type,
                field_name=custom.name if custom else "",
                custom_type_id=custom.id if custom else "",
            )
        )
    return tuple(specs)


@contextmanager
def bind_user_redaction_config(db: Session, user_id: str) -> Iterator[None]:
    custom_token = _custom_types.set(load_custom_types(db, user_id, include_disabled=True))
    wl_specs = load_whitelist_specs(db, user_id)
    whitelist_token = _whitelist.set(frozenset(spec.normalized_value for spec in wl_specs))
    whitelist_specs_token = _whitelist_specs.set(wl_specs)
    blacklist_token = _blacklist.set(load_blacklist(db, user_id))
    try:
        yield
    finally:
        _blacklist.reset(blacklist_token)
        _whitelist_specs.reset(whitelist_specs_token)
        _whitelist.reset(whitelist_token)
        _custom_types.reset(custom_token)


def active_custom_types(*, only_enabled: bool = True) -> tuple[CustomTypeSpec, ...]:
    items = _custom_types.get()
    if only_enabled:
        return tuple(item for item in items if item.enabled)
    return items


def active_blacklist() -> tuple[BlacklistSpec, ...]:
    return _blacklist.get()


def active_whitelist_specs() -> tuple[WhitelistSpec, ...]:
    return _whitelist_specs.get()


def custom_type_codes() -> frozenset[str]:
    return frozenset(item.code for item in active_custom_types(only_enabled=False))


def custom_type_label(code: str) -> str | None:
    return next((item.name for item in active_custom_types(only_enabled=False) if item.code == code), None)


def _norm_matches(spec_norm: str, normalized: str, compact: str) -> bool:
    if spec_norm == normalized:
        return True
    return bool(compact and compact_whitelist_value(spec_norm) == compact)


def is_custom_example_active(value: str, entity_type: str | None) -> bool:
    if not entity_type:
        return False
    normalized = normalize_whitelist_value(value)
    if not normalized:
        return False
    compact = compact_whitelist_value(value)
    for spec in active_custom_types(only_enabled=True):
        if spec.code != entity_type:
            continue
        for ex in spec.examples:
            ex_norm = normalize_whitelist_value(ex)
            if _norm_matches(ex_norm, normalized, compact):
                return True
        return False
    return False


def is_blacklisted(value: str, entity_type: str | None = None) -> bool:
    normalized = normalize_whitelist_value(value)
    if not normalized:
        return False
    compact = compact_whitelist_value(value)
    bl_matches = [
        item for item in _blacklist.get() if _norm_matches(item.normalized_value, normalized, compact)
    ]
    if not bl_matches:
        return False
    if not entity_type:
        return True
    if any(item.entity_type == entity_type for item in bl_matches):
        return True
    # If the opposite whitelist has a matching entry for this exact entity_type, then for this
    # entity_type it belongs to the whitelist, not the blacklist.
    wl_matches = [
        spec for spec in _whitelist_specs.get() if _norm_matches(spec.normalized_value, normalized, compact)
    ]
    if any(spec.entity_type == entity_type for spec in wl_matches):
        return False
    return not wl_matches


def is_whitelisted(value: str, entity_type: str | None = None) -> bool:
    normalized = normalize_whitelist_value(value)
    if not normalized:
        return False
    compact = compact_whitelist_value(value)
    bl_matches = [
        item for item in _blacklist.get() if _norm_matches(item.normalized_value, normalized, compact)
    ]
    wl_specs = _whitelist_specs.get()
    wl_matches = [
        spec for spec in wl_specs if _norm_matches(spec.normalized_value, normalized, compact)
    ]
    if not wl_matches:
        # Fallback for direct _whitelist ContextVar in legacy unit tests
        wl_raw = _whitelist.get()
        if not wl_raw or bl_matches:
            return False
        return normalized in wl_raw or bool(
            compact and any(compact_whitelist_value(w) == compact for w in wl_raw)
        )
    if not entity_type:
        # Without entity_type, whitelisted if no same-type blacklist entry overrides all whitelist types
        bl_types = {item.entity_type for item in bl_matches}
        return any(spec.entity_type not in bl_types for spec in wl_matches)
    if any(item.entity_type == entity_type for item in bl_matches):
        return False
    if any(spec.entity_type == entity_type for spec in wl_matches):
        return True
    # When there is no cross-type blacklist entry for this term, a whitelist entry skips recognizer
    # hits regardless of minor model type differences (e.g. ORGANIZATION vs ORGANIZATION_ABBR).
    return len(bl_matches) == 0


def filter_whitelisted(items: Iterable[EntityItem]) -> list[EntityItem]:
    item_list = list(items)
    if not item_list:
        return []
    # Fast-path when neither whitelist nor blacklist is active.
    if not _whitelist_specs.get() and not _whitelist.get() and not _blacklist.get():
        return item_list
    # Spans where a non-blacklist recognizer identified an entity whose (value, entity_type)
    # is explicitly whitelisted should also suppress any cross-type blacklist fallback
    # or nested sub-entity on that span.
    whitelisted_spans: list[tuple[int, int]] = [
        (item.start, item.end)
        for item in item_list
        if item.source != "blacklist" and is_whitelisted(item.original_text, item.entity_type)
    ]
    result: list[EntityItem] = []
    for item in item_list:
        if item.source == "blacklist":
            if is_whitelisted(item.original_text, item.entity_type):
                continue
            if any(
                item.start < w_end and w_start < item.end
                for w_start, w_end in whitelisted_spans
            ):
                continue
            result.append(item)
            continue
        if is_whitelisted(item.original_text, item.entity_type):
            continue
        if item.source != "manual" and any(
            w_start <= item.start and item.end <= w_end
            for w_start, w_end in whitelisted_spans
        ):
            continue
        result.append(item)
    return result


_DIGIT_CHARS = frozenset("0123456789０１２３４５６７８９")
_CN_NUM_PREFIX_CHARS = _DIGIT_CHARS | frozenset(
    "一二三四五六七八九十百千万亿零〇两壹贰叁肆伍陆柒捌玖拾佰仟"
)


def has_valid_numeric_boundary(text: str, start: int, end: int) -> bool:
    """Prevent a numeric entry like '5 亿' or '500' from matching inside '0.5 亿', '15 亿', '1,500', or '0.58'."""
    if start < 0 or end <= start or end > len(text):
        return False
    first = text[start]
    last = text[end - 1]
    prev = text[start - 1] if start > 0 else ""
    prev2 = text[start - 2] if start > 1 else ""
    nxt = text[end] if end < len(text) else ""
    nxt2 = text[end + 1] if end + 1 < len(text) else ""
    if first in _DIGIT_CHARS:
        if prev in _CN_NUM_PREFIX_CHARS:
            return False
        if prev in ".,．，" and prev2 in _DIGIT_CHARS:
            return False
    if last in _DIGIT_CHARS:
        if nxt in _DIGIT_CHARS:
            return False
        if nxt in ".,．，" and nxt2 in _DIGIT_CHARS:
            return False
    return True


def detect_blacklist_entities(text: str) -> list[EntityItem]:
    if not text:
        return []
    specs = sorted(active_blacklist(), key=lambda item: len(item.value), reverse=True)
    if not specs:
        return []
    candidates: list[EntityItem] = []
    occupied: list[tuple[int, int]] = []
    for spec in specs:
        if not spec.value:
            continue
        pattern = _build_literal_pattern(spec.value)
        if not pattern:
            continue
        for match in re.finditer(pattern, text, flags=re.IGNORECASE):
            start, end = match.start(), match.end()
            if end <= start or not has_valid_numeric_boundary(text, start, end):
                continue
            if any(start < o_end and o_start < end for o_start, o_end in occupied):
                continue
            occupied.append((start, end))
            candidates.append(
                EntityItem(
                    id="",
                    original_text=match.group(0),
                    redacted_text="",
                    entity_type=spec.entity_type,
                    source="blacklist",
                    confidence=1.0,
                    start=start,
                    end=end,
                    confirmed=True,
                    field_name=spec.field_name or None,
                    custom_type_id=spec.custom_type_id or None,
                )
            )
    return candidates


def detect_custom_entities(
    text: str,
    entity_types: object | None = None,
) -> list[EntityItem]:
    selected = _selected_types(entity_types)
    candidates: list[EntityItem] = detect_blacklist_entities(text)
    seen: set[tuple[str, int, int]] = {
        (item.entity_type, item.start, item.end) for item in candidates
    }
    for spec in active_custom_types():
        if selected is not None and spec.code not in selected:
            continue
        for example in sorted(spec.examples, key=len, reverse=True):
            if not example:
                continue
            pattern = _build_literal_pattern(example)
            if not pattern:
                continue
            for match in re.finditer(pattern, text, flags=re.IGNORECASE):
                start, end = match.start(), match.end()
                if not has_valid_numeric_boundary(text, start, end):
                    continue
                key = (spec.code, start, end)
                if key in seen:
                    continue
                seen.add(key)
                candidates.append(
                    EntityItem(
                        id="",
                        original_text=match.group(0),
                        redacted_text="",
                        entity_type=spec.code,
                        source="custom-example",
                        confidence=1.0,
                        start=start,
                        end=end,
                        confirmed=False,
                        field_name=spec.name,
                        custom_type_id=spec.id,
                    )
                )
    return candidates


def _selected_types(raw: object | None) -> set[str] | None:
    if raw is None:
        return None
    if isinstance(raw, str):
        return {part.strip() for part in raw.split(",") if part.strip()}
    if isinstance(raw, (list, tuple, set)):
        return {str(item).strip() for item in raw if str(item).strip()}
    return None
