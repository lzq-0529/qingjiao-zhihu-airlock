"""Office files rendered to PDF by LibreOffice for the workbench preview.

The browser otherwise downloads and compiles the OnlyOffice converter (tens of MB) for every
first visit. Results are cached in memory only: a disk cache would keep copies of originals
after the user deletes the document.
"""
from __future__ import annotations

import atexit
import hashlib
import io
import os
import re
import socket
import subprocess
import tempfile
import threading
import time
import zipfile
from collections import OrderedDict
from concurrent.futures import Future
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path

from ...core import config
from ...domain.highlight_palette import _DEFAULT, _PALETTE
from .office_convert import convert_to_pdf, find_soffice

_PALETTE_FILL_GROUP = "|".join(sorted({*(v[0] for v in _PALETTE.values()), _DEFAULT[0]}))
_DOCX_HIGHLIGHT_SHD_RE = re.compile(
    rf'<w:shd\b[^>]*\bw:fill="(?:{_PALETTE_FILL_GROUP})"[^>]*/>'
)


def _strip_docx_preview_shading(raw: bytes) -> bytes:
    """Strip highlight_docx run shading before LibreOffice renders PDF so PdfPreviewFrame's
    interactive .xlsx-pdf-mark overlays are the single, aligned highlight layer."""
    try:
        src_buf = io.BytesIO(raw)
        if not zipfile.is_zipfile(src_buf):
            return raw
        src_buf.seek(0)
        with zipfile.ZipFile(src_buf, "r") as zin:
            names = zin.namelist()
            xml_targets = [
                n for n in names
                if n.startswith("word/") and n.endswith(".xml")
            ]
            modified: dict[str, bytes] = {}
            for name in xml_targets:
                data = zin.read(name)
                if b"w:shd" not in data:
                    continue
                text = data.decode("utf-8", errors="ignore")
                cleaned, count = _DOCX_HIGHLIGHT_SHD_RE.subn("", text)
                if count > 0:
                    modified[name] = cleaned.encode("utf-8")
            if not modified:
                return raw
            out_buf = io.BytesIO()
            with zipfile.ZipFile(out_buf, "w", compression=zipfile.ZIP_DEFLATED) as zout:
                for item in zin.infolist():
                    if item.filename in modified:
                        zout.writestr(item, modified[item.filename])
                    else:
                        zout.writestr(item, zin.read(item.filename))
            return out_buf.getvalue()
    except Exception:
        return raw

from ...domain.file_formats import OFFICE_PREVIEW_SUFFIXES as PREVIEW_SUFFIXES


def _system_ram_gb() -> float:
    try:
        meminfo = Path("/proc/meminfo")
        if meminfo.is_file():
            for line in meminfo.read_text(encoding="utf-8", errors="ignore").splitlines():
                if line.startswith("MemTotal:"):
                    kb = int(line.split()[1])
                    return kb / (1024.0 * 1024.0)
        if hasattr(os, "sysconf"):
            pages = os.sysconf("SC_PHYS_PAGES")
            page_size = os.sysconf("SC_PAGE_SIZE")
            if pages > 0 and page_size > 0:
                return (pages * page_size) / (1024.0**3)
    except Exception:
        pass
    return 8.0


def _default_cache_bytes() -> int:
    raw = str(os.environ.get("SZZZ_OFFICE_PREVIEW_CACHE_MB") or "").strip()
    if raw:
        try:
            return max(16, int(raw)) * 1024 * 1024
        except ValueError:
            pass
    ram = _system_ram_gb()
    if ram <= 4.8:
        return 48 * 1024 * 1024
    if ram <= 9.0:
        return 128 * 1024 * 1024
    return 256 * 1024 * 1024


def _default_concurrency() -> int:
    raw = str(os.environ.get("SZZZ_OFFICE_PREVIEW_CONCURRENCY") or "").strip()
    if raw:
        try:
            return max(1, min(8, int(raw)))
        except ValueError:
            pass
    ram = _system_ram_gb()
    if ram <= 4.8:
        return 1
    if ram <= 9.0:
        return 2
    return 4


def _reclaim_memory() -> None:
    import gc

    gc.collect()
    try:
        import ctypes

        libc = ctypes.CDLL("libc.so.6")
        libc.malloc_trim(0)
    except Exception:
        pass


# Bump when fonts or conversion change so stored and browser-cached previews regenerate.
RENDER_VERSION = "cjk-fonts-v1"
MAX_INPUT_BYTES = 200 * 1024 * 1024
CACHE_BYTES = _default_cache_bytes()
CONCURRENCY = _default_concurrency()
TIMEOUT_SECONDS = 90
_FONT_CONFIG = Path(__file__).with_name("preview-fonts.conf")
_SYSTEM_FONT_CONFIG = Path("/etc/fonts/fonts.conf")


class PreviewUnavailable(RuntimeError):
    """LibreOffice is not installed here; the browser converter has to be used instead."""


_cache: OrderedDict[str, bytes] = OrderedDict()
_cache_size = 0
_cache_lock = threading.RLock()
_inflight: dict[str, Future[bytes]] = {}
_background = ContextVar("background_office_conversion", default=False)
_capacity = threading.Condition(_cache_lock)
_free_slots = list(range(CONCURRENCY))
_foreground_waiters: set[Future[bytes]] = set()


@contextmanager
def background_conversions():
    token = _background.set(True)
    try:
        yield
    finally:
        _background.reset(token)


@contextmanager
def _conversion_slot(flight):
    # A foreground reader can promote the same Future while its owner is asleep.
    reserve = 1 if CONCURRENCY > 1 else 0
    with _capacity:
        _capacity.wait_for(lambda: bool(_free_slots) and (
            flight in _foreground_waiters or (not _foreground_waiters and len(_free_slots) > reserve)))
        flight.set_running_or_notify_cancel()
        _foreground_waiters.discard(flight)
        slot = _free_slots.pop()
        _capacity.notify_all()
    try:
        yield slot
    finally:
        with _capacity:
            _free_slots.append(slot)
            _capacity.notify_all()


def available() -> bool:
    try:
        return find_soffice() is not None
    except RuntimeError:
        return False


def _retire_conversion(key, flight):
    with _capacity:
        del _inflight[key]
        _foreground_waiters.discard(flight)
        _capacity.notify_all()


def preview_pdf(raw: bytes, file_name: str) -> bytes:
    suffix = Path(file_name or "").suffix.lower()
    if suffix not in PREVIEW_SUFFIXES:
        raise ValueError(f"不支持预览 {suffix or '无扩展名'} 文件。")
    if not raw:
        raise ValueError("文件为空。")
    if len(raw) > MAX_INPUT_BYTES:
        raise ValueError("文件超过 200MB。")
    if not available():
        raise PreviewUnavailable("服务器未安装 LibreOffice。")
    key = f"{hashlib.sha256(raw).hexdigest()}{suffix}"
    with _capacity:
        cached = _cache_get(key)
        if cached is not None:
            return cached
        flight = _inflight.get(key)
        owner = flight is None
        if owner:
            flight = Future()
            _inflight[key] = flight
        if not _background.get() and not flight.running() and not flight.done():
            _foreground_waiters.add(flight)
            _capacity.notify_all()
    if not owner:
        return flight.result()
    try:
        pdf = _convert(raw, suffix, flight)
        _cache_put(key, pdf)
    except BaseException as error:
        # Retire before waking failed followers so their immediate retry can own a new flight.
        _retire_conversion(key, flight)
        flight.set_exception(error)
        raise
    try:
        # Overlapping readers can still join even when this PDF exceeds the memory cache budget.
        flight.set_result(pdf)
    finally:
        _retire_conversion(key, flight)
    return pdf


_RESIDENT_LOCK = threading.Lock()
_RESIDENT_PROC: subprocess.Popen | None = None
_RESIDENT_PROFILE: Path | None = None
_RESIDENT_PORT = 0
_RESIDENT_SOFFICE: str | None = None


def _pick_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _stop_resident_soffice() -> None:
    global _RESIDENT_PROC, _RESIDENT_PORT
    proc = _RESIDENT_PROC
    _RESIDENT_PROC = None
    _RESIDENT_PORT = 0
    if proc is not None and proc.poll() is None:
        try:
            proc.terminate()
            proc.wait(timeout=3)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass


atexit.register(_stop_resident_soffice)


def _uno_available() -> bool:
    try:
        import uno  # noqa: F401
        return True
    except Exception:
        return False


def _ensure_resident_soffice(soffice: str) -> int | None:
    """Keep one warm LibreOffice listener alive (LocalMask-style [office-resident])
    when python-uno is available, avoiding multi-second soffice cold starts."""
    global _RESIDENT_PROC, _RESIDENT_PROFILE, _RESIDENT_PORT, _RESIDENT_SOFFICE
    if not _uno_available():
        return None
    with _RESIDENT_LOCK:
        if (
            _RESIDENT_PROC is not None
            and _RESIDENT_PROC.poll() is None
            and _RESIDENT_SOFFICE == soffice
            and _RESIDENT_PORT > 0
        ):
            return _RESIDENT_PORT
        _stop_resident_soffice()
        port = _pick_free_port()
        profile = config.data_dir() / "cache" / "lo-preview-profiles" / "resident"
        profile.mkdir(parents=True, exist_ok=True)
        cmd = [
            soffice,
            "--headless",
            "--norestore",
            "--nolockcheck",
            "--invisible",
            "--nodefault",
            "--nofirststartwizard",
            f"-env:UserInstallation={profile.resolve().as_uri()}",
            f"--accept=socket,host=127.0.0.1,port={port};urp;StarOffice.ComponentContext",
        ]
        try:
            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                env=_font_env(),
            )
        except Exception:
            return None
        deadline = time.monotonic() + 8.0
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                return None
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                    _RESIDENT_PROC = proc
                    _RESIDENT_PROFILE = profile
                    _RESIDENT_PORT = port
                    _RESIDENT_SOFFICE = soffice
                    return port
            except OSError:
                time.sleep(0.08)
        try:
            proc.terminate()
        except Exception:
            pass
        return None


def _convert_via_resident_uno(source_path: Path, out_pdf: Path, port: int, suffix: str) -> bool:
    try:
        import uno
        from com.sun.star.beans import PropertyValue

        local_ctx = uno.getComponentContext()
        resolver = local_ctx.ServiceManager.createInstanceWithContext(
            "com.sun.star.bridge.UnoUrlResolver", local_ctx
        )
        ctx = resolver.resolve(
            f"uno:socket,host=127.0.0.1,port={port};urp;StarOffice.ComponentContext"
        )
        desktop = ctx.ServiceManager.createInstanceWithContext(
            "com.sun.star.frame.Desktop", ctx
        )
        hidden = PropertyValue()
        hidden.Name = "Hidden"
        hidden.Value = True
        readonly = PropertyValue()
        readonly.Name = "ReadOnly"
        readonly.Value = True
        doc = desktop.loadComponentFromURL(
            source_path.resolve().as_uri(), "_blank", 0, (hidden, readonly)
        )
        if doc is None:
            return False
        try:
            filter_name = "calc_pdf_Export" if suffix in {".xls", ".xlsx"} else "writer_pdf_Export"
            flt = PropertyValue()
            flt.Name = "FilterName"
            flt.Value = filter_name
            props = [flt]
            if suffix in {".xls", ".xlsx"}:
                fd_prop = PropertyValue()
                fd_prop.Name = "FilterData"
                sp = PropertyValue()
                sp.Name = "SinglePageSheets"
                sp.Value = True
                fd_prop.Value = uno.Any("[]com.sun.star.beans.PropertyValue", (sp,))
                props.append(fd_prop)
            doc.storeToURL(out_pdf.resolve().as_uri(), tuple(props))
        finally:
            doc.close(True)
        return out_pdf.is_file() and out_pdf.stat().st_size > 0
    except Exception:
        return False


def _convert(raw: bytes, suffix: str, flight: Future[bytes]) -> bytes:
    try:
        with _conversion_slot(flight) as slot:
            # A profile per slot skips LibreOffice's first-run setup and never runs two instances on one profile.
            profile = config.data_dir() / "cache" / "lo-preview-profiles" / f"slot-{slot}"
            with tempfile.TemporaryDirectory(prefix="szzz-office-preview-") as work:
                source = Path(work) / f"document{suffix}"
                source.write_bytes(_strip_docx_preview_shading(raw) if suffix == ".docx" else raw)
                out_dir = Path(work) / "out"
                out_dir.mkdir(parents=True, exist_ok=True)
                out_pdf = out_dir / "document.pdf"
                soffice = find_soffice()
                used_resident = False
                if soffice and CONCURRENCY == 1:
                    port = _ensure_resident_soffice(soffice)
                    if port is not None and _convert_via_resident_uno(source, out_pdf, port, suffix):
                        used_resident = True
                if used_resident:
                    pdf_bytes = out_pdf.read_bytes()
                else:
                    pdf_bytes = convert_to_pdf(
                        source, out_dir, timeout=TIMEOUT_SECONDS, profile_dir=profile, env=_font_env()
                    ).read_bytes()
                if suffix == ".docx":
                    pdf_bytes = _embed_docx_header_image_text_layer(raw, pdf_bytes)
                return pdf_bytes
    finally:
        _reclaim_memory()


def _embed_docx_header_image_text_layer(raw_docx: bytes, pdf_bytes: bytes) -> bytes:
    """Embed invisible OCR/token text into header/footer images of a converted .docx preview PDF
    so PdfPreviewFrame highlights and interacts with header/footer image entities on every page."""
    try:
        import fitz
        from ..pdf.ocr_text_layer import CJK_FONT, _INVISIBLE, _append_line
        from .office_media_ocr import (
            extract_media_ocr_for_part,
            read_media_manifest,
            referenced_media_paths,
        )

        buf = io.BytesIO(raw_docx)
        if not zipfile.is_zipfile(buf):
            return pdf_bytes
        buf.seek(0)
        with zipfile.ZipFile(buf, "r") as zin:
            hf_parts = [
                n for n in sorted(zin.namelist())
                if re.fullmatch(r"word/(?:header|footer)\d+\.xml", n)
            ]
            if not hf_parts:
                return pdf_bytes
            media_paths = referenced_media_paths(zin, hf_parts)
            if not media_paths:
                return pdf_bytes
            manifest = read_media_manifest(zin, "word/media")
            media_ocr_list = []
            for mp in media_paths:
                ocr_data = extract_media_ocr_for_part(zin, mp, manifest)
                if ocr_data and (ocr_data.get("chars") or ocr_data.get("lines")):
                    media_ocr_list.append(ocr_data)
            if not media_ocr_list:
                return pdf_bytes

        doc = fitz.open(stream=pdf_bytes, filetype="pdf")
        font = fitz.Font(CJK_FONT)
        modified = False
        try:
            for page in doc:
                page_h = float(page.rect.height or 1.0)
                candidate_rects = []
                seen_xrefs = set()
                for info in page.get_images(full=True):
                    xref = info[0]
                    if xref in seen_xrefs:
                        continue
                    seen_xrefs.add(xref)
                    for rect, _matrix in page.get_image_rects(xref, transform=True):
                        if rect.width >= 36 and rect.height >= 10 and (
                            rect.y0 <= page_h * 0.25 or rect.y1 >= page_h * 0.75
                        ):
                            candidate_rects.append(rect)
                if not candidate_rects:
                    continue
                writer = fitz.TextWriter(page.rect)
                used = 0
                for idx, ocr_data in enumerate(media_ocr_list):
                    rect = candidate_rects[min(idx, len(candidate_rects) - 1)]
                    ow = float(ocr_data.get("width") or 1.0)
                    oh = float(ocr_data.get("height") or 1.0)
                    sx = rect.width / ow
                    sy = rect.height / oh
                    chars = ocr_data.get("chars") or []
                    if chars:
                        for entry in chars:
                            if not isinstance(entry, dict):
                                continue
                            ch = str(entry.get("c") or "")
                            bbox = entry.get("bbox")
                            if not ch or ch.isspace() or not isinstance(bbox, (list, tuple)) or len(bbox) != 4:
                                continue
                            placed = [
                                rect.x0 + float(bbox[0]) * sx,
                                rect.y0 + float(bbox[1]) * sy,
                                rect.x0 + float(bbox[2]) * sx,
                                rect.y0 + float(bbox[3]) * sy,
                            ]
                            if _append_line(writer, font, {"text": ch, "bbox": placed}, 1.0, 1.0, page.rect):
                                used += 1
                    else:
                        for line in ocr_data.get("lines") or []:
                            if not isinstance(line, dict):
                                continue
                            txt = str(line.get("text") or "").strip()
                            bbox = line.get("bbox")
                            if not txt or not isinstance(bbox, (list, tuple)) or len(bbox) != 4:
                                continue
                            placed = [
                                rect.x0 + float(bbox[0]) * sx,
                                rect.y0 + float(bbox[1]) * sy,
                                rect.x0 + float(bbox[2]) * sx,
                                rect.y0 + float(bbox[3]) * sy,
                            ]
                            if _append_line(writer, font, {"text": txt, "bbox": placed}, 1.0, 1.0, page.rect):
                                used += 1
                if used:
                    writer.write_text(page, render_mode=_INVISIBLE)
                    modified = True
            if not modified:
                return pdf_bytes
            return doc.tobytes(garbage=4, deflate=True)
        finally:
            doc.close()
    except Exception:
        return pdf_bytes


def _font_env() -> dict[str, str] | None:
    if not _FONT_CONFIG.is_file() or os.environ.get("FONTCONFIG_FILE"):
        return None
    env = {**os.environ, "FONTCONFIG_FILE": str(_FONT_CONFIG)}
    soffice = find_soffice()
    if soffice:
        bundled_fc = Path(soffice).resolve().parents[1] / "Resources" / "fontconfig"
        if bundled_fc.is_dir():
            env.setdefault("FONTCONFIG_PATH", str(bundled_fc))
    return env


def _cache_get(key: str) -> bytes | None:
    with _cache_lock:
        pdf = _cache.get(key)
        if pdf is not None:
            _cache.move_to_end(key)
        return pdf


def _cache_put(key: str, pdf: bytes) -> None:
    global _cache_size
    if len(pdf) > CACHE_BYTES // 4:
        return
    with _cache_lock:
        if key in _cache:
            return
        _cache[key] = pdf
        _cache_size += len(pdf)
        while _cache_size > CACHE_BYTES and _cache:
            _, dropped = _cache.popitem(last=False)
            _cache_size -= len(dropped)
