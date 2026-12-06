"""Turn a scan into a searchable PDF so redaction uses ordinary text geometry.

A scanned page carries no text, so every field has to be placed from OCR boxes.
Interpolating inside a paragraph box puts masks on the wrong characters. The
standard answer is a "sandwich" PDF: keep the page image, and write the
recognised text underneath it, invisibly, at the position OCR reported. After
that `page.search_for()` and `page.get_text("rawdict")` locate fields with real
glyph boxes, exactly as they do for a born-digital PDF.

When the recogniser supplies per-character boxes, each glyph is written on its
own cell so offsets map to pixels without guessing. Line boxes are the fallback
when only line geometry is available.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Iterable

try:
    import fitz
except ImportError:  # pragma: no cover - environments without the PDF bundle
    fitz = None  # type: ignore[assignment]


CJK_FONT = "china-ss"
# Below this the glyphs carry no usable geometry and MuPDF may drop them.
_MIN_FONTSIZE = 0.6
_INVISIBLE = 3  # PDF text rendering mode 3: neither filled nor stroked.


def embed_ocr_text_layer(
    input_path: Path,
    output_path: Path,
    ocr_pages: Iterable[dict[str, Any]],
) -> dict[str, Any]:
    """Write OCR geometry into `input_path` as invisible text, page by page."""
    if fitz is None:
        raise RuntimeError("生成可搜索 PDF 需要 PyMuPDF")
    pages = list(ocr_pages or [])
    if not pages:
        raise ValueError("没有可用的 OCR 版面数据，无法生成可搜索 PDF")

    font = fitz.Font(CJK_FONT)
    doc = fitz.open(input_path)
    written = 0
    skipped: list[str] = []
    try:
        for page_index, page in enumerate(doc):
            if page_index >= len(pages):
                break
            source = pages[page_index] or {}
            scale = _page_scale(page, source)
            if scale is None:
                skipped.append(f"第{page_index + 1}页缺少 OCR 页面尺寸")
                continue
            scale_x, scale_y = scale
            rot = int(getattr(page, "rotation", 0) or 0) % 360
            derot = getattr(page, "derotation_matrix", None) if rot else None
            vis_rect = fitz.Rect(page.rect)
            unrot_bounds = (
                fitz.Rect(page.cropbox)
                if (page.cropbox and page.cropbox.width > 0 and page.cropbox.height > 0)
                else vis_rect
            )
            writer = fitz.TextWriter(unrot_bounds)
            used = _append_chars(
                writer, font, source.get("chars") or [], scale_x, scale_y, vis_rect, unrot_bounds, rot, derot
            )
            if not used:
                for line in source.get("lines") or source.get("blocks") or []:
                    if _append_line(writer, font, line, scale_x, scale_y, vis_rect, unrot_bounds, rot, derot):
                        used += 1
            if used:
                # PyMuPDF TextWriter.write_text flips Y against page.rect.height.
                # On 90°/270° rotated pages, page.rect.height is the rotated width,
                # so temporarily unrotating the page ensures unrot_bounds coordinates
                # land at the exact unrotated positions before restoring /Rotate.
                if rot:
                    page.set_rotation(0)
                try:
                    writer.write_text(page, render_mode=_INVISIBLE)
                finally:
                    if rot:
                        page.set_rotation(rot)
                written += used
        output_path.parent.mkdir(parents=True, exist_ok=True)
        doc.save(str(output_path), garbage=4, deflate=True)
    finally:
        doc.close()
    return {"lines_written": written, "pages": len(pages), "skipped": skipped}


def _page_scale(page: Any, source: dict[str, Any]) -> tuple[float, float] | None:
    try:
        width = float(source.get("width") or 0)
        height = float(source.get("height") or 0)
    except (TypeError, ValueError):
        return None
    if width <= 0 or height <= 0:
        return None
    return page.rect.width / width, page.rect.height / height


def _append_chars(
    writer: Any,
    font: Any,
    chars: Iterable[Any],
    scale_x: float,
    scale_y: float,
    vis_rect: Any,
    unrot_bounds: Any,
    rot: int = 0,
    derot: Any = None,
) -> int:
    used = 0
    for entry in chars:
        if not isinstance(entry, dict):
            continue
        text = str(entry.get("c") or "")
        if not text or text.isspace():
            continue
        if _append_line(
            writer,
            font,
            {"text": text, "bbox": entry.get("bbox")},
            scale_x,
            scale_y,
            vis_rect,
            unrot_bounds,
            rot,
            derot,
        ):
            used += 1
    return used


def _append_line(
    writer: Any,
    font: Any,
    line: dict[str, Any],
    scale_x: float,
    scale_y: float,
    vis_rect: Any,
    unrot_bounds: Any | None = None,
    rot: int = 0,
    derot: Any = None,
) -> bool:
    if not isinstance(line, dict):
        return False
    text = " ".join(str(line.get("text") or "").split())
    bbox = line.get("bbox")
    if not text or not isinstance(bbox, (list, tuple)) or len(bbox) != 4:
        return False
    try:
        x0, y0, x1, y1 = (float(value) for value in bbox)
    except (TypeError, ValueError):
        return False
    if hasattr(vis_rect, "rect"):
        page_obj = vis_rect
        vis_rect = page_obj.rect
        unrot_bounds = getattr(page_obj, "cropbox", vis_rect) or vis_rect
        rot = int(getattr(page_obj, "rotation", 0) or 0) % 360
        derot = getattr(page_obj, "derotation_matrix", None) if rot else None
    if unrot_bounds is None:
        unrot_bounds = vis_rect

    v_rect = fitz.Rect(x0 * scale_x, y0 * scale_y, x1 * scale_x, y1 * scale_y) & vis_rect
    if v_rect.width <= 0 or v_rect.height <= 0:
        return False

    # On rotated pages (90/180/270) with multi-character lines, slice the visual
    # line box into per-character visual cells and derotate each cell into
    # unrotated page coordinates so characters follow the visual reading axis.
    compact_chars = [ch for ch in text if not ch.isspace()]
    if rot and derot is not None and len(compact_chars) > 1:
        units = [max(font.text_length(ch, fontsize=1), 0.25) for ch in compact_chars]
        total_u = sum(units) or 1.0
        cursor_u = 0.0
        wrote_any = False
        for ch, u_w in zip(compact_chars, units):
            cx0 = v_rect.x0 + v_rect.width * (cursor_u / total_u)
            cursor_u += u_w
            cx1 = v_rect.x0 + v_rect.width * (cursor_u / total_u)
            cv = fitz.Rect(cx0, v_rect.y0, cx1, v_rect.y1)
            cu = (cv * derot) & unrot_bounds
            if cu.width <= 0 or cu.height <= 0:
                continue
            fs = min(cu.width / u_w, cu.height)
            if fs < _MIN_FONTSIZE:
                continue
            rh = (font.ascender - font.descender) * fs
            top = cu.y0 + max(0.0, (cu.height - rh) / 2)
            base = min(top + font.ascender * fs, unrot_bounds.y1)
            writer.append(fitz.Point(cu.x0, base), ch, font=font, fontsize=fs)
            wrote_any = True
        return wrote_any

    rect = ((v_rect * derot) & unrot_bounds) if (rot and derot is not None) else (v_rect & unrot_bounds)
    if rect.width <= 0 or rect.height <= 0:
        return False

    unit = font.text_length(text, fontsize=1)
    if unit <= 0:
        return False
    fontsize = min(rect.width / unit, rect.height)
    if fontsize < _MIN_FONTSIZE:
        return False
    run_height = (font.ascender - font.descender) * fontsize
    top = rect.y0 + max(0.0, (rect.height - run_height) / 2)
    baseline = min(top + font.ascender * fontsize, unrot_bounds.y1)
    writer.append(fitz.Point(rect.x0, baseline), text, font=font, fontsize=fontsize)
    return True
