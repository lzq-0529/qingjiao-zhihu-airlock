"""Resolve the source-text span under a user-drawn PDF box or cross-line drag.

Manual field picking drags across one or more lines on a page. The recogniser
(or the PDF text layer) already knows which characters sit there; this module
turns that geometry into ``(start, end, original_text)`` offsets in the same
``source_text`` the rest of the workbench uses.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

try:
    import fitz
except ImportError:  # pragma: no cover
    fitz = None  # type: ignore[assignment]


_PUNCT_ONLY = re.compile(
    r"^[\s"
    r"：:，,。．.;；、！!？?·\-—–＿_"
    r"（）()【】\[\]《》〈〉＜＞«»‹›\"\"\'\'“”‘’"
    r"]+$"
)


def text_ranges_at_region(
    *,
    pdf_path: Path | None = None,
    page: int,
    bbox: list[float],
    source_text: str,
    remote_ocr_pages: list[dict[str, Any]] | None = None,
    coordinate_space: str = "normalized",
    start_point: list[float] | None = None,
    end_point: list[float] | None = None,
) -> list[dict[str, Any]]:
    """Return source-text ranges covered by one page box or cross-line drag.

    Prefers per-character OCR geometry when present (scanned sandwich path).
    Falls back to clipping the PDF text layer for born-digital pages.
    """
    if page < 1:
        raise ValueError("页码从 1 开始")
    if coordinate_space != "normalized":
        raise ValueError("目前只支持归一化页面坐标")
    if not isinstance(bbox, (list, tuple)) or len(bbox) != 4:
        raise ValueError("框选区域无效")
    try:
        x0, y0, x1, y1 = (float(value) for value in bbox)
    except (TypeError, ValueError) as exc:
        raise ValueError("框选区域无效") from exc
    if not (0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1):
        raise ValueError("框选区域超出页面")

    sp = _parse_point(start_point)
    ep = _parse_point(end_point)

    snippet, ink_box, line_boxes = _snippet_from_ocr(
        remote_ocr_pages, page, x0, y0, x1, y1, sp, ep
    )
    if not snippet and pdf_path is not None:
        snippet, ink_box, line_boxes = _snippet_from_pdf(
            pdf_path, page, x0, y0, x1, y1, sp, ep
        )
    snippet = _normalize_snippet(snippet)
    snippet = _strip_edge_punct(snippet)
    if not snippet or _PUNCT_ONLY.match(snippet):
        return []

    found = [
        (start, end, original)
        for start, end, original in _locate_in_source(source_text, snippet)
        if original and not _PUNCT_ONLY.match(original)
    ]
    # Every occurrence of the picked text becomes a field, but only a lone match
    # is known to be the one under the box. The others are placed by the next
    # layout pass instead of all stacking on the drawn box.
    placed = len(found) == 1
    return [
        {
            "start": start,
            "end": end,
            "original_text": original,
            **(
                {
                    "page": page,
                    "bbox": ink_box or [x0, y0, x1, y1],
                    **({"bboxes": line_boxes} if line_boxes else {}),
                    "coordinate_space": "normalized",
                }
                if placed
                else {}
            ),
        }
        for start, end, original in found
    ]


def _parse_point(raw: Any) -> tuple[float, float] | None:
    if not isinstance(raw, (list, tuple)) or len(raw) != 2:
        return None
    try:
        px, py = float(raw[0]), float(raw[1])
    except (TypeError, ValueError):
        return None
    if 0.0 <= px <= 1.0 and 0.0 <= py <= 1.0:
        return px, py
    return None


def _select_chars_flow(
    glyphs: list[dict[str, Any]],
    width: float,
    height: float,
    x0: float,
    y0: float,
    x1: float,
    y1: float,
    start_point: tuple[float, float] | None,
    end_point: tuple[float, float] | None,
) -> tuple[str, list[float] | None, list[list[float]]]:
    if not glyphs or width <= 0 or height <= 0:
        return "", None, []
    sx, sy = (start_point[0] * width, start_point[1] * height) if start_point else (x0 * width, y0 * height)
    ex, ey = (end_point[0] * width, end_point[1] * height) if end_point else (x1 * width, y1 * height)
    rx0, rx1 = min(sx, ex), max(sx, ex)
    ry0, ry1 = min(sy, ey), max(sy, ey)

    heights = sorted(g["h"] for g in glyphs if g["h"] > 0)
    med_h = heights[len(heights) // 2] if heights else 12.0

    sorted_glyphs = sorted(glyphs, key=lambda g: (g["cy"], g["x0"]))
    rows: list[dict[str, Any]] = []
    for g in sorted_glyphs:
        gh = g["h"] if g["h"] > 0 else med_h
        matched = next(
            (
                r
                for r in rows
                if abs(r["cy"] - g["cy"]) <= max(4.0, min(r["med_h"], gh) * 0.55)
            ),
            None,
        )
        if matched is None:
            rows.append(
                {
                    "chars": [g],
                    "y0": g["y0"],
                    "y1": g["y1"],
                    "cy": g["cy"],
                    "med_h": gh,
                }
            )
        else:
            matched["chars"].append(g)
            matched["y0"] = min(matched["y0"], g["y0"])
            matched["y1"] = max(matched["y1"], g["y1"])
            matched["cy"] = (matched["y0"] + matched["y1"]) / 2

    rows.sort(key=lambda r: r["cy"])
    for r in rows:
        r["chars"].sort(key=lambda g: g["x0"])
        segments: list[dict[str, Any]] = []
        gap_limit = max(40.0, (r["med_h"] or med_h) * 4.5)
        for g in r["chars"]:
            if not segments or g["x0"] - segments[-1]["x1"] > gap_limit:
                segments.append({"chars": [g], "x0": g["x0"], "x1": g["x1"]})
            else:
                segments[-1]["chars"].append(g)
                segments[-1]["x0"] = min(segments[-1]["x0"], g["x0"])
                segments[-1]["x1"] = max(segments[-1]["x1"], g["x1"])
        r["segments"] = segments

    single_line = (ry1 - ry0) < med_h * 0.65
    picked_rows: list[list[dict[str, Any]]] = []
    if single_line:
        for r in rows:
            if not (r["y0"] <= ry1 + 2 and r["y1"] >= ry0 - 2):
                continue
            rc = [
                g
                for g in r["chars"]
                if rx0 <= g["cx"] <= rx1 and ry0 - 2 <= g["cy"] <= ry1 + 2
            ]
            if rc:
                picked_rows.append(rc)
    else:
        touched = [
            r
            for r in rows
            if r["y1"] >= ry0
            and r["y0"] <= ry1
            and (ry0 - med_h * 0.38) <= r["cy"] <= (ry1 + med_h * 0.38)
        ]
        if len(touched) == 1:
            rc = [g for g in touched[0]["chars"] if rx0 <= g["cx"] <= rx1]
            if rc:
                picked_rows.append(rc)
        elif len(touched) >= 2:
            p_top = (sx, sy) if sy <= ey else (ex, ey)
            p_bot = (ex, ey) if sy <= ey else (sx, sy)
            first_row, last_row = touched[0], touched[-1]
            first_seg = _closest_seg(first_row["segments"], p_top[0])
            last_seg = _closest_seg(last_row["segments"], p_bot[0])
            col_x0 = (min(first_seg["x0"], last_seg["x0"]) if first_seg and last_seg else rx0) - med_h * 1.5
            col_x1 = (max(first_seg["x1"], last_seg["x1"]) if first_seg and last_seg else rx1) + med_h * 1.5

            def col_chars(row: dict[str, Any]) -> list[dict[str, Any]]:
                return [
                    g
                    for seg in row["segments"]
                    if seg["x1"] >= col_x0 and seg["x0"] <= col_x1
                    for g in seg["chars"]
                ]

            first_chars = [g for g in col_chars(first_row) if g["cx"] >= p_top[0]]
            last_chars = [g for g in col_chars(last_row) if g["cx"] <= p_bot[0]]
            if first_chars:
                picked_rows.append(first_chars)
            for mid in touched[1:-1]:
                mc = col_chars(mid)
                if mc:
                    picked_rows.append(mc)
            if last_chars:
                picked_rows.append(last_chars)

    if not picked_rows:
        return "", None, []
    all_boxes: list[list[float]] = []
    line_boxes: list[list[float]] = []
    lines_text: list[str] = []
    for rc in picked_rows:
        lines_text.append("".join(g["c"] for g in rc))
        non_space = [g for g in rc if not g["c"].isspace()] or rc
        row_boxes = [[g["x0"], g["y0"], g["x1"], g["y1"]] for g in non_space]
        all_boxes.extend(row_boxes)
        ub = _normalized_union(row_boxes, width, height)
        if ub:
            line_boxes.append(ub)
    return "\n".join(lines_text), _normalized_union(all_boxes, width, height), line_boxes


def _closest_seg(segments: list[dict[str, Any]], x: float) -> dict[str, Any] | None:
    if not segments:
        return None
    return min(
        segments,
        key=lambda s: s["x0"] - x if x < s["x0"] else (x - s["x1"] if x > s["x1"] else 0.0),
    )


def _glyph_from_box(ch: str, raw: Any) -> dict[str, Any] | None:
    if not ch or ch == "\n" or not isinstance(raw, (list, tuple)) or len(raw) != 4:
        return None
    try:
        bx0, by0, bx1, by1 = (float(v) for v in raw)
    except (TypeError, ValueError):
        return None
    if bx1 <= bx0 or by1 <= by0:
        return None
    return {
        "c": ch,
        "x0": bx0,
        "y0": by0,
        "x1": bx1,
        "y1": by1,
        "w": bx1 - bx0,
        "h": by1 - by0,
        "cx": (bx0 + bx1) / 2,
        "cy": (by0 + by1) / 2,
    }


def _snippet_from_ocr(
    remote_ocr_pages: list[dict[str, Any]] | None,
    page: int,
    x0: float,
    y0: float,
    x1: float,
    y1: float,
    start_point: tuple[float, float] | None = None,
    end_point: tuple[float, float] | None = None,
) -> tuple[str, list[float] | None, list[list[float]]]:
    pages = list(remote_ocr_pages or [])
    if page > len(pages):
        return "", None, []
    source = pages[page - 1] or {}
    try:
        width = float(source.get("width") or 0)
        height = float(source.get("height") or 0)
    except (TypeError, ValueError):
        return "", None, []
    if width <= 0 or height <= 0:
        return "", None, []

    glyphs: list[dict[str, Any]] = []
    for entry in source.get("chars") or []:
        if not isinstance(entry, dict):
            continue
        g = _glyph_from_box(str(entry.get("c") or ""), entry.get("bbox"))
        if g is not None:
            glyphs.append(g)

    if not glyphs:
        for line in source.get("lines") or source.get("blocks") or []:
            if not isinstance(line, dict):
                continue
            raw_text = str(line.get("text") or "")
            box = line.get("bbox")
            if not raw_text or not isinstance(box, (list, tuple)) or len(box) != 4:
                continue
            try:
                lx0, ly0, lx1, ly1 = (float(v) for v in box)
            except (TypeError, ValueError):
                continue
            if lx1 <= lx0 or ly1 <= ly0:
                continue
            sub_lines = [s.strip() for s in raw_text.splitlines() if s.strip()]
            if not sub_lines:
                continue
            row_h = (ly1 - ly0) / len(sub_lines)
            for r_idx, sub in enumerate(sub_lines):
                ry0 = ly0 + r_idx * row_h
                ry1 = ry0 + row_h
                weights = [1.0 if ord(ch) > 127 else 0.55 for ch in sub]
                total_w = max(sum(weights), 0.01)
                adv = 0.0
                for ch, w in zip(sub, weights):
                    cx0 = lx0 + (lx1 - lx0) * adv / total_w
                    adv += w
                    cx1 = lx0 + (lx1 - lx0) * adv / total_w
                    g = _glyph_from_box(ch, [cx0, ry0, cx1, ry1])
                    if g is not None:
                        glyphs.append(g)

    return _select_chars_flow(glyphs, width, height, x0, y0, x1, y1, start_point, end_point)


def _snippet_from_pdf(
    pdf_path: Path,
    page: int,
    x0: float,
    y0: float,
    x1: float,
    y1: float,
    start_point: tuple[float, float] | None = None,
    end_point: tuple[float, float] | None = None,
) -> tuple[str, list[float] | None, list[list[float]]]:
    if fitz is None:
        return "", None, []
    doc = fitz.open(pdf_path)
    try:
        if page > len(doc):
            return "", None, []
        pdf_page = doc[page - 1]
        vis_rect = pdf_page.rect
        unrot_rect = pdf_page.cropbox if (pdf_page.cropbox and pdf_page.cropbox.width > 0 and pdf_page.cropbox.height > 0) else vis_rect
        rot = getattr(pdf_page, "rotation", 0)
        rot_mat = getattr(pdf_page, "rotation_matrix", None)
        derot_mat = getattr(pdf_page, "derotation_matrix", None)
        glyphs: list[dict[str, Any]] = []
        flags = fitz.TEXTFLAGS_RAWDICT & ~fitz.TEXT_PRESERVE_IMAGES
        for block in (pdf_page.get_text("rawdict", flags=flags) or {}).get("blocks", []):
            for line in block.get("lines", []):
                for span in line.get("spans", []):
                    for char in span.get("chars", []):
                        c_box = char.get("bbox")
                        if not isinstance(c_box, (list, tuple)) or len(c_box) != 4:
                            continue
                        rel_box = [
                            float(c_box[0]) - unrot_rect.x0,
                            float(c_box[1]) - unrot_rect.y0,
                            float(c_box[2]) - unrot_rect.x0,
                            float(c_box[3]) - unrot_rect.y0,
                        ]
                        g = _glyph_from_box(str(char.get("c") or ""), rel_box)
                        if g is not None:
                            glyphs.append(g)
        if rot and derot_mat is not None and unrot_rect.width > 0 and unrot_rect.height > 0:
            v_box = fitz.Rect(
                vis_rect.x0 + x0 * vis_rect.width,
                vis_rect.y0 + y0 * vis_rect.height,
                vis_rect.x0 + x1 * vis_rect.width,
                vis_rect.y0 + y1 * vis_rect.height,
            )
            u_box = (v_box * derot_mat) & unrot_rect
            ux0 = max(0.0, min(1.0, (u_box.x0 - unrot_rect.x0) / unrot_rect.width))
            uy0 = max(0.0, min(1.0, (u_box.y0 - unrot_rect.y0) / unrot_rect.height))
            ux1 = max(0.0, min(1.0, (u_box.x1 - unrot_rect.x0) / unrot_rect.width))
            uy1 = max(0.0, min(1.0, (u_box.y1 - unrot_rect.y0) / unrot_rect.height))
            usp = None
            uep = None
            if start_point:
                sp_pt = fitz.Point(vis_rect.x0 + start_point[0] * vis_rect.width, vis_rect.y0 + start_point[1] * vis_rect.height) * derot_mat
                usp = (
                    max(0.0, min(1.0, (sp_pt.x - unrot_rect.x0) / unrot_rect.width)),
                    max(0.0, min(1.0, (sp_pt.y - unrot_rect.y0) / unrot_rect.height)),
                )
            if end_point:
                ep_pt = fitz.Point(vis_rect.x0 + end_point[0] * vis_rect.width, vis_rect.y0 + end_point[1] * vis_rect.height) * derot_mat
                uep = (
                    max(0.0, min(1.0, (ep_pt.x - unrot_rect.x0) / unrot_rect.width)),
                    max(0.0, min(1.0, (ep_pt.y - unrot_rect.y0) / unrot_rect.height)),
                )
            snippet, u_ink_box, u_line_boxes = _select_chars_flow(
                glyphs, unrot_rect.width, unrot_rect.height, ux0, uy0, ux1, uy1, usp, uep
            )
            if snippet:
                def _to_vis_norm(nb: list[float]) -> list[float]:
                    ur = fitz.Rect(
                        unrot_rect.x0 + nb[0] * unrot_rect.width,
                        unrot_rect.y0 + nb[1] * unrot_rect.height,
                        unrot_rect.x0 + nb[2] * unrot_rect.width,
                        unrot_rect.y0 + nb[3] * unrot_rect.height,
                    )
                    vr = (ur * rot_mat) if rot_mat is not None else ur
                    return [
                        round(max(0.0, min(1.0, (vr.x0 - vis_rect.x0) / vis_rect.width)), 6),
                        round(max(0.0, min(1.0, (vr.y0 - vis_rect.y0) / vis_rect.height)), 6),
                        round(max(0.0, min(1.0, (vr.x1 - vis_rect.x0) / vis_rect.width)), 6),
                        round(max(0.0, min(1.0, (vr.y1 - vis_rect.y0) / vis_rect.height)), 6),
                    ]
                ink_box = _to_vis_norm(u_ink_box) if u_ink_box else None
                line_boxes = [_to_vis_norm(lb) for lb in (u_line_boxes or [])]
                return snippet, ink_box, line_boxes
        else:
            snippet, ink_box, line_boxes = _select_chars_flow(
                glyphs, vis_rect.width, vis_rect.height, x0, y0, x1, y1, start_point, end_point
            )
            if snippet:
                return snippet, ink_box, line_boxes
        ocr_text, ocr_box = _snippet_from_page_ocr_clip(pdf_page, x0, y0, x1, y1)
        return ocr_text, ocr_box, ([ocr_box] if ocr_box else [])
    finally:
        doc.close()


def _snippet_from_page_ocr_clip(
    pdf_page: Any, x0: float, y0: float, x1: float, y1: float
) -> tuple[str, list[float] | None]:
    if fitz is None:
        return "", None
    rect = pdf_page.rect
    pad_x = min(0.015, (x1 - x0) * 0.25)
    pad_y = min(0.015, (y1 - y0) * 0.35)
    cx0 = max(0.0, x0 - pad_x)
    cy0 = max(0.0, y0 - pad_y)
    cx1 = min(1.0, x1 + pad_x)
    cy1 = min(1.0, y1 + pad_y)
    clip_rect = fitz.Rect(
        rect.x0 + cx0 * rect.width,
        rect.y0 + cy0 * rect.height,
        rect.x0 + cx1 * rect.width,
        rect.y0 + cy1 * rect.height,
    )
    try:
        from .pdf_io import _ocr_png_bytes, normalize_ocr_text

        png = pdf_page.get_pixmap(clip=clip_rect, dpi=220, alpha=False).tobytes("png")
        text = normalize_ocr_text(_ocr_png_bytes(png)).strip()
        if text:
            return text, [x0, y0, x1, y1]
    except Exception:
        return "", None
    return "", None


def _normalized_union(boxes: list[list[float]], width: float, height: float) -> list[float] | None:
    if not boxes or width <= 0 or height <= 0:
        return None
    return [
        max(0.0, min(box[0] for box in boxes) / width),
        max(0.0, min(box[1] for box in boxes) / height),
        min(1.0, max(box[2] for box in boxes) / width),
        min(1.0, max(box[3] for box in boxes) / height),
    ]


def _normalize_snippet(value: str) -> str:
    lines = [" ".join(line.split()) for line in str(value or "").splitlines()]
    return "\n".join(line for line in lines if line).strip()


_EDGE_PUNCT = " \t：:，,。．.;；、！!？?·\u002d—–（）()【】[]《》〈〉\"\"''“”‘’"


def _strip_edge_punct(value: str) -> str:
    text = str(value or "")
    return text.strip(_EDGE_PUNCT)


def _compact(value: str) -> str:
    return "".join(str(value or "").split())


def _locate_in_source(source_text: str, snippet: str) -> list[tuple[int, int, str]]:
    text = str(source_text or "")
    if not text or not snippet:
        return []
    # A lone colon / punctuation mark matches dozens of times in forms; refuse
    # to explode one box into every label separator in the document.
    if _PUNCT_ONLY.match(snippet) or (len(_compact(snippet)) <= 1 and _PUNCT_ONLY.search(snippet)):
        return []

    exact = list(_exact_spans(text, snippet))
    if exact:
        return _prefer_unique_or_all(exact)

    needle = _compact(snippet)
    if not needle or _PUNCT_ONLY.match(needle):
        return []
    compact_parts: list[str] = []
    index_map: list[int] = []
    for index, char in enumerate(text):
        if char.isspace():
            continue
        compact_parts.append(char)
        index_map.append(index)
    compact = "".join(compact_parts)
    found: list[tuple[int, int, str]] = []
    start = 0
    while start <= len(compact) - len(needle):
        pos = compact.find(needle, start)
        if pos < 0:
            break
        end = pos + len(needle)
        left = index_map[pos]
        right = index_map[end - 1] + 1
        found.append((left, right, text[left:right]))
        start = end
    return _prefer_unique_or_all(found)


def _prefer_unique_or_all(
    found: list[tuple[int, int, str]],
) -> list[tuple[int, int, str]]:
    if len(found) <= 1:
        return found
    # A single repeated character is almost always an accidental pick; asking
    # the reviewer to redraw is safer than mass-adding. Two-character names
    # (王五) are real picks.
    if found and len(_compact(found[0][2])) <= 1:
        return []
    return found


def _exact_spans(text: str, snippet: str) -> list[tuple[int, int, str]]:
    found: list[tuple[int, int, str]] = []
    start = 0
    while start <= len(text) - len(snippet):
        pos = text.find(snippet, start)
        if pos < 0:
            break
        end = pos + len(snippet)
        found.append((pos, end, text[pos:end]))
        start = end
    return found
