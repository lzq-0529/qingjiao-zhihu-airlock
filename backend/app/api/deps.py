from __future__ import annotations

import threading
from contextlib import contextmanager

from sqlalchemy.orm import Session

from ..core.auth import current_user
from ..domain.lexicon import bind_lexicon, reset_lexicon
from ..domain.user_lexicon import lexicon_for

scoped_user = current_user

_USER_LOCKS: dict[str, threading.Lock] = {}
_USER_LOCKS_GUARD = threading.Lock()


def _lock_for(user_id: str) -> threading.Lock:
    with _USER_LOCKS_GUARD:
        lock = _USER_LOCKS.get(user_id)
        if lock is None:
            lock = threading.Lock()
            _USER_LOCKS[user_id] = lock
        return lock


@contextmanager
def user_lexicon_scope(db: Session, user_id: str, *, defer_writes: bool = False):
    with _lock_for(user_id):
        from ..domain.redaction_config import bind_user_redaction_config

        with bind_user_redaction_config(db, user_id):
            lexicon = lexicon_for(db, user_id, write_through=not defer_writes)
            token = bind_lexicon(lexicon)
            try:
                yield lexicon
            finally:
                try:
                    reset_lexicon(token)
                except ValueError:
                    reset_lexicon_soft()


def reset_lexicon_soft() -> None:
    from ..domain.lexicon import _override

    _override.set(None)
