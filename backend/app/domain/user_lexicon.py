from __future__ import annotations

from dataclasses import replace
from typing import Iterable
import threading
from weakref import WeakValueDictionary

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core.auth import new_id
from ..core.db import insert_ignoring_duplicates
from .lexicon import LocalLexicon, _MEMORY_PATH, _normalize, token_aliases
from .models import EntityItem
from ..core.orm import LexiconEntry

_allocation_lock = threading.Lock()
_allocators: WeakValueDictionary[tuple[object, str], LocalLexicon] = WeakValueDictionary()


def _stored_norm_key(norm: str) -> str:
    if len(norm) <= 255:
        return norm
    import hashlib

    digest = hashlib.sha256(norm.encode("utf-8")).hexdigest()[:16]
    return f"{norm[:238]}#{digest}"


class UserLexicon(LocalLexicon):
    def __init__(self, db: Session, user_id: str, *, write_through: bool = True) -> None:
        self.db = db
        self.user_id = user_id
        self.write_through = write_through
        super().__init__(_MEMORY_PATH)
        self._hydrate()
        self._allocator: LocalLexicon | None = None
        if not write_through:
            key = (db.get_bind(), user_id)
            with _allocation_lock:
                allocator = _allocators.get(key)
                if allocator is not None:
                    with allocator._lock:
                        stale = any(
                            (allocator._stored_token(token) not in (None, token))
                            or (allocator._by_token.get(token) not in (None, original))
                            for token, original in self._by_token.items()
                        )
                        if not stale:
                            for token, original in self._by_token.items():
                                allocator._index(self._types[token], original, token)
                    if stale:
                        allocator = None
                if allocator is None:
                    allocator = LocalLexicon(_MEMORY_PATH)
                    for token, original in self._by_token.items():
                        allocator._index(self._types[token], original, token)
                    _allocators[key] = allocator
                self._allocator = allocator

    def assign(
        self,
        entity_type: str,
        original_text: str,
        *aliases: str,
        label: str | None = None,
        avoid_tokens: set[str] | None = None,
        persist: bool = True,
    ) -> str:
        if self._allocator is None:
            return super().assign(entity_type, original_text, *aliases, label=label,
                                  avoid_tokens=avoid_tokens, persist=persist)
        token = self._allocator.assign(entity_type, original_text, *aliases, label=label,
                                       avoid_tokens=avoid_tokens, persist=False)
        with self._lock:
            self._index(entity_type, original_text, token,
                        replace_existing=str(entity_type).startswith("CUSTOM_"))
        return token

    def _hydrate(self) -> None:
        rows = self.db.scalars(
            select(LexiconEntry)
            .where(LexiconEntry.user_id == self.user_id)
            .order_by(LexiconEntry.updated_at.asc(), LexiconEntry.id.asc())
        ).all()
        for row in rows:
            self._index(row.entity_type, row.original_text, row.redacted_text)

    def clear(self) -> None:
        with self._lock:
            self._by_key.clear()
            self._by_original.clear()
            self._by_token.clear()
            self._originals.clear()
            self._types.clear()
            self._counters.clear()
            self._hydrate()

    def status(self) -> dict[str, object]:
        data = super().status()
        data.update(
            {
                "path": f"user:{self.user_id}",
                "scope": "user",
                "append_only": True,
            }
        )
        return data

    def _persist_triples(self, triples: Iterable[tuple[str, str, str, str]]) -> None:
        triples = list(triples)
        rows = list(self.db.scalars(select(LexiconEntry).where(LexiconEntry.user_id == self.user_id)))
        norm_by_token = {
            alias: _stored_norm_key(_normalize(row.original_text))
            for row in rows for alias in token_aliases(row.redacted_text)
        }
        new_rows: list[dict] = []
        for entity_type, original, stored_norm, token in triples:
            if entity_type in {"", "EMPTY_FIELD"} or not stored_norm or not token:
                continue
            existing_norm = next(
                (norm_by_token[alias] for alias in token_aliases(token) if alias in norm_by_token),
                None,
            )
            if existing_norm is not None:
                if existing_norm != stored_norm:
                    raise ValueError(f"占位符 {token} 已对应其他原文，不能保存冲突映射。")
                continue
            new_rows.append(
                {
                    "id": new_id(),
                    "user_id": self.user_id,
                    "entity_type": entity_type,
                    "original_text": original,
                    "original_norm": stored_norm,
                    "redacted_text": token,
                }
            )
            for alias in token_aliases(token):
                norm_by_token[alias] = stored_norm
            self._index(entity_type, original, token)
        insert_ignoring_duplicates(self.db, LexiconEntry, new_rows)
        self.db.flush()
        persisted = self.db.scalars(select(LexiconEntry).where(LexiconEntry.user_id == self.user_id)).all()
        persisted_norm_by_token = {
            alias: _stored_norm_key(_normalize(row.original_text))
            for row in persisted for alias in token_aliases(row.redacted_text)
        }
        for entity_type, original, stored_norm, token in triples:
            if entity_type in {"", "EMPTY_FIELD"} or not stored_norm or not token:
                continue
            owner_norm = next(
                (persisted_norm_by_token[alias] for alias in token_aliases(token) if alias in persisted_norm_by_token),
                None,
            )
            if owner_norm != stored_norm:
                raise ValueError(f"占位符 {token} 映射冲突，请重新脱敏后保存。")

    def _save_unlocked(self) -> None:
        if not self.write_through:
            return
        self._persist_triples(
            (
                self._types.get(token, ""),
                original,
                _stored_norm_key(_normalize(original)),
                token,
            )
            for token, original in self._by_token.items()
            if token and original
        )

    def persist_items(self, items: Iterable[EntityItem]) -> None:
        """Persist only the reconciled items from a staged recognition run."""
        self._persist_triples(
            (
                str(item.entity_type or ""),
                str(item.original_text or ""),
                _stored_norm_key(_normalize(str(item.original_text or ""))),
                str(item.redacted_text or "").strip(),
            )
            for item in items
        )

    def reserve_items(self, items: Iterable[EntityItem]) -> None:
        """Reject conflicting mappings before a document workspace is saved."""
        self.persist_items(self.check_items(items))

    def reconcile_item_tokens(self, items: list[EntityItem]) -> bool:
        """Repair items whose placeholder collides with another original by allocating a fresh token."""
        changed = False
        doc_owner_by_token: dict[str, str] = {}
        doc_token_by_key: dict[tuple[str, str], str] = {}
        avoid: set[str] = set()
        for idx, item in enumerate(items):
            if item.entity_type in {"", "EMPTY_FIELD"} or not item.original_text:
                continue
            original = str(item.original_text)
            original_norm = _normalize(original)
            if not original_norm:
                continue
            token = str(item.redacted_text or "").strip()
            canonical = (
                next((alias for alias in token_aliases(token) if alias.startswith("{{")), token)
                if token
                else ""
            )
            needs_reassign = not token or token == original
            if not needs_reassign:
                stored = self._stored_token(token)
                if stored is not None and _normalize(self._by_token.get(stored, "")) != original_norm:
                    needs_reassign = True
                elif canonical in doc_owner_by_token and doc_owner_by_token[canonical] != original_norm:
                    needs_reassign = True
            if needs_reassign:
                key = (str(item.entity_type), original_norm)
                new_token = doc_token_by_key.get(key)
                if not new_token:
                    new_token = self.assign(
                        str(item.entity_type),
                        original,
                        label=getattr(item, "field_name", None),
                        avoid_tokens=avoid,
                        persist=False,
                    )
                    doc_token_by_key[key] = new_token
                if new_token != item.redacted_text:
                    items[idx] = replace(item, redacted_text=new_token)
                    changed = True
                canonical = next(
                    (alias for alias in token_aliases(new_token) if alias.startswith("{{")),
                    new_token,
                )
                doc_owner_by_token[canonical] = original_norm
                avoid.update(token_aliases(new_token))
            else:
                doc_owner_by_token[canonical] = original_norm
                doc_token_by_key.setdefault((str(item.entity_type), original_norm), token)
                avoid.update(token_aliases(token))
        return changed

    def check_items(self, items: Iterable[EntityItem]) -> list[EntityItem]:
        """Raise on mappings that assign one token to two different originals; return the ones to persist.

        Reads only, so it can run before slow work without holding the database write lock.
        """
        candidates = [
            item
            for item in items
            if item.entity_type not in {"", "EMPTY_FIELD"}
            and item.original_text
            and item.redacted_text
            and item.original_text != item.redacted_text
        ]
        incoming_original_by_token: dict[str, str] = {}
        for item in candidates:
            original = str(item.original_text)
            original_norm = _normalize(original)
            token = str(item.redacted_text).strip()
            canonical = next(
                (alias for alias in token_aliases(token) if alias.startswith("{{")),
                token,
            )

            other_original = incoming_original_by_token.get(canonical)
            if other_original is not None and _normalize(other_original) != original_norm:
                raise ValueError(f"占位符 {canonical} 已对应其他原文，不能保存冲突映射。")
            incoming_original_by_token[canonical] = original

            stored_token = self._stored_token(token)
            if stored_token is not None:
                stored_original = self._by_token.get(stored_token, "")
                if _normalize(stored_original) != original_norm:
                    raise ValueError(f"占位符 {canonical} 已对应其他原文，不能保存冲突映射。")

        return candidates


def lexicon_for(db: Session, user_id: str, *, write_through: bool = True) -> UserLexicon:
    return UserLexicon(db, user_id, write_through=write_through)


def normalize_original(value: str) -> str:
    return _normalize(value)
