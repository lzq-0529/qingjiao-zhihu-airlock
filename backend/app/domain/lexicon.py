from __future__ import annotations

import json
import os
import re
import threading
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from .field_registry import TOKEN_LABELS
from .models import EntityItem, RedactionMap, TOOL_VERSION

_TOKEN_PATTERN = re.compile(r"(?:【[^【】]+\d+】|\{\{[^{}\r\n]+?\d+\}\})")
_TOKEN_NUMBER = re.compile(r"【(?P<label>.+?)(?P<number>\d+)】")
_BRACE_TOKEN_NUMBER = re.compile(r"\{\{(?P<label>.+?)[_：:]?(?P<number>\d+)\}\}")
_SKIP_TYPES = {"EMPTY_FIELD"}
_MEMORY_PATH = Path(":memory:")
def _token_parts(token: str) -> tuple[str, int] | None:
    matched = _TOKEN_NUMBER.fullmatch(token) or _BRACE_TOKEN_NUMBER.fullmatch(token)
    if not matched:
        return None
    label = re.sub(r"[\s{}]+", "", matched.group("label")).strip("_：:")[:40]
    if not label:
        return None
    return label, int(matched.group("number"))


def _token_aliases(token: str) -> tuple[str, ...]:
    parts = _token_parts(token)
    if not parts:
        return (token,)
    label, number = parts
    aliases = (f"{{{{{label}_{number:04d}}}}}", f"【{label}{number}】")
    return tuple(dict.fromkeys((token, *aliases)))


def token_aliases(token: str) -> tuple[str, ...]:
    """Return equivalent legacy and brace spellings for one placeholder id."""
    return _token_aliases(token)


@contextmanager
def token_style_scope(_style: object):
    """Keep the request-scoped API while all newly generated tokens use braces."""
    yield


def _display_token(token: str) -> str:
    parts = _token_parts(token)
    if not parts:
        return token
    label, number = parts
    return f"{{{{{label}_{number:04d}}}}}"


def default_lexicon_path() -> Path:
    configured = str(os.environ.get("SZZZ_LEXICON_PATH") or "").strip()
    if configured:
        return Path(configured)
    if isolate_lexicon():
        return _MEMORY_PATH
    from ..core.config import data_dir

    return data_dir() / "lexicon.json"


def _cached_default_lexicon_path_key() -> tuple[str, str, str]:
    return (
        str(os.environ.get("SZZZ_LEXICON_PATH") or "").strip(),
        str(os.environ.get("SZZZ_LEXICON_ISOLATE") or "").strip(),
        str(os.environ.get("SZZZ_DATA_DIR") or "").strip(),
    )


def isolate_lexicon() -> bool:
    return str(os.environ.get("SZZZ_LEXICON_ISOLATE") or "").strip() == "1"


class LocalLexicon:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or default_lexicon_path()
        self._lock = threading.Lock()
        self._by_key: dict[tuple[str, str], str] = {}
        self._by_original: dict[str, str] = {}
        self._by_token: dict[str, str] = {}
        self._originals: dict[tuple[str, str], str] = {}
        self._types: dict[str, str] = {}
        self._counters: dict[str, int] = {}
        self._dirty = False
        self._load()

    @property
    def count(self) -> int:
        return len(self._by_token)

    def clear(self) -> None:
        with self._lock:
            self._by_key.clear()
            self._by_original.clear()
            self._by_token.clear()
            self._originals.clear()
            self._types.clear()
            self._counters.clear()
            self._dirty = False
            if self.path != _MEMORY_PATH and self.path.exists():
                self.path.unlink()

    def lookup(
        self,
        entity_type: str,
        *values: str,
        avoid_tokens: set[str] | None = None,
    ) -> str | None:
        with self._lock:
            for value in values:
                token = self._token_for_original(value) or self._by_key.get((entity_type, _normalize(value)))
                if token:
                    disp = _display_token(token)
                    if not avoid_tokens or not avoid_tokens.intersection(_token_aliases(disp)):
                        return disp
        return None

    def assign(
        self,
        entity_type: str,
        original_text: str,
        *aliases: str,
        label: str | None = None,
        avoid_tokens: set[str] | None = None,
        persist: bool = True,
    ) -> str:
        if entity_type in _SKIP_TYPES:
            return ""
        is_custom = str(entity_type).startswith("CUSTOM_")
        with self._lock:
            for value in (original_text, *aliases):
                norm_val = _normalize(value)
                token = self._by_key.get((entity_type, norm_val))
                if not token and not is_custom:
                    cand = self._token_for_original(value)
                    if cand and not str(self._types.get(cand) or "").startswith("CUSTOM_"):
                        token = cand
                if token:
                    disp = _display_token(token)
                    if not avoid_tokens or not avoid_tokens.intersection(_token_aliases(disp)):
                        return disp
            token = self._next_token(entity_type, label=label, avoid_tokens=avoid_tokens)
            if self._index(entity_type, original_text, token, replace_existing=is_custom):
                self._dirty = True
                if persist:
                    self._save_unlocked()
                    self._dirty = False
            return _display_token(token)

    def remember_items(self, items: Iterable[EntityItem]) -> None:
        changed = False
        with self._lock:
            for item in items:
                if item.entity_type in _SKIP_TYPES or not item.original_text:
                    continue
                if self._token_for_original(item.original_text) or self._by_key.get(
                    (item.entity_type, _normalize(item.original_text))
                ):
                    continue
                token = str(item.redacted_text or "").strip()
                if not token or self._stored_token(token):
                    token = self._next_token(item.entity_type)
                if self._index(item.entity_type, item.original_text, token):
                    changed = True
            if changed:
                self._dirty = True
            if self._dirty:
                self._save_unlocked()
                self._dirty = False

    def token_to_original(self, redaction_map: RedactionMap | None = None) -> dict[str, str]:
        with self._lock:
            mapping = dict(self._by_token)
            for token, original in self._by_token.items():
                for alias in _token_aliases(token):
                    mapping.setdefault(alias, original)
        if redaction_map:
            for item in redaction_map.items:
                if item.redacted_text and item.original_text:
                    mapping[item.redacted_text] = item.original_text
        return mapping

    def to_map(self, source_file: str | None = "lexicon") -> RedactionMap:
        items = []
        for index, (token, original) in enumerate(self._by_token.items(), start=1):
            entity_type = self._types.get(token, "PERSON")
            items.append(
                EntityItem(
                    id=f"{entity_type}_{index:04d}",
                    original_text=original,
                    redacted_text=token,
                    entity_type=entity_type,
                    source="lexicon",
                    confidence=1.0,
                    start=0,
                    end=len(original),
                    confirmed=True,
                )
            )
        return RedactionMap(source_file=source_file, items=items)

    def tokens_in(self, text: str) -> list[str]:
        found = []
        with self._lock:
            for token in _TOKEN_PATTERN.findall(text or ""):
                if self._stored_token(token):
                    found.append(token)
        return found

    def items_in(self, text: str) -> list[EntityItem]:
        items: list[EntityItem] = []
        with self._lock:
            for index, match in enumerate(_TOKEN_PATTERN.finditer(text or ""), start=1):
                token = match.group(0)
                stored_token = self._stored_token(token)
                original = self._by_token.get(stored_token or "")
                if not original:
                    continue
                entity_type = self._types.get(stored_token or "", "PERSON")
                items.append(
                    EntityItem(
                        id=f"{entity_type}_RESTORE_{index:04d}",
                        original_text=original,
                        redacted_text=token,
                        entity_type=entity_type,
                        source="lexicon",
                        confidence=1.0,
                        start=match.start(),
                        end=match.end(),
                        confirmed=True,
                    )
                )
        return items

    def status(self) -> dict[str, Any]:
        return {
            "path": "" if self.path == _MEMORY_PATH else str(self.path),
            "count": self.count,
            "counters": dict(self._counters),
            "scope": "file",
            "append_only": True,
        }

    def _token_for_original(self, value: str) -> str | None:
        norm = _normalize(value)
        if not norm:
            return None
        return self._by_original.get(norm)

    def _index(
        self,
        entity_type: str,
        original_text: str,
        token: str,
        *,
        replace_existing: bool = False,
    ) -> bool:
        key = (entity_type, _normalize(original_text))
        if not key[1] or not token:
            return False
        if self._stored_token(token):
            return False
        existing_same_type = self._by_key.get(key)
        if existing_same_type and not replace_existing:
            self._by_token[token] = original_text
            self._types[token] = entity_type
            self._note_counter(entity_type, token)
            return True
        self._by_key[key] = token
        self._by_original[key[1]] = token
        self._originals[key] = original_text
        self._by_token[token] = original_text
        self._types[token] = entity_type
        self._note_counter(entity_type, token)
        return True

    def _next_token(
        self,
        entity_type: str,
        *,
        label: str | None = None,
        avoid_tokens: set[str] | None = None,
    ) -> str:
        label = re.sub(
            r"[\s{}]+", "", str(label or TOKEN_LABELS.get(entity_type, entity_type))
        ).strip("_：:")[:40] or entity_type
        while True:
            number = self._counters.get(entity_type, 0) + 1
            self._counters[entity_type] = number
            token = f"{{{{{label}_{number:04d}}}}}"
            if not self._stored_token(token) and not (
                avoid_tokens and avoid_tokens.intersection(_token_aliases(token))
            ):
                return token

    def _stored_token(self, token: str) -> str | None:
        for alias in _token_aliases(token):
            if alias in self._by_token:
                return alias
        return None

    def _note_counter(self, entity_type: str, token: str) -> None:
        matched = _TOKEN_NUMBER.fullmatch(token) or _BRACE_TOKEN_NUMBER.fullmatch(token)
        if not matched:
            return
        number = int(matched.group("number"))
        self._counters[entity_type] = max(self._counters.get(entity_type, 0), number)

    def _load(self) -> None:
        if self.path == _MEMORY_PATH or not self.path.exists():
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return
        for raw in data.get("entries") or []:
            if not isinstance(raw, dict):
                continue
            entity_type = str(raw.get("entity_type") or "")
            original = str(raw.get("original_text") or "")
            token = str(raw.get("redacted_text") or "")
            self._index(entity_type, original, token)
        for entity_type, number in (data.get("counters") or {}).items():
            try:
                self._counters[str(entity_type)] = max(
                    self._counters.get(str(entity_type), 0), int(number)
                )
            except (TypeError, ValueError):
                continue

    def _save_unlocked(self) -> None:
        if self.path == _MEMORY_PATH:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "version": 1,
            "tool_version": TOOL_VERSION,
            "updated_at": datetime.now(timezone.utc).isoformat(),
            "counters": self._counters,
            "entries": [
                {
                    "entity_type": entity_type,
                    "original_text": self._originals.get((entity_type, key), self._by_token.get(token, "")),
                    "redacted_text": token,
                }
                for (entity_type, key), token in self._by_key.items()
                if token
            ],
        }
        self.path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


_cached: LocalLexicon | None = None
_cached_path: Path | None = None
_cached_env_key: tuple[str, str, str] | None = None
_cache_lock = threading.Lock()
_override: ContextVar[LocalLexicon | None] = ContextVar("lexicon_override", default=None)


def bind_lexicon(lexicon: LocalLexicon):
    return _override.set(lexicon)


def reset_lexicon(token) -> None:
    _override.reset(token)


def get_lexicon() -> LocalLexicon:
    override = _override.get()
    if override is not None:
        return override
    global _cached, _cached_path, _cached_env_key
    env_key = _cached_default_lexicon_path_key()
    with _cache_lock:
        if _cached is not None and _cached_env_key == env_key:
            return _cached
        path = default_lexicon_path()
        if _cached is None or _cached_path != path:
            _cached = LocalLexicon(path)
            _cached_path = path
        _cached_env_key = env_key
        return _cached


def restore_mapping(redaction_map: RedactionMap | None = None) -> dict[str, str]:
    if redaction_map is not None:
        return {
            item.redacted_text: item.original_text
            for item in redaction_map.items
            if item.redacted_text and item.original_text
        }
    return get_lexicon().token_to_original(None)


_ZERO_WIDTH_RE = re.compile(r"[\u00ad\u200b\u200c\u200e\u200f\u202a-\u202e\u2060-\u206f\ufeff]+")


def _normalize(value: str) -> str:
    # Token reuse is safe only for byte-for-byte equivalent source text.
    # Collapsing whitespace makes one placeholder invert to multiple originals,
    # but invisible zero-width format chars from copy-paste should not split tokens.
    return _ZERO_WIDTH_RE.sub("", str(value or ""))
