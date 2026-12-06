"""Local OCR that returns plain text plus one box per character.

The redactor needs to turn a character offset into pixels. That is only exact
when the recogniser hands back geometry per character, so this adapter keeps a
hard invariant: for every page, ``len(chars) == len(text)``. Newlines carry no
box and are the only entries allowed to be empty.
"""
from __future__ import annotations

import os
import threading
from pathlib import Path
from typing import Any, Iterable

from ...core.runtime_paths import model_cache_dir

try:
    import fitz
except ImportError:  # pragma: no cover - environments without the PDF bundle
    fitz = None  # type: ignore[assignment]


def _system_ram_gb() -> float:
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


def _default_ocr_concurrency() -> int:
    raw = str(os.environ.get("SZZZ_OCR_CONCURRENCY") or "").strip()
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
    return 3


def _reclaim_memory() -> None:
    import gc

    gc.collect()
    try:
        import ctypes

        ctypes.CDLL("libc.so.6").malloc_trim(0)
    except Exception:
        pass


RENDER_DPI = 200
_ocr_engine = None
_ocr_semaphore = threading.BoundedSemaphore(_default_ocr_concurrency())


class RapidOcrError(RuntimeError):
    pass


def _engine():
    global _ocr_engine
    try:
        from ...core.model_vault import install_ort_hook, require_model_access
    except ImportError:
        install_ort_hook = None  # type: ignore[assignment]
        require_model_access = None  # type: ignore[assignment]
    if install_ort_hook is not None:
        install_ort_hook()
    if require_model_access is not None:
        require_model_access("allow_ocr")
    if _ocr_engine is not None:
        return _ocr_engine
    try:
        from rapidocr import RapidOCR
    except ImportError as exc:
        raise RapidOcrError(
            "本机 RapidOCR 未安装。请进入 backend 目录执行："
            ".venv/bin/python -m pip install rapidocr onnxruntime "
            "-i https://pypi.tuna.tsinghua.edu.cn/simple"
        ) from exc
    from ...recognition.ner.pipeline import cpu_thread_budget

    cache = model_cache_dir().parent / "rapidocr"
    cache.mkdir(parents=True, exist_ok=True)
    _ocr_engine = RapidOCR(
        params={
            "Global.text_score": 0.5,
            "EngineConfig.onnxruntime.intra_op_num_threads": cpu_thread_budget(),
        }
    )
    return _ocr_engine


def extract_local_file(
    pdf_path: Path,
    *,
    dpi: int = RENDER_DPI,
    pages: Iterable[int] | None = None,
) -> dict[str, Any]:
    """Recognise pages and return text with per-character geometry.

    `pages` are 1-based; None means every page. `ocr_pages` stays aligned with
    the document, holding an empty dict for each page that was not recognised.
    """
    if fitz is None:
        raise RapidOcrError("本机 OCR 需要 PyMuPDF")
    try:
        from ...core.model_vault import require_model_access
    except ImportError:
        require_model_access = None  # type: ignore[assignment]
    if require_model_access is not None:
        require_model_access("allow_ocr")
    from ...core.job_progress import report_progress

    report_progress("pdf_ocr", 0, 0, "正在启动文字识别…")
    with _ocr_semaphore:
        engine = _engine()
        wanted = None if pages is None else {int(number) for number in pages}
        doc = fitz.open(pdf_path)
        results: list[dict[str, Any]] = []
        doc_total = len(doc)
        total = doc_total if wanted is None else sum(number + 1 in wanted for number in range(doc_total))
        completed = 0
        try:
            for page in doc:
                if wanted is None or page.number + 1 in wanted:
                    page_num = page.number + 1
                    report_progress("pdf_ocr", completed, total,
                                    f"正在识别扫描页面：{page_num}/{doc_total} 页")
                    results.append(_recognize_page(engine, page, dpi))
                    completed += 1
                    report_progress("pdf_ocr", completed, total,
                                    f"正在识别扫描页面：{page_num}/{doc_total} 页")
                else:
                    results.append({})
        finally:
            doc.close()
            _reclaim_memory()
    return {
        "markdown": "\n\n".join(page["text"] for page in results if page.get("text")),
        "ocr_pages": results,
        "total_pages": len(results),
        "model": "rapidocr/PP-OCRv6",
    }


# A picture smaller than this share of the page, or with a short side under
# this many pixels, is a logo or an icon rather than a document.
MIN_IMAGE_AREA_SHARE = 0.03
MIN_IMAGE_SIDE = 150


def recognize_page_images(page: Any) -> dict[str, Any] | None:
    """Recognise the pictures embedded in a page that has a text layer: a
    pasted ID card, a scanned signature page, a screenshot.

    Returns an OCR page in page points (scale 1) holding only text that the
    text layer does not already carry, or None when there is none. Its chars
    let the exporter black out the picture's pixels under a field."""
    if fitz is None or page.rotation:
        return None
    try:
        from ...core.model_vault import require_model_access
    except ImportError:
        require_model_access = None  # type: ignore[assignment]
    if require_model_access is not None:
        require_model_access("allow_ocr")

    import numpy as np

    page_rect = page.rect
    page_area = page_rect.width * page_rect.height
    pieces: list[dict[str, Any]] = []
    seen: set[int] = set()
    engine = None
    for info in page.get_images(full=True):
        xref = info[0]
        if xref in seen:
            continue
        seen.add(xref)
        try:
            placements = page.get_image_rects(xref, transform=True)
        except Exception:
            continue
        for rect, matrix in placements:
            # Rotated, skewed or mirrored placements would need a full
            # transform of every box; they are rare and left alone.
            if abs(matrix.b) > 1e-3 or abs(matrix.c) > 1e-3 or matrix.a <= 0 or matrix.d <= 0:
                continue
            visible = rect & page_rect
            if visible.is_empty:
                continue
            is_header_footer_banner = (
                visible.width >= page_rect.width * 0.22
                and visible.height >= 12.0
                and (visible.y0 <= page_rect.height * 0.22 or visible.y1 >= page_rect.height * 0.78)
            )
            if not is_header_footer_banner and visible.width * visible.height < MIN_IMAGE_AREA_SHARE * page_area:
                continue
            pixmap = _image_pixmap(page.parent, xref)
            if pixmap is None:
                continue
            if is_header_footer_banner:
                if pixmap.width < 120 or pixmap.height < 20:
                    continue
            elif min(pixmap.width, pixmap.height) < MIN_IMAGE_SIDE:
                continue
            image = np.frombuffer(pixmap.samples, dtype=np.uint8).reshape(
                pixmap.height, pixmap.width, pixmap.n
            )[:, :, :3]
            engine = engine or _engine()
            result = engine(image, return_word_box=True, return_single_char_box=True)
            raw_rows = _ocr_rows(result)
            clean_img, seal_rois = _clean_red_seal_rois(image)
            if clean_img is not None and seal_rois:
                raw_rows = _merge_seal_cleaned_rows(engine, clean_img, seal_rois, raw_rows)
            scale_x = rect.width / pixmap.width
            scale_y = rect.height / pixmap.height
            rows = [
                row
                for row in (_place_row(row, rect.x0, rect.y0, scale_x, scale_y) for row in raw_rows)
                if not _already_in_text_layer(page, row)
            ]
            if rows:
                pieces.append(_assemble_page(_layout_lines(rows)))
    if not pieces:
        return None
    return {
        "width": float(page_rect.width),
        "height": float(page_rect.height),
        "source": "embedded_images",
        **_join_pieces(pieces),
    }


def _image_pixmap(doc: Any, xref: int) -> Any:
    try:
        pixmap = fitz.Pixmap(doc, xref)
        if pixmap.alpha:
            pixmap = fitz.Pixmap(pixmap, 0)
        if pixmap.colorspace is None or pixmap.colorspace.n != 3:
            pixmap = fitz.Pixmap(fitz.csRGB, pixmap)
        return pixmap
    except Exception:
        return None


def _place_row(row: Row, x0: float, y0: float, scale_x: float, scale_y: float) -> Row:
    def place(box: list[float]) -> list[float]:
        return [x0 + box[0] * scale_x, y0 + box[1] * scale_y, x0 + box[2] * scale_x, y0 + box[3] * scale_y]

    text, box, units = row
    placed_units = None
    if units:
        placed_units = []
        for unit in units:
            unit_box = _bbox(unit[2]) if isinstance(unit, (list, tuple)) and len(unit) >= 3 else None
            if unit_box is None:
                placed_units = None
                break
            placed_units.append((unit[0], unit[1], place(unit_box)))
    return text, place(box), placed_units


def _already_in_text_layer(page: Any, row: Row) -> bool:
    text = "".join(row[0].split())
    if not text:
        return True
    layer = "".join((page.get_textbox(fitz.Rect(row[1])) or "").split())
    return bool(layer) and (text in layer or layer in text and len(layer) >= 0.8 * len(text))


def _join_pieces(pieces: list[dict[str, Any]]) -> dict[str, Any]:
    texts: list[str] = []
    lines: list[dict[str, Any]] = []
    chars: list[dict[str, Any]] = []
    line_offset = 0
    for piece in pieces:
        if texts:
            texts.append("\n")
            chars.append({"c": "\n", "bbox": None, "line": line_offset})
        texts.append(piece["text"])
        lines.extend(piece["lines"])
        chars.extend({**entry, "line": entry["line"] + line_offset} for entry in piece["chars"])
        line_offset += piece["text"].count("\n") + 1
    return {"text": "".join(texts), "lines": lines, "chars": chars}


def _recognize_page(engine: Any, page: Any, dpi: int) -> dict[str, Any]:
    import numpy as np

    pixmap = page.get_pixmap(dpi=dpi)
    image = np.frombuffer(pixmap.samples, dtype=np.uint8).reshape(
        pixmap.height, pixmap.width, pixmap.n
    )[:, :, :3]
    result = engine(image, return_word_box=True, return_single_char_box=True)
    raw_rows = _ocr_rows(result)
    clean_img, seal_rois = _clean_red_seal_rois(image)
    if clean_img is not None and seal_rois:
        raw_rows = _merge_seal_cleaned_rows(engine, clean_img, seal_rois, raw_rows)
    page_out = _assemble_page(_layout_lines(raw_rows))
    page_out["width"] = float(pixmap.width)
    page_out["height"] = float(pixmap.height)
    return page_out


def _clean_red_seal_rois(
    image: Any,
) -> tuple[Any | None, list[tuple[int, int, int, int]]]:
    """Detect red-seal ROIs in <0.2ms on a coarse grid and produce a red-dropout
    copy of only those ROIs (~2ms) so black printed/handwritten text underneath
    a red stamp is recovered intact."""
    import numpy as np

    try:
        import cv2
    except ImportError:
        return None, []
    H, W = image.shape[:2]
    if H < 64 or W < 64:
        return None, []
    step = 8
    small = image[::step, ::step]
    sr = small[:, :, 0].astype(np.int16)
    sg = small[:, :, 1].astype(np.int16)
    sb = small[:, :, 2].astype(np.int16)
    sred = (sr - sg >= 24) & (sr - sb >= 20) & (sr >= 95)
    if int(np.count_nonzero(sred)) < 6:
        return None, []

    dil = cv2.dilate(
        sred.astype(np.uint8),
        cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5)),
    )
    num, _, stats, _ = cv2.connectedComponentsWithStats(dil, connectivity=8)
    rois: list[tuple[int, int, int, int]] = []
    cleaned = None
    for idx in range(1, num):
        sx, sy, sw, sh, area = (int(v) for v in stats[idx])
        if area < 5 or sw < 3 or sh < 3:
            continue
        pad_x = max(24, sw * step // 3)
        pad_y = max(16, sh * step // 4)
        x0 = max(0, sx * step - pad_x)
        y0 = max(0, sy * step - pad_y)
        x1 = min(W, (sx + sw) * step + pad_x)
        y1 = min(H, (sy + sh) * step + pad_y)
        if (x1 - x0) * (y1 - y0) > H * W * 0.65:
            continue
        if cleaned is None:
            cleaned = image.copy()
        roi = cleaned[y0:y1, x0:x1]
        r = roi[:, :, 0]
        g = roi[:, :, 1]
        b = roi[:, :, 2]
        min_gb = np.minimum(g, b)
        red_diff = r.astype(np.int16) - min_gb.astype(np.int16)
        is_red_tint = red_diff >= 12
        strong_red = red_diff >= 35
        if not np.any(strong_red):
            continue
        r_seal = float(np.percentile(r[strong_red], 75))
        thresh = max(125.0, r_seal - 35.0)
        pure_red = is_red_tint & (r >= thresh)
        dark_red = is_red_tint & (~pure_red)
        roi[pure_red] = 255
        roi[dark_red, 0] = min_gb[dark_red]
        roi[dark_red, 1] = min_gb[dark_red]
        roi[dark_red, 2] = min_gb[dark_red]

        # Reconnect dark characters cut by opaque red seal rings/strokes
        gray_roi = cv2.cvtColor(roi, cv2.COLOR_RGB2GRAY)
        dark_ink = (gray_roi < 135).astype(np.uint8)
        bridged = cv2.morphologyEx(
            dark_ink,
            cv2.MORPH_CLOSE,
            cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (9, 9)),
        )
        restore_bridge = pure_red & (bridged > 0)
        roi[restore_bridge] = 45
        rois.append((x0, y0, x1, y1))
    return cleaned, rois


def _merge_seal_cleaned_rows(
    engine: Any,
    cleaned_image: Any,
    seal_rois: list[tuple[int, int, int, int]],
    raw_rows: list[Row],
) -> list[Row]:
    """Run OCR on the red-seal-free ROI crop(s) and replace garbled/truncated
    raw OCR rows inside the seal zone with the clean underlying text rows."""
    merged = list(raw_rows)
    for rx0, ry0, rx1, ry1 in seal_rois:
        crop = cleaned_image[ry0:ry1, rx0:rx1]
        if crop.size == 0 or min(crop.shape[0], crop.shape[1]) < 24:
            continue
        try:
            sub_res = engine(crop, return_word_box=True, return_single_char_box=True)
        except Exception:
            continue
        clean_rows = [
            _place_row(row, float(rx0), float(ry0), 1.0, 1.0)
            for row in _ocr_rows(sub_res)
        ]
        if not clean_rows:
            continue
        for c_row in clean_rows:
            c_text, c_box, _ = c_row
            c_compact = "".join(c_text.split())
            if len(c_compact) < 2:
                continue
            c_w = max(1.0, float(c_box[2] - c_box[0]))
            c_h = max(1.0, float(c_box[3] - c_box[1]))
            # Reject vertical multi-line strips (e.g. rightmost characters of several lines under a straddle seal)
            if c_h > c_w * 1.35:
                continue
            overlapping_indices: list[int] = []
            already_covered = False
            for idx, r_row in enumerate(merged):
                r_text, r_box, _ = r_row
                v_overlap = min(c_box[3], r_box[3]) - max(c_box[1], r_box[1])
                min_h = max(1.0, min(c_h, r_box[3] - r_box[1]))
                h_overlap = min(c_box[2], r_box[2]) - max(c_box[0], r_box[0])
                if v_overlap >= 0.45 * min_h and h_overlap > -min_h:
                    r_compact = "".join(r_text.split())
                    if c_compact in r_compact and len(r_compact) >= len(c_compact):
                        already_covered = True
                        break
                    r_w = max(1.0, float(r_box[2] - r_box[0]))
                    in_roi_w = min(float(r_box[2]), float(rx1)) - max(float(r_box[0]), float(rx0))
                    # Never replace a wider text line that extends outside the seal ROI crop
                    if in_roi_w < 0.8 * r_w:
                        already_covered = True
                        break
                    overlapping_indices.append(idx)
            if already_covered:
                continue
            if overlapping_indices:
                span_y = max(merged[i][1][3] for i in overlapping_indices) - min(
                    merged[i][1][1] for i in overlapping_indices
                )
                if span_y > c_h * 1.6:
                    continue
                prev_chars = sum(len("".join(merged[i][0].split())) for i in overlapping_indices)
                # Replace fragmented/truncated rows inside the ROI only when clean OCR recovers strictly more characters
                if len(c_compact) > prev_chars:
                    for idx in reversed(overlapping_indices):
                        merged.pop(idx)
                    merged.append(c_row)
            else:
                merged.append(c_row)
    return merged


Row = tuple[str, list[float], Any]


def _assemble_page(visual_lines: list[list[Row]]) -> dict[str, Any]:
    """Join boxes into page text. Boxes on one visual line are separated by
    nothing, a space, or a tab (a wide gap, as between table cells); visual
    lines by a newline. Separators carry no box."""
    lines: list[dict[str, Any]] = []
    chars: list[dict[str, Any]] = []
    parts: list[str] = []
    for line_index, visual_line in enumerate(visual_lines):
        if line_index:
            parts.append("\n")
            chars.append({"c": "\n", "bbox": None, "line": line_index})
        previous: Row | None = None
        for row in visual_line:
            text, box, units = row
            if previous is not None:
                separator = _separator(previous, row)
                if separator:
                    parts.append(separator)
                    chars.append({"c": separator, "bbox": None, "line": line_index})
            parts.append(text)
            lines.append({"text": text, "bbox": box})
            chars.extend(_line_chars(text, box, units, line_index))
            previous = row

    page_text = "".join(parts)
    if len(chars) != len(page_text):  # pragma: no cover - guarded by tests
        raise RapidOcrError("OCR 字符坐标与文本长度不一致，已中止以免脱敏错位")
    return {"text": page_text, "lines": lines, "chars": chars}


def _separator(left: Row, right: Row) -> str:
    height = min(left[1][3] - left[1][1], right[1][3] - right[1][1])
    gap = right[1][0] - left[1][2]
    # Keep fill-in date fragments on a single space even if the blank was wide (e.g. "2026年   10月   19日")
    if gap > 1.5 * height:
        l_txt = left[0].rstrip()
        r_txt = right[0].lstrip()
        if (
            l_txt.endswith(("年", "月", "日期：", "日期:"))
            or r_txt.startswith(("年", "月", "日"))
            or (l_txt[-1:].isdigit() and r_txt.startswith(("年", "月", "日")))
        ):
            return " "
        return "\t"
    if gap > 0.3 * height:
        return " "
    if left[0][-1:].isascii() and right[0][:1].isascii() and left[0][-1:].isalnum() and right[0][:1].isalnum():
        return " "
    return ""


def _rows_in_reading_order(result: Any) -> list[Row]:
    return [row for line in _layout_lines(_ocr_rows(result)) for row in line]


def _layout_lines(rows: list[Row]) -> list[list[Row]]:
    """Reading order from box geometry alone, without a layout model.

    Detection order is not reading order. Boxes that overlap vertically by at
    least half the smaller height share a visual line. A run of lines that all
    keep clear of one vertical gutter, with text on both sides in at least two
    of them, is read as columns: left column first, then right. Both columns
    must be wide, so a label column beside its values stays on shared lines.
    """
    bands = _visual_lines(rows)
    if len(bands) < 2:
        return bands
    out: list[list[Row]] = []
    index = 0
    while index < len(bands):
        split = _column_run(bands, index)
        if split is None:
            out.append(bands[index])
            index += 1
            continue
        end, gutter = split
        members = [row for band in bands[index:end] for row in band]
        out.extend(_layout_lines([row for row in members if row[1][2] <= gutter]))
        out.extend(_layout_lines([row for row in members if row[1][0] >= gutter]))
        index = end
    return out


def _visual_lines(rows: list[Row]) -> list[list[Row]]:
    # A line is measured by its shortest box, not by the union of its boxes:
    # a tall seal or stamp fragment would otherwise chain the lines it spans.
    ordered = sorted(rows, key=lambda row: (row[1][1] + row[1][3]) / 2)
    lines: list[list[Row]] = []
    anchors: list[list[float]] = []
    for row in ordered:
        top, bottom = row[1][1], row[1][3]
        if lines:
            anchor = anchors[-1]
            overlap = min(bottom, anchor[3]) - max(top, anchor[1])
            if overlap >= 0.5 * min(bottom - top, anchor[3] - anchor[1]):
                lines[-1].append(row)
                if bottom - top < anchor[3] - anchor[1]:
                    anchors[-1] = row[1]
                continue
        lines.append([row])
        anchors.append(row[1])
    return [sorted(line, key=lambda item: item[1][0]) for line in lines]


_MIN_COLUMN_SHARE = 0.25


def _column_run(bands: list[list[Row]], start: int) -> tuple[int, float] | None:
    """The longest run of lines from `start` that share a column gutter, as
    (end index, gutter x). The run starts and ends on lines with text on both
    sides; lines on one side only are read in plain top-down order."""
    first = bands[start]
    if len(first) < 2:
        return None
    best: tuple[int, float] | None = None
    for gutter_left, gutter_right in _gaps(first):
        min_width = 0.5 * min(row[1][3] - row[1][1] for row in first)
        end = start
        both_sides = 0
        labels = 0
        last_both = start
        last_gutter = (gutter_left, gutter_right)
        while end < len(bands):
            narrowed = _narrow_gutter(bands[end], gutter_left, gutter_right)
            if narrowed is None or narrowed[1] - narrowed[0] < min_width:
                break
            gutter_left, gutter_right = narrowed
            band = bands[end]
            left = [row for row in band if row[1][2] <= gutter_left]
            right = any(row[1][0] >= gutter_right for row in band)
            if left and right:
                both_sides += 1
                labels += left[-1][0].rstrip().endswith((":", "："))
                last_both = end
                last_gutter = narrowed
            end += 1
        # Text ending in a colon beside the gutter is a label and its value,
        # not two columns.
        if both_sides < 2 or labels * 2 >= both_sides:
            continue
        gutter_left, gutter_right = last_gutter
        run = [row for band in bands[start:last_both + 1] for row in band]
        x0 = min(row[1][0] for row in run)
        x1 = max(row[1][2] for row in run)
        left_width = max(row[1][2] for row in run if row[1][2] <= gutter_left) - x0
        right_width = x1 - min(row[1][0] for row in run if row[1][0] >= gutter_right)
        if min(left_width, right_width) < _MIN_COLUMN_SHARE * (x1 - x0):
            continue
        if best is None or last_both + 1 > best[0]:
            best = (last_both + 1, (gutter_left + gutter_right) / 2)
    return best


def _narrow_gutter(band: list[Row], left: float, right: float) -> tuple[float, float] | None:
    """Shrink the gutter to stay clear of `band`, or None when a box sits
    inside it or spans it."""
    for row in band:
        x0, x1 = row[1][0], row[1][2]
        if x1 <= left or x0 >= right:
            continue
        if x0 < left and x1 < right:
            left = x1
        elif x0 > left and x1 > right:
            right = x0
        else:
            return None
    return (left, right) if right > left else None


def _gaps(band: list[Row]) -> list[tuple[float, float]]:
    height = min(row[1][3] - row[1][1] for row in band)
    gaps = []
    reach = band[0][1][2]
    for row in band[1:]:
        if row[1][0] - reach >= 0.5 * height:
            gaps.append((reach, row[1][0]))
        reach = max(reach, row[1][2])
    return gaps


def _ocr_rows(result: Any) -> list[Row]:
    if result is None:
        return []
    texts = list(getattr(result, "txts", None) or ())
    raw_boxes = getattr(result, "boxes", None)
    boxes = list(raw_boxes) if raw_boxes is not None else []
    raw_words = getattr(result, "word_results", None)
    words = list(raw_words) if raw_words is not None else []
    rows: list[Row] = []
    for index, raw_text in enumerate(texts):
        text = str(raw_text or "")
        if not text:
            continue
        box = _bbox(boxes[index]) if index < len(boxes) else None
        if box is None:
            continue
        rows.append((text, box, words[index] if index < len(words) else None))
    return rows


def _line_chars(
    text: str, box: list[float], units: Any, line_index: int
) -> list[dict[str, Any]]:
    # The per-character grouping is documented as loosely typed. When it does
    # not line up with the text, spread the line box by character width.
    boxes = _char_boxes(text, units) or _spread(box, text)
    return [
        {"c": char, "bbox": boxes[offset], "line": line_index}
        for offset, char in enumerate(text)
    ]


def _char_boxes(text: str, units: Any) -> list[list[float]]:
    """One box per character of `text`. Chinese comes back one character per
    unit; a Latin word or a number comes back as one unit, whose box is split
    across its characters by width. Spaces take the gap between neighbours."""
    boxes: list[list[float] | None] = [None] * len(text)
    cursor = 0
    for unit in units or ():
        if not isinstance(unit, (list, tuple)) or len(unit) < 3:
            return []
        word = str(unit[0] or "")
        box = _bbox(unit[2])
        if not word or box is None:
            return []
        position = text.find(word, cursor)
        if position < 0:
            return []
        for offset, part in enumerate(_spread(box, word)):
            boxes[position + offset] = part
        cursor = position + len(word)
    for index, char in enumerate(text):
        if boxes[index] is not None:
            continue
        if not char.isspace():
            return []
        left = next((boxes[i] for i in range(index - 1, -1, -1) if boxes[i] is not None), None)
        right = next((boxes[i] for i in range(index + 1, len(text)) if boxes[i] is not None), None)
        if left is None and right is None:
            return []
        edge = left or right
        x0 = left[2] if left else right[0] - 1.0
        x1 = max(right[0] if right else left[2] + 1.0, x0 + 0.5)
        boxes[index] = [x0, edge[1], x1, edge[3]]
    return boxes  # type: ignore[return-value]


def _unit_boxes(units: Any) -> list[list[float]]:
    boxes: list[list[float]] = []
    for unit in units or ():
        if not isinstance(unit, (list, tuple)) or len(unit) < 3:
            return []
        char = str(unit[0] or "")
        box = _bbox(unit[2])
        if len(char) != 1 or box is None:
            return []
        boxes.append(box)
    return boxes


def _spread(box: list[float], text: str) -> list[list[float]]:
    """Split a box across the characters of `text`, a Chinese character being
    about twice as wide as a digit or Latin letter."""
    if not text:
        return []
    x0, y0, x1, y1 = box
    weights = [0.3 if char.isspace() else 1.0 if ord(char) > 0x2E7F else 0.55 for char in text]
    scale = (x1 - x0) / sum(weights)
    boxes = []
    left = x0
    for weight in weights:
        right = left + weight * scale
        boxes.append([left, y0, right, y1])
        left = right
    return boxes


def _bbox(raw: Any) -> list[float] | None:
    if raw is None:
        return None
    try:
        points = [(float(point[0]), float(point[1])) for point in raw]
    except (TypeError, ValueError, IndexError):
        try:
            x0, y0, x1, y1 = (float(value) for value in raw)
        except (TypeError, ValueError):
            return None
        return [min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)]
    if not points:
        return None
    xs = [point[0] for point in points]
    ys = [point[1] for point in points]
    if max(xs) <= min(xs) or max(ys) <= min(ys):
        return None
    return [min(xs), min(ys), max(xs), max(ys)]
