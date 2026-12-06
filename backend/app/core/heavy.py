"""One heavy redact at a time on a small machine.

The semaphore is taken by the job worker, not by the request that enqueued the
job, so the event loop stays free to answer document lists and other light calls.
"""

from __future__ import annotations

from contextlib import contextmanager
import os
from pathlib import Path
import threading
from typing import Iterator

from fastapi import HTTPException


def system_ram_gb() -> float:
    try:
        meminfo = Path("/proc/meminfo")
        if meminfo.is_file():
            for line in meminfo.read_text(encoding="utf-8", errors="ignore").splitlines():
                if line.startswith("MemTotal:"):
                    return int(line.split()[1]) / (1024.0 * 1024.0)
        if hasattr(os, "sysconf"):
            pages = os.sysconf("SC_PHYS_PAGES")
            page_size = os.sysconf("SC_PAGE_SIZE")
            if pages > 0 and page_size > 0:
                return (pages * page_size) / (1024.0**3)
    except Exception:
        pass
    return 8.0


def default_heavy_concurrency() -> int:
    raw = str(os.environ.get("SZZZ_HEAVY_CONCURRENCY") or "").strip()
    if raw:
        try:
            return max(1, min(16, int(raw)))
        except ValueError:
            pass
    ram = system_ram_gb()
    # A 4-core 3.6GB trial box cannot run two NER/xlsx jobs at once.
    if ram <= 4.8:
        return 1
    if ram <= 9.0:
        return 2
    return 4


def reclaim_memory() -> None:
    import gc

    gc.collect()
    try:
        import ctypes

        ctypes.CDLL("libc.so.6").malloc_trim(0)
    except Exception:
        pass


heavy_semaphore = threading.BoundedSemaphore(default_heavy_concurrency())
# Snapshot reprojection does not load NER. It must not wait behind a workbook job.
light_semaphore = threading.BoundedSemaphore(2)


@contextmanager
def heavy_task_gate(timeout: float = 180.0) -> Iterator[None]:
    acquired = heavy_semaphore.acquire(timeout=timeout)
    if not acquired:
        raise HTTPException(
            status_code=503,
            detail="服务器当前并发脱敏任务较多，请稍候几秒再试",
        )
    try:
        yield
    finally:
        heavy_semaphore.release()
        reclaim_memory()
