"""Progress reports from a background redact job.

The worker installs a sink on its own thread. Sheet, batch, and page loops call
``report_progress`` with counts they have actually finished. Cancel is still
``job_cancel.raise_if_cancelled``; reporting checks that flag too.
"""

from __future__ import annotations

from contextvars import ContextVar, Token
from typing import Callable

ProgressFn = Callable[[str, int, int, str], None]

_sink: ContextVar[ProgressFn | None] = ContextVar("job_progress_sink", default=None)


def set_progress_sink(sink: ProgressFn | None) -> Token:
    return _sink.set(sink)


def reset_progress_sink(token: Token) -> None:
    _sink.reset(token)


def report_progress(phase: str, current: int, total: int, message: str) -> None:
    from .job_cancel import raise_if_cancelled

    raise_if_cancelled()
    sink = _sink.get()
    if sink is None:
        return
    try:
        sink(str(phase), int(current), int(total), str(message))
    except Exception:
        return
