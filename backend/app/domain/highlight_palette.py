from __future__ import annotations

from .field_registry import HIGHLIGHT_PALETTE as _PALETTE


HIGHLIGHT_VERSION = "pastel-fill-v2"
_DEFAULT = ("E9EDF2", "596675")


def highlight_fill(entity_type: str | None) -> str:
    return _PALETTE.get(str(entity_type or "").upper(), _DEFAULT)[0]


def highlight_accent(entity_type: str | None) -> str:
    return _PALETTE.get(str(entity_type or "").upper(), _DEFAULT)[1]
