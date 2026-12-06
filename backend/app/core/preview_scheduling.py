"""Share interpreter time with foreground document previews during large workbook scans."""

from collections.abc import Collection, Iterable, Iterator
import threading
import time
from typing import TypeVar

from starlette.requests import HTTPConnection

from .config import SESSION_COOKIE

_T = TypeVar("_T")
_readers = 0
_lock = threading.Lock()
_idle = threading.Event()
_idle.set()


class DocumentReadActivity:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        # Include document hydration, sheet and blob reads. The reader needs
        # interpreter time for the normal access checks before the route runs.
        if (
            scope["type"] != "http"
            or scope["method"] not in {"GET", "HEAD"}
            or not scope["path"].startswith("/api/documents/")
            or not HTTPConnection(scope).cookies.get(SESSION_COOKIE)
        ):
            return await self.app(scope, receive, send)
        global _readers
        with _lock:
            _readers += 1
            _idle.clear()
        active = True

        def release():
            nonlocal active
            global _readers
            with _lock:
                if active:
                    active = False
                    _readers -= 1
                    if not _readers:
                        _idle.set()

        async def send_response(message):
            # Yield to document preparation, not to slow clients streaming files.
            if message["type"] == "http.response.start":
                release()
            await send(message)

        try:
            return await self.app(scope, receive, send_response)
        finally:
            release()


def share_cpu_with_previews(items: Collection[_T]) -> Iterable[_T]:
    if len(items) < 16:
        return items
    return _run_in_slices(items)


def _run_in_slices(items: Collection[_T]) -> Iterator[_T]:
    deadline = time.monotonic() + 0.0004
    for index, item in enumerate(items):
        if index % 8 == 0 and not _idle.is_set() and time.monotonic() >= deadline:
            # Releasing the GIL briefly lets the API thread reacquire it between
            # filesystem calls. A busy reader also leaves time for batch progress.
            _idle.wait(timeout=0.0005)
            deadline = time.monotonic() + 0.0004
        yield item
