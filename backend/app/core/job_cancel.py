"""Stop a long redact/read when the browser has already gone away.

The heavy work runs on a worker thread. The request handler installs a probe
that asks the ASGI connection whether the client is still there. Tight loops
call ``raise_if_cancelled`` so a closed tab does not keep the CPU busy.
"""

from __future__ import annotations

from contextvars import ContextVar, Token
from typing import Callable

CancelProbe = Callable[[], bool]

_probe: ContextVar[CancelProbe | None] = ContextVar("job_cancel_probe", default=None)


class ClientCancelled(Exception):
    """The caller disconnected before the result could be delivered."""


def set_cancel_probe(probe: CancelProbe | None) -> Token:
    return _probe.set(probe)


def reset_cancel_probe(token: Token) -> None:
    _probe.reset(token)


def raise_if_cancelled() -> None:
    probe = _probe.get()
    if probe is None:
        return
    try:
        gone = probe()
    except Exception:
        return
    if gone:
        raise ClientCancelled()
