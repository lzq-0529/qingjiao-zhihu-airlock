from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

from ..domain.field_registry import OFFICIAL_SEAL_LABELS
from ..domain.models import RegionItem

try:
    import fitz
except ImportError:  # pragma: no cover
    fitz = None  # type: ignore[assignment]

_PT_PER_CM = 28.35
_LABEL_PRIORITY = {
    "圆形公章": 4,
    "方形印章": 3,
    "椭圆印章": 2,
    "二维码": 2,
    "Logo/图形": 2,
    "骑缝章": 1,
    "手写签名": 1,
}


def detect_seal_regions(
    pdf_path: Path,
    *,
    max_pages: int = 100,
    render_scale: float = 1.25,
    include_seals: bool = True,
    include_signatures: bool = True,
    include_qrcodes: bool = True,
    include_logos: bool = True,
) -> dict[str, Any]:
    """Return seal and handwritten-signature regions that should be redacted.

    Uses a multi-stage operator pipeline to separate authentic stamps and
    signatures from corporate logos, photos, UI diagrams, and red headings:
    1. Chromatic (HSV + RGB dominance) + Euclidean distance-transform stroke
       thickness filtering to reject solid-fill logos, photos, and UI blocks.
    2. Radial ring / corner-fill / aspect-ratio geometry to classify:
       - 圆形公章 (circular official seal, red or greyscale Hough ring)
       - 椭圆印章 (oval contract / invoice / financial seal)
       - 方形印章 (square personal / legal-representative chop 法人章/人名章)
       - 骑缝章 (cross-page edge seal on the left/right margin)
    3. Multi-page template deduplication so repeating header/footer brand
       emblems across >=3 pages are never mistaken for stamped seals.
    4. Handwritten signature detection (手写签名) for blue pen signatures and
       cursive dark signatures in the signing zone.
    """
    if fitz is None:
        raise RuntimeError("印章识别需要 PyMuPDF")
    try:
        from ..core.model_vault import require_model_access
    except ImportError:
        require_model_access = None  # type: ignore[assignment]
    if require_model_access is not None:
        require_model_access("allow_ocr")
    try:
        import cv2
        import numpy as np
    except ImportError as exc:  # pragma: no cover
        raise RuntimeError("印章识别需要 OpenCV 和 NumPy") from exc

    digest = hashlib.sha256(pdf_path.read_bytes()).hexdigest()
    try:
        doc = fitz.open(pdf_path)
    except Exception as exc:
        raise ValueError("无法读取 PDF：文件已损坏或不是有效的 PDF 格式") from exc
    page_count = len(doc)
    scanned_pages = min(page_count, max(0, int(max_pages)))
    per_page_seals: list[list[tuple[float, float, float, float, float, str, str, str]]] = []
    per_page_logos: list[list[tuple[float, float, float, float, float, str, str, str]]] = []
    per_page_text_rects: list[list[tuple[float, float, float, float]]] = []
    per_page_pixels: list[Any] = []
    try:
        for page_index in range(scanned_pages):
            page_obj = doc[page_index]
            pixmap = page_obj.get_pixmap(
                matrix=fitz.Matrix(render_scale, render_scale),
                alpha=False,
                colorspace=fitz.csRGB,
            )
            pixels = np.frombuffer(pixmap.samples, dtype=np.uint8).reshape(
                pixmap.height, pixmap.width, 3
            )
            per_page_pixels.append(pixels)
            red_boxes = _red_seal_boxes(pixels, cv2, np)
            ring_boxes = [
                (*box, "seal-ring-candidate", "圆形公章", "ring-v2")
                for box in _merge_boxes(
                    _ring_seal_boxes(pixels, cv2, np, _PT_PER_CM * render_scale)
                )
                if not any(_near_or_overlapping(list(box[:4]), list(red[:4])) for red in red_boxes)
            ]
            per_page_seals.append(red_boxes + ring_boxes)
            text_rects = _page_text_rects(page_obj) if include_logos else []
            per_page_text_rects.append(text_rects)
            per_page_logos.append(
                _embedded_header_logo_boxes(
                    doc, page_obj, pixels, cv2, np, text_rects=text_rects
                )
                if include_logos
                else []
            )
    finally:
        doc.close()

    if scanned_pages >= 2 and include_logos:
        per_page_logos = _filter_repeating_header_logos(per_page_logos)
    else:
        per_page_logos = [[] for _ in range(scanned_pages)]

    if scanned_pages >= 3:
        per_page_seals, repeating_logos = _split_repeating_template_graphics(per_page_seals)
        if include_logos:
            for p_idx, rep_boxes in enumerate(repeating_logos):
                for rbox in rep_boxes:
                    if _text_coverage(rbox[:4], per_page_text_rects[p_idx]) >= 0.35:
                        continue
                    if not any(
                        _iou(rbox[:4], lbox[:4]) > 0.22 or _inside(rbox[:4], lbox[:4])
                        for lbox in per_page_logos[p_idx]
                    ):
                        per_page_logos[p_idx].append(rbox)
                per_page_logos[p_idx] = _dedup_typed_boxes(per_page_logos[p_idx])

    regions: list[RegionItem] = []
    for page_index, (pixels, page_seals, page_logos) in enumerate(
        zip(per_page_pixels, per_page_seals, per_page_logos)
    ):
        sig_boxes = (
            _signature_boxes(pixels, page_seals, cv2, np) if include_signatures else []
        )
        qr_boxes = (
            _qr_code_boxes(pixels, cv2, np) if include_qrcodes else []
        )
        kept_seals = page_seals if include_seals else []
        kept_logos = [
            lbox
            for lbox in (page_logos if include_logos else [])
            if not any(_iou(lbox[:4], qbox[:4]) > 0.22 for qbox in qr_boxes)
            and not any(_iou(lbox[:4], sbox[:4]) > 0.22 for sbox in kept_seals)
        ]
        for nx0, ny0, nx1, ny1, confidence, source, label, version in (
            kept_seals + qr_boxes + kept_logos + sig_boxes
        ):
            regions.append(
                RegionItem(
                    id=f"SEAL_{page_index + 1:04d}_{len(regions) + 1:04d}",
                    page=page_index + 1,
                    bbox=(nx0, ny0, nx1, ny1),
                    entity_type="SEAL",
                    source=source,
                    confidence=confidence,
                    confirmed=True,
                    action="black_box",
                    recognized_text=label,
                    model_version=version,
                    coordinate_space="normalized",
                )
            )

    return {
        "source_binary_digest": digest,
        "regions": [region.to_dict() for region in regions],
        "pages_scanned": scanned_pages,
        "truncated": page_count > max_pages,
        "detector": "seal-v3+ring-v2+sig-v1",
        "requires_confirmation": False,
    }


def _red_seal_boxes(
    pixels, cv2, np
) -> list[tuple[float, float, float, float, float, str, str, str]]:
    r = pixels[:, :, 0].astype(np.int16)
    g = pixels[:, :, 1].astype(np.int16)
    b = pixels[:, :, 2].astype(np.int16)
    hsv = cv2.cvtColor(np.ascontiguousarray(pixels), cv2.COLOR_RGB2HSV)
    h, s, v = hsv[:, :, 0], hsv[:, :, 1], hsv[:, :, 2]

    vivid = (
        ((h <= 10) | (h >= 166))
        & (s >= 65)
        & (v >= 140)
        & (r >= 175)
        & (r - g >= 65)
        & (r - b >= 60)
        & (g <= 155)
        & (b <= 155)
    )
    strong = (
        ((h <= 11) | (h >= 165))
        & (s >= 42)
        & (v >= 55)
        & (r >= 105)
        & (r - g >= 26)
        & (r - b >= 22)
        & (r >= g * 1.16)
        & (r >= b * 1.14)
    )
    faint = (
        ((h <= 14) | (h >= 162))
        & (s >= 22)
        & (v >= 80)
        & (r >= 98)
        & (r - g >= 14)
        & (r - b >= 12)
        & (r >= g * 1.08)
        & (r >= b * 1.06)
    )

    results: list[tuple[float, float, float, float, float, str, str, str]] = []
    H, W = strong.shape
    for mask_idx, raw_mask in enumerate((vivid, strong, faint)):
        if int(raw_mask.sum()) < 50:
            continue
        ksize = 7 if mask_idx < 2 else 11
        dil = cv2.dilate(
            raw_mask.astype(np.uint8),
            cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (ksize, ksize)),
        )
        num, _labels, stats, _ = cv2.connectedComponentsWithStats(dil, connectivity=8)

        raw_candidates: list[tuple[int, int, int, int]] = []
        for i in range(1, num):
            x, y, w, h_box, _ = (int(val) for val in stats[i])
            if w < 14 or h_box < 16 or w * h_box < 300:
                continue
            if w * h_box > H * W * 0.35:
                continue
            raw_candidates.append((x, y, w, h_box))

        for x, y, w, h_box in raw_candidates:
            # Reject horizontal rows of 3+ red title characters
            same_line = [
                other
                for other in raw_candidates
                if other != (x, y, w, h_box)
                and abs((other[1] + other[3] / 2) - (y + h_box / 2))
                < max(h_box, other[3]) * 0.45
                and 0.5 <= other[3] / max(h_box, 1) <= 2.0
            ]
            if len(same_line) >= 2 and max(w / W, h_box / H) < 0.09:
                continue

            sub = raw_mask[y : y + h_box, x : x + w]
            raw_count = int(sub.sum())
            if raw_count < 45:
                continue
            raw_dens = raw_count / float(w * h_box)
            if raw_dens < 0.032 or raw_dens > 0.62:
                continue

            dist = cv2.distanceTransform(sub.astype(np.uint8), cv2.DIST_L2, 3)
            thk_p90 = float(np.percentile(dist[sub], 90))
            thk_ratio = thk_p90 / max(min(w, h_box), 1)

            ar = w / float(max(h_box, 1))
            yy, xx = np.mgrid[0:h_box, 0:w]
            cx, cy = (w - 1) / 2.0, (h_box - 1) / 2.0
            rx, ry = max(w / 2.0, 1.0), max(h_box / 2.0, 1.0)
            nr = np.sqrt(((xx - cx) / rx) ** 2 + ((yy - cy) / ry) ** 2)

            rim_mask = (nr >= 0.82) & (nr <= 1.03)
            mid_mask = (nr >= 0.40) & (nr < 0.82)
            cen_mask = nr < 0.38
            cor_mask = nr > 1.05
            r_rim = float(sub[rim_mask].mean()) if rim_mask.any() else 0.0
            r_mid = float(sub[mid_mask].mean()) if mid_mask.any() else 0.0
            r_cen = float(sub[cen_mask].mean()) if cen_mask.any() else 0.0
            r_cor = float(sub[cor_mask].mean()) if cor_mask.any() else 0.0

            angles = np.arctan2((yy - cy) / ry, (xx - cx) / rx)
            ring_pts = (nr >= 0.76) & (nr <= 1.05) & sub
            bins = (
                np.floor((angles[ring_pts] + np.pi) / (2 * np.pi) * 36).astype(int) % 36
                if ring_pts.any()
                else np.array([])
            )
            ang_cov = len(np.unique(bins)) / 36.0

            inner_mask = (sub & (nr < 0.82)).astype(np.uint8)
            n_cc, _, cc_stats, _ = cv2.connectedComponentsWithStats(inner_mask, connectivity=8)
            glyphs = sum(
                1 for k in range(1, n_cc) if 4 <= cc_stats[k, 4] <= inner_mask.size * 0.45
            )

            # 1. Cross-page Edge Seal (骑缝章) on left or right margin
            touches_edge = (x <= W * 0.04) or (x + w >= W * 0.93)
            if touches_edge and 0.14 <= ar <= 0.68 and h_box >= H * 0.048 and w <= W * 0.16:
                if (
                    0.035 <= raw_dens <= 0.35
                    and thk_ratio <= 0.12
                    and glyphs >= 1
                    and ang_cov >= 0.16
                ):
                    pad = 3
                    results.append(
                        (
                            max(0.0, (x - pad) / W),
                            max(0.0, (y - pad) / H),
                            min(1.0, (x + w + pad) / W),
                            min(1.0, (y + h_box + pad) / H),
                            0.88,
                            "seal-color-candidate",
                            "骑缝章",
                            "seal-v3",
                        )
                    )
                    continue

            # 2. Square Personal Seal (方形印章 / 法人章)
            bx = np.minimum(xx, w - 1 - xx) / float(max(w, 1))
            by = np.minimum(yy, h_box - 1 - yy) / float(max(h_box, 1))
            bdist = np.minimum(bx, by)
            sq_rim = float(sub[bdist <= 0.14].mean()) if (bdist <= 0.14).any() else 0.0
            sq_in = float(sub[bdist > 0.15].mean()) if (bdist > 0.15).any() else 0.0
            if (
                0.80 <= ar <= 1.24
                and 0.032 <= max(w / W, h_box / H) <= 0.13
                and min(w, h_box) >= 34
                and (
                    (r_cor >= 0.14 and sq_rim >= 0.22)
                    or (r_cor >= 0.08 and sq_rim >= 0.15 and sq_rim >= sq_in * 3.0)
                )
                and 0.02 <= sq_in <= 0.72
                and thk_ratio <= 0.062
                and thk_p90 <= 4.6
                and ang_cov >= 0.75
                and glyphs >= 1
            ):
                pad = max(2, round(min(w, h_box) * 0.04))
                results.append(
                    (
                        max(0.0, (x - pad) / W),
                        max(0.0, (y - pad) / H),
                        min(1.0, (x + w + pad) / W),
                        min(1.0, (y + h_box + pad) / H),
                        0.92,
                        "seal-color-candidate",
                        "方形印章",
                        "seal-v3",
                    )
                )
                continue

            # 3. Circular / Oval Official Seal (圆形公章 / 椭圆印章)
            if not (0.50 <= ar <= 1.85):
                continue
            if min(w, h_box) < 36 or max(w / W, h_box / H) < 0.045:
                continue
            if thk_ratio > 0.038 or thk_p90 > 5.5:
                continue
            if r_mid > 0.48 or raw_dens > 0.38 or r_cor > 0.12:
                continue
            min_ang = 0.55 if touches_edge else 0.72
            if ang_cov < min_ang or r_rim < 0.055:
                continue
            if r_rim < r_mid * 0.68 and r_mid > 0.30:
                continue
            has_inner = (
                (r_cen >= 0.035 and glyphs >= 3)
                or (r_cen + r_mid >= 0.045 and r_rim >= 0.22 and ang_cov >= 0.90 and glyphs >= 3)
                or (glyphs >= 1 and r_rim >= 0.35 and r_mid <= 0.22 and r_cen >= 0.18)
            )
            if not has_inner:
                continue

            label = "椭圆印章" if ar >= 1.24 and not touches_edge else "圆形公章"
            pad = max(3, round(min(w, h_box) * 0.04))
            conf = min(0.96, 0.70 + min(ang_cov * 0.25, 0.25))
            results.append(
                (
                    max(0.0, (x - pad) / W),
                    max(0.0, (y - pad) / H),
                    min(1.0, (x + w + pad) / W),
                    min(1.0, (y + h_box + pad) / H),
                    conf,
                    "seal-color-candidate",
                    label,
                    "seal-v3",
                )
            )
    return _dedup_typed_boxes(results)


def _sub_square_seals_in_roi(
    sub_mask, x0: int, y0: int, W: int, H: int, cv2, np
) -> list[tuple[float, float, float, float, float, str, str, str]]:
    """Detect a square personal chop (方形印章) whose red ink touches or overlaps
    an official circular/oval seal within the same connected component."""
    found: list[tuple[float, float, float, float, float, str, str, str]] = []
    contours, _ = cv2.findContours(
        sub_mask.astype(np.uint8), cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE
    )
    h_roi, w_roi = sub_mask.shape
    for cnt in contours:
        cx, cy, cw, ch = cv2.boundingRect(cnt)
        if cw < 32 or ch < 32 or cw > w_roi * 0.78 or ch > h_roi * 0.78:
            continue
        ar = cw / float(max(ch, 1))
        if not (0.80 <= ar <= 1.24):
            continue
        if not (0.032 <= max(cw / W, ch / H) <= 0.13):
            continue
        peri = cv2.arcLength(cnt, True)
        approx = cv2.approxPolyDP(cnt, 0.04 * peri, True)
        if not (4 <= len(approx) <= 6):
            continue
        crop = sub_mask[cy : cy + ch, cx : cx + cw]
        yy, xx = np.mgrid[0:ch, 0:cw]
        bx = np.minimum(xx, cw - 1 - xx) / float(max(cw, 1))
        by = np.minimum(yy, ch - 1 - yy) / float(max(ch, 1))
        bdist = np.minimum(bx, by)
        sq_rim = float(crop[bdist <= 0.14].mean()) if (bdist <= 0.14).any() else 0.0
        sq_in = float(crop[bdist > 0.15].mean()) if (bdist > 0.15).any() else 0.0
        if sq_rim < 0.18 or not (0.03 <= sq_in <= 0.72):
            continue
        pad = max(2, round(min(cw, ch) * 0.04))
        gx, gy = x0 + cx, y0 + cy
        found.append(
            (
                max(0.0, (gx - pad) / W),
                max(0.0, (gy - pad) / H),
                min(1.0, (gx + cw + pad) / W),
                min(1.0, (gy + ch + pad) / H),
                0.90,
                "seal-color-candidate",
                "方形印章",
                "seal-v3",
            )
        )
    return found


def _dedup_typed_boxes(
    boxes: list[tuple[float, float, float, float, float, str, str, str]],
) -> list[tuple[float, float, float, float, float, str, str, str]]:
    ordered = sorted(
        boxes,
        key=lambda item: (
            (item[2] - item[0]) * (item[3] - item[1]),
            _LABEL_PRIORITY.get(item[6], 0),
            item[4],
        ),
        reverse=True,
    )
    kept: list[tuple[float, float, float, float, float, str, str, str]] = []
    for box in ordered:
        duplicate = False
        for idx, other in enumerate(kept):
            if _iou(box[:4], other[:4]) > 0.22 or _inside(box[:4], other[:4]):
                area_box = (box[2] - box[0]) * (box[3] - box[1])
                area_other = max((other[2] - other[0]) * (other[3] - other[1]), 1e-6)
                win_label = (
                    box[6]
                    if area_box >= 0.78 * area_other
                    and _LABEL_PRIORITY.get(box[6], 0) > _LABEL_PRIORITY.get(other[6], 0)
                    else other[6]
                )
                kept[idx] = (
                    min(other[0], box[0]),
                    min(other[1], box[1]),
                    max(other[2], box[2]),
                    max(other[3], box[3]),
                    max(other[4], box[4]),
                    other[5],
                    win_label,
                    other[7],
                )
                duplicate = True
                break
        if not duplicate:
            kept.append(box)
    return kept


def _signature_boxes(
    pixels,
    page_seals: list[tuple[float, float, float, float, float, str, str, str]],
    cv2,
    np,
) -> list[tuple[float, float, float, float, float, str, str, str]]:
    H, W, _ = pixels.shape
    results: list[tuple[float, float, float, float, float, str, str, str]] = []
    hsv = cv2.cvtColor(np.ascontiguousarray(pixels), cv2.COLOR_RGB2HSV)
    h, s, v = hsv[:, :, 0], hsv[:, :, 1], hsv[:, :, 2]
    r = pixels[:, :, 0].astype(np.int16)
    g = pixels[:, :, 1].astype(np.int16)
    b = pixels[:, :, 2].astype(np.int16)
    gray = cv2.cvtColor(np.ascontiguousarray(pixels), cv2.COLOR_RGB2GRAY)

    # 1. Blue-ink handwritten signature on neutral paper next to a printed label
    blue = (h >= 98) & (h <= 132) & (s >= 65) & (v >= 35) & (v <= 200) & (b - r >= 30)
    if int(blue.sum()) >= 80:
        dil = cv2.dilate(
            blue.astype(np.uint8), cv2.getStructuringElement(cv2.MORPH_RECT, (13, 6))
        )
        num, _, stats, _ = cv2.connectedComponentsWithStats(dil, connectivity=8)
        for i in range(1, num):
            x, y, w, h_box, _ = (int(val) for val in stats[i])
            if y < H * 0.45 or y + h_box > H * 0.88:
                continue
            if not (W * 0.05 <= w <= W * 0.26 and H * 0.025 <= h_box <= H * 0.11):
                continue
            ar = w / float(max(h_box, 1))
            if not (1.6 <= ar <= 5.5):
                continue
            sub = blue[y : y + h_box, x : x + w]
            dens = float(sub.mean())
            if not (0.10 <= dens <= 0.36):
                continue
            bg_s = s[y : y + h_box, x : x + w][~sub]
            bg_v = v[y : y + h_box, x : x + w][~sub]
            if bg_s.size == 0 or float(((bg_s <= 35) & (bg_v >= 210)).mean()) < 0.55:
                continue
            lx0 = max(0, x - int(W * 0.14))
            left_dark = (gray[y : y + h_box, lx0:x] < 130) & (~blue[y : y + h_box, lx0:x])
            if int(left_dark.sum()) < 30:
                continue
            dist = cv2.distanceTransform(sub.astype(np.uint8), cv2.DIST_L2, 3)
            thk90 = float(np.percentile(dist[sub], 90)) if sub.any() else 0.0
            if not (1.4 <= thk90 <= 4.2):
                continue
            n_cc, _, cc_s, _ = cv2.connectedComponentsWithStats(
                sub.astype(np.uint8), connectivity=8
            )
            strokes = sum(1 for k in range(1, n_cc) if cc_s[k, 4] >= 12)
            if strokes < 2:
                continue
            pad = 4
            results.append(
                (
                    max(0.0, (x - pad) / W),
                    max(0.0, (y - pad) / H),
                    min(1.0, (x + w + pad) / W),
                    min(1.0, (y + h_box + pad) / H),
                    0.88,
                    "seal-signature-candidate",
                    "手写签名",
                    "sig-v1",
                )
            )

    # 2. Dark cursive handwritten signature in the signing zone near official seals
    official_seals = [s for s in page_seals if s[6] in OFFICIAL_SEAL_LABELS]
    if official_seals:
        is_red = (r >= 98) & (r - g >= 16) & (r - b >= 14)
        # Keep non-red dark ink, or genuinely neutral-black ink where red and blue/green are close,
        # and bridge across thin red seal strokes so a signature stamped over by a red seal stays connected.
        dark_raw = (gray < 145) & ((~is_red) | ((r - g < 35) & (gray < 65)))
        bridged_dark = cv2.morphologyEx(
            dark_raw.astype(np.uint8),
            cv2.MORPH_CLOSE,
            cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (11, 11)),
        )
        dark = (dark_raw | ((bridged_dark > 0) & is_red)).astype(np.uint8)
        num, labels, stats, _ = cv2.connectedComponentsWithStats(
            dark, connectivity=8
        )
        tall = np.zeros_like(dark, dtype=np.uint8)
        for i in range(1, num):
            x, y, w, h_box, area = (int(val) for val in stats[i])
            cand_cc = (x / W, y / H, (x + w) / W, (y + h_box) / H)
            overlaps_red_seal = any(
                s[5] == "seal-color-candidate" and _iou(cand_cc, s[:4]) > 0.02
                for s in official_seals
            )
            min_h = int(H * 0.015) if overlaps_red_seal else int(H * 0.026)
            min_w = int(W * 0.010) if overlaps_red_seal else int(W * 0.015)
            min_area = 35 if overlaps_red_seal else 70
            if (
                min_h <= h_box <= int(H * 0.12)
                and min_w <= w <= int(W * 0.25)
                and area >= min_area
            ):
                if (
                    0.20 <= w / float(max(h_box, 1)) <= 4.8
                    and area / float(w * h_box) <= 0.65
                ):
                    tall[labels == i] = 1
        dil = cv2.dilate(tall, cv2.getStructuringElement(cv2.MORPH_RECT, (16, 7)))
        n2, _, s2, _ = cv2.connectedComponentsWithStats(dil, connectivity=8)
        for i in range(1, n2):
            x, y, w, h_box, _ = (int(val) for val in s2[i])
            if (
                w < int(W * 0.036)
                or h_box < int(H * 0.026)
                or w > int(W * 0.28)
                or h_box > int(H * 0.12)
            ):
                continue
            cand = (x / W, y / H, (x + w) / W, (y + h_box) / H)
            if cand[1] < 0.12 or cand[3] > 0.90:
                continue
            near_seal = any(
                abs((cand[1] + cand[3]) / 2 - (s[1] + s[3]) / 2) <= 0.14
                and abs((cand[0] + cand[2]) / 2 - (s[0] + s[2]) / 2) <= 0.32
                for s in official_seals
            )
            if not near_seal:
                continue
            if any(
                s[5] == "seal-ring-candidate"
                and (
                    _iou(cand, s[:4]) > 0.50
                    or (_inside(cand, s[:4]) and cand[3] < s[3] - 0.015)
                )
                for s in official_seals
            ):
                continue
            results.append(
                (*cand, 0.85, "seal-signature-candidate", "手写签名", "sig-v1")
            )
    merged_sigs: list[list[Any]] = []
    for sig in _dedup_typed_boxes(results):
        cur = list(sig)
        for prev in merged_sigs:
            if (
                abs((cur[1] + cur[3]) / 2 - (prev[1] + prev[3]) / 2) <= 0.03
                and max(cur[0], prev[0]) - min(cur[2], prev[2]) <= 0.045
            ):
                prev[0] = min(prev[0], cur[0])
                prev[1] = min(prev[1], cur[1])
                prev[2] = max(prev[2], cur[2])
                prev[3] = max(prev[3], cur[3])
                prev[4] = max(prev[4], cur[4])
                cur = []
                break
        if cur:
            merged_sigs.append(cur)
    return [tuple(item) for item in merged_sigs]  # type: ignore[return-value]


def _split_repeating_template_graphics(
    per_page: list[list[tuple[float, float, float, float, float, str, str, str]]],
) -> tuple[
    list[list[tuple[float, float, float, float, float, str, str, str]]],
    list[list[tuple[float, float, float, float, float, str, str, str]]],
]:
    all_boxes = [
        (p_idx, b_idx, box)
        for p_idx, boxes in enumerate(per_page)
        for b_idx, box in enumerate(boxes)
    ]
    to_remove: set[tuple[int, int]] = set()
    for p_idx, b_idx, box in all_boxes:
        if not (box[1] < 0.16 or box[3] > 0.84):
            continue
        matching_pages = {
            other_p
            for other_p, _, other_b in all_boxes
            if all(abs(box[k] - other_b[k]) <= 0.015 for k in range(4))
        }
        if len(matching_pages) >= 3:
            to_remove.add((p_idx, b_idx))
    kept_seals = [
        [box for b_idx, box in enumerate(boxes) if (p_idx, b_idx) not in to_remove]
        for p_idx, boxes in enumerate(per_page)
    ]
    repeating_logos = [
        [
            (*box[:4], 0.90, "seal-logo-candidate", "Logo/图形", "logo-v1")
            for b_idx, box in enumerate(boxes)
            if (p_idx, b_idx) in to_remove
        ]
        for p_idx, boxes in enumerate(per_page)
    ]
    return kept_seals, repeating_logos


def _page_text_rects(page: Any) -> list[tuple[float, float, float, float]]:
    """Return normalized [0, 1] word bounding boxes from the PDF text layer."""
    pw, ph = float(page.rect.width), float(page.rect.height)
    if pw <= 0 or ph <= 0:
        return []
    try:
        words = page.get_text("words") or []
    except Exception:
        return []
    rects: list[tuple[float, float, float, float]] = []
    for word in words:
        if len(word) < 4:
            continue
        nx0 = max(0.0, min(1.0, float(word[0]) / pw))
        ny0 = max(0.0, min(1.0, float(word[1]) / ph))
        nx1 = max(0.0, min(1.0, float(word[2]) / pw))
        ny1 = max(0.0, min(1.0, float(word[3]) / ph))
        if nx1 > nx0 and ny1 > ny0:
            rects.append((nx0, ny0, nx1, ny1))
    return rects


def _text_coverage(
    box: tuple[float, float, float, float],
    text_rects: list[tuple[float, float, float, float]] | None,
) -> float:
    """Fraction of a normalized candidate box area overlapped by PDF text-layer words."""
    if not text_rects:
        return 0.0
    bx0, by0, bx1, by1 = box[:4]
    area = max(0.0, bx1 - bx0) * max(0.0, by1 - by0)
    if area <= 1e-9:
        return 0.0
    covered = 0.0
    for tx0, ty0, tx1, ty1 in text_rects:
        ix0 = max(bx0, tx0)
        iy0 = max(by0, ty0)
        ix1 = min(bx1, tx1)
        iy1 = min(by1, ty1)
        if ix1 > ix0 and iy1 > iy0:
            covered += (ix1 - ix0) * (iy1 - iy0)
    return min(1.0, covered / area)


def _embedded_header_logo_boxes(
    doc: Any,
    page: Any,
    pixels,
    cv2,
    np,
    *,
    text_rects: list[tuple[float, float, float, float]] | None = None,
) -> list[tuple[float, float, float, float, float, str, str, str]]:
    """Detect embedded header/corner brand emblems/Logos on a PDF page."""
    pw, ph = float(page.rect.width), float(page.rect.height)
    if pw <= 0 or ph <= 0:
        return []
    H, W = pixels.shape[:2]
    found: list[tuple[float, float, float, float, float, str, str, str]] = []
    seen_xrefs: set[int] = set()
    for info in page.get_images(full=True):
        xref = info[0]
        if xref in seen_xrefs:
            continue
        seen_xrefs.add(xref)
        try:
            rects = page.get_image_rects(xref)
        except Exception:
            continue
        for r in rects:
            if r.is_empty:
                continue
            nx0, ny0, nx1, ny1 = (
                max(0.0, float(r.x0) / pw),
                max(0.0, float(r.y0) / ph),
                min(1.0, float(r.x1) / pw),
                min(1.0, float(r.y1) / ph),
            )
            nw, nh = nx1 - nx0, ny1 - ny0
            area_share = nw * nh
            if not (0.001 <= area_share <= 0.06 and nw <= 0.42 and nh <= 0.14):
                continue
            if not (ny1 <= 0.16 or ny0 >= 0.86):
                continue
            px0, py0 = int(nx0 * W), int(ny0 * H)
            px1, py1 = max(px0 + 4, int(nx1 * W)), max(py0 + 4, int(ny1 * H))
            crop = pixels[py0:py1, px0:px1]
            if crop.size == 0 or float(crop.std()) < 10.0:
                continue
            found.append(
                (nx0, ny0, nx1, ny1, 0.90, "seal-logo-candidate", "Logo/图形", "logo-v1")
            )
    # Also detect compact solid-color vector emblems in top header corners (y <= 0.14, x <= 0.25 or x >= 0.75)
    header_h = max(16, int(H * 0.14))
    header = pixels[:header_h, :]
    hsv = cv2.cvtColor(np.ascontiguousarray(header), cv2.COLOR_RGB2HSV)
    colored = (hsv[:, :, 1] >= 65) & (hsv[:, :, 2] >= 55)
    if int(colored.sum()) >= 60:
        dil = cv2.dilate(
            colored.astype(np.uint8),
            cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5)),
        )
        num, _, stats, _ = cv2.connectedComponentsWithStats(dil, connectivity=8)
        for idx in range(1, num):
            x, y, w, h_box, area = (int(v) for v in stats[idx])
            if w < 18 or h_box < 16 or w > W * 0.22 or h_box > H * 0.11:
                continue
            if not (x <= W * 0.22 or x + w >= W * 0.78):
                continue
            ar = w / float(max(h_box, 1))
            if not (0.45 <= ar <= 3.8):
                continue
            sub = colored[y : y + h_box, x : x + w]
            dens = float(sub.mean())
            if dens < 0.28:
                continue
            cand = (x / W, y / H, (x + w) / W, (y + h_box) / H)
            if _text_coverage(cand, text_rects) >= 0.35:
                continue
            if any(_iou(cand, prev[:4]) > 0.25 for prev in found):
                continue
            found.append(
                (*cand, 0.86, "seal-logo-candidate", "Logo/图形", "logo-v1")
            )
    return _dedup_typed_boxes(found)


def _filter_repeating_header_logos(
    per_page: list[list[tuple[float, float, float, float, float, str, str, str]]],
) -> list[list[tuple[float, float, float, float, float, str, str, str]]]:
    """Keep header/footer logo candidates that repeat at the same position across >= 2 pages."""
    all_boxes = [
        (p_idx, b_idx, box)
        for p_idx, boxes in enumerate(per_page)
        for b_idx, box in enumerate(boxes)
    ]
    keep: set[tuple[int, int]] = set()
    for p_idx, b_idx, box in all_boxes:
        matching_pages = {
            other_p
            for other_p, _, other_b in all_boxes
            if all(abs(box[k] - other_b[k]) <= 0.025 for k in range(4))
        }
        if len(matching_pages) >= 2:
            keep.add((p_idx, b_idx))
    return [
        _dedup_typed_boxes(
            [box for b_idx, box in enumerate(boxes) if (p_idx, b_idx) in keep]
        )
        for p_idx, boxes in enumerate(per_page)
    ]


def _ring_seal_boxes(
    pixels, cv2, np, px_per_cm: float
) -> list[tuple[float, float, float, float, float]]:
    arr = np.ascontiguousarray(pixels)
    gray = cv2.cvtColor(arr, cv2.COLOR_RGB2GRAY)
    sat = cv2.cvtColor(arr, cv2.COLOR_RGB2HSV)[:, :, 1]
    dark = (gray < 150) & (sat <= 55)
    if dark.mean() < 0.001:
        return []
    height, width = gray.shape
    min_radius = max(8, int(1.2 * px_per_cm))
    max_radius = int(3.2 * px_per_cm)
    circles = cv2.HoughCircles(
        cv2.medianBlur(gray, 5),
        cv2.HOUGH_GRADIENT,
        dp=1.5,
        minDist=min_radius * 2,
        param1=120,
        param2=40,
        minRadius=min_radius,
        maxRadius=max_radius,
    )
    if circles is None:
        return []
    boxes = []
    for circle in circles[0]:
        cx, cy, radius = (float(value) for value in circle)
        ring, thickness, outside = _ring_evidence(dark, cx, cy, radius, np)
        if ring < 0.8 or not 2 <= thickness <= max(6.0, radius * 0.12) or outside > 0.22:
            continue
        glyphs = _inner_glyphs(dark, cx, cy, radius, cv2, np)
        if glyphs < 6:
            continue
        pad = radius * 0.1
        boxes.append(
            (
                max(0.0, (cx - radius - pad) / width),
                max(0.0, (cy - radius - pad) / height),
                min(1.0, (cx + radius + pad) / width),
                min(1.0, (cy + radius + pad) / height),
                min(0.9, 0.5 + 0.3 * ring + min(glyphs, 20) / 100),
            )
        )
    return boxes


def _ring_evidence(dark, cx: float, cy: float, radius: float, np) -> tuple[float, float, float]:
    height, width = dark.shape
    angles = np.linspace(0, 2 * np.pi, 180, endpoint=False)
    band = max(4.0, radius * 0.06)
    steps = np.arange(-radius * 0.2, radius * 0.2 + 1)
    radii = radius + steps[:, None]
    xs = np.clip(np.rint(cx + radii * np.cos(angles)), 0, width - 1).astype(int)
    ys = np.clip(np.rint(cy + radii * np.sin(angles)), 0, height - 1).astype(int)
    ink = dark[ys, xs]
    near = np.abs(steps) <= band
    covered = ink[near].any(axis=0)
    if not covered.any():
        return 0.0, 0.0, 1.0
    beyond = steps > band + 2
    outside = float(ink[beyond].mean()) if beyond.any() else 0.0
    return float(covered.mean()), float(np.median(ink[:, covered].sum(axis=0))), outside


def _inner_glyphs(dark, cx: float, cy: float, radius: float, cv2, np) -> int:
    height, width = dark.shape
    x0, x1 = max(0, int(cx - radius)), min(width, int(cx + radius) + 1)
    y0, y1 = max(0, int(cy - radius)), min(height, int(cy + radius) + 1)
    yy, xx = np.mgrid[y0:y1, x0:x1]
    inside = (xx - cx) ** 2 + (yy - cy) ** 2 < (radius * 0.8) ** 2
    blobs = (dark[y0:y1, x0:x1] & inside).astype(np.uint8)
    count, _labels, stats, _centroids = cv2.connectedComponentsWithStats(blobs, connectivity=8)
    limit = np.pi * radius * radius * 0.2
    return sum(1 for index in range(1, count) if 6 <= stats[index][4] <= limit)


def _merge_boxes(
    boxes: list[tuple[float, float, float, float, float]],
) -> list[tuple[float, float, float, float, float]]:
    merged: list[list[float]] = []
    for box in boxes:
        current = list(box)
        changed = True
        while changed:
            changed = False
            kept = []
            for other in merged:
                if _near_or_overlapping(current, other):
                    current = [
                        min(current[0], other[0]),
                        min(current[1], other[1]),
                        max(current[2], other[2]),
                        max(current[3], other[3]),
                        max(current[4], other[4]),
                    ]
                    changed = True
                else:
                    kept.append(other)
            merged = kept
        merged.append(current)
    return [tuple(item) for item in merged]  # type: ignore[return-value]


def _near_or_overlapping(left: list[float], right: list[float]) -> bool:
    gap = 0.012
    return not (
        left[2] + gap < right[0]
        or right[2] + gap < left[0]
        or left[3] + gap < right[1]
        or right[3] + gap < left[1]
    )


def _iou(
    a: tuple[float, float, float, float],
    b: tuple[float, float, float, float],
) -> float:
    ix0, iy0 = max(a[0], b[0]), max(a[1], b[1])
    ix1, iy1 = min(a[2], b[2]), min(a[3], b[3])
    if ix1 <= ix0 or iy1 <= iy0:
        return 0.0
    inter = (ix1 - ix0) * (iy1 - iy0)
    area_a = (a[2] - a[0]) * (a[3] - a[1])
    area_b = (b[2] - b[0]) * (b[3] - b[1])
    return inter / max(area_a + area_b - inter, 1e-6)


def _inside(
    inner: tuple[float, float, float, float],
    outer: tuple[float, float, float, float],
) -> bool:
    ix0, iy0 = max(inner[0], outer[0]), max(inner[1], outer[1])
    ix1, iy1 = min(inner[2], outer[2]), min(inner[3], outer[3])
    if ix1 <= ix0 or iy1 <= iy0:
        return False
    inter = (ix1 - ix0) * (iy1 - iy0)
    area_in = max((inner[2] - inner[0]) * (inner[3] - inner[1]), 1e-6)
    return (inter / area_in) >= 0.60


def _qr_code_boxes(
    pixels, cv2, np
) -> list[tuple[float, float, float, float, float, str, str, str]]:
    """Fast (~4ms) QR code detector using 3-level nested concentric finder patterns."""
    H, W = pixels.shape[:2]
    gray = cv2.cvtColor(np.ascontiguousarray(pixels), cv2.COLOR_RGB2GRAY)
    _, bw = cv2.threshold(gray, 155, 255, cv2.THRESH_BINARY_INV)
    contours, hierarchy = cv2.findContours(bw, cv2.RETR_TREE, cv2.CHAIN_APPROX_SIMPLE)
    if hierarchy is None:
        return []
    h_arr = hierarchy[0]
    finders: list[tuple[int, int, int, int, float, float]] = []
    for i, (_nxt, _prv, child, _parent) in enumerate(h_arr):
        if child == -1:
            continue
        gc = h_arr[child][2]
        if gc == -1:
            continue
        x, y, w, h = cv2.boundingRect(contours[i])
        if w < 7 or h < 7 or w > min(W, H) * 0.18 or not (0.72 <= w / float(h) <= 1.38):
            continue
        _cx, _cy, cw, ch = cv2.boundingRect(contours[child])
        gx, gy, gw, gh = cv2.boundingRect(contours[gc])
        if not (0.68 <= cw / float(max(ch, 1)) <= 1.45 and 0.65 <= gw / float(max(gh, 1)) <= 1.5):
            continue
        if not (0.42 <= cw / float(w) <= 0.88 and 0.18 <= gw / float(w) <= 0.62):
            continue
        if abs((x + w / 2.0) - (gx + gw / 2.0)) <= w * 0.22 and abs((y + h / 2.0) - (gy + gh / 2.0)) <= h * 0.22:
            finders.append((x, y, w, h, x + w / 2.0, y + h / 2.0))
    if len(finders) < 3:
        return []
    boxes: list[tuple[float, float, float, float, float, str, str, str]] = []
    used: set[int] = set()
    for idx_a in range(len(finders)):
        if idx_a in used:
            continue
        _ax, _ay, aw, _ah, acx, acy = finders[idx_a]
        group = [(idx_a, finders[idx_a])]
        for idx_b in range(len(finders)):
            if idx_b == idx_a or idx_b in used:
                continue
            _bx, _by, bw_b, _bh_b, bcx, bcy = finders[idx_b]
            if not (0.65 <= bw_b / float(aw) <= 1.5):
                continue
            dist = float(np.hypot(bcx - acx, bcy - acy))
            if aw * 1.5 <= dist <= aw * 12.0:
                group.append((idx_b, finders[idx_b]))
        if len(group) >= 3:
            xs0 = [g[1][0] for g in group]
            ys0 = [g[1][1] for g in group]
            xs1 = [g[1][0] + g[1][2] for g in group]
            ys1 = [g[1][1] + g[1][3] for g in group]
            qx0, qy0, qx1, qy1 = min(xs0), min(ys0), max(xs1), max(ys1)
            qw, qh = qx1 - qx0, qy1 - qy0
            if 0.72 <= qw / float(max(qh, 1)) <= 1.38 and qw >= 21:
                pad = max(2, int(round(aw * 0.25)))
                boxes.append(
                    (
                        max(0.0, (qx0 - pad) / W),
                        max(0.0, (qy0 - pad) / H),
                        min(1.0, (qx1 + pad) / W),
                        min(1.0, (qy1 + pad) / H),
                        0.95,
                        "seal-qrcode-candidate",
                        "二维码",
                        "qr-v1",
                    )
                )
                for idx_g, _ in group:
                    used.add(idx_g)
    return boxes


def match_similar_regions(
    pdf_path: Path,
    *,
    page: int,
    bbox: list[float] | tuple[float, float, float, float],
    label: str = "Logo/图形",
    max_pages: int = 100,
    render_scale: float = 1.25,
    threshold: float = 0.72,
) -> dict[str, Any]:
    """Find all visual occurrences of a user-selected graphic/Logo region across
    every page of `pdf_path` using coarse-to-fine template matching + color check."""
    if fitz is None:
        raise RuntimeError("图形匹配需要 PyMuPDF")
    try:
        import cv2
        import numpy as np
    except ImportError as exc:  # pragma: no cover
        raise RuntimeError("图形匹配需要 OpenCV 和 NumPy") from exc
    if not isinstance(bbox, (list, tuple)) or len(bbox) != 4:
        raise ValueError("框选区域无效")
    try:
        x0, y0, x1, y1 = (float(v) for v in bbox)
    except (TypeError, ValueError) as exc:
        raise ValueError("框选区域无效") from exc
    if not (0.0 <= x0 < x1 <= 1.0 and 0.0 <= y0 < y1 <= 1.0):
        raise ValueError("框选区域超出页面范围")

    scale = max(render_scale, 1.45) if min(x1 - x0, y1 - y0) < 0.045 else render_scale
    try:
        doc = fitz.open(pdf_path)
    except Exception as exc:
        raise ValueError("无法读取 PDF：文件已损坏或不是有效的 PDF 格式") from exc
    try:
        page_count = len(doc)
        if page < 1 or page > page_count:
            raise ValueError("页码超出文档范围")
        scanned_pages = min(page_count, max(1, int(max_pages)))
        src_pix = doc[page - 1].get_pixmap(
            matrix=fitz.Matrix(scale, scale),
            alpha=False,
            colorspace=fitz.csRGB,
        )
        src_pixels = np.frombuffer(src_pix.samples, dtype=np.uint8).reshape(
            src_pix.height, src_pix.width, 3
        )
        sh, sw = src_pixels.shape[:2]
        tx0 = max(0, int(round(x0 * sw)))
        ty0 = max(0, int(round(y0 * sh)))
        tx1 = min(sw, max(tx0 + 8, int(round(x1 * sw))))
        ty1 = min(sh, max(ty0 + 8, int(round(y1 * sh))))
        tmpl = src_pixels[ty0:ty1, tx0:tx1].copy()
        th, tw = tmpl.shape[:2]
        tmpl_gray = cv2.cvtColor(tmpl, cv2.COLOR_RGB2GRAY)
        fg_ys, fg_xs = np.where(tmpl_gray < 240)
        if fg_ys.size >= 12:
            gx0 = max(0, tx0 + int(fg_xs.min()) - 3)
            gy0 = max(0, ty0 + int(fg_ys.min()) - 3)
            gx1 = min(sw, tx0 + int(fg_xs.max()) + 4)
            gy1 = min(sh, ty0 + int(fg_ys.max()) + 4)
            if gx1 - gx0 < 8 or gy1 - gy0 < 8:
                gx0, gy0, gx1, gy1 = tx0, ty0, tx1, ty1
        else:
            gx0, gy0, gx1, gy1 = tx0, ty0, tx1, ty1
        offset_x = gx0 - tx0
        offset_y = gy0 - ty0
        core_tmpl = src_pixels[gy0:gy1, gx0:gx1].copy()
        core_gray = cv2.cvtColor(core_tmpl, cv2.COLOR_RGB2GRAY)
        ch, cw = core_gray.shape[:2]
        blur_ksize = (5, 5) if min(ch, cw) >= 12 else (3, 3)
        blur_sigma = 1.1 if min(ch, cw) >= 12 else 0.8
        core_blur = cv2.GaussianBlur(core_gray, blur_ksize, blur_sigma)
        tmpl_std = float(core_gray.std())
        fg_mask = core_gray < 242
        tmpl_fg_ratio = float(fg_mask.mean()) if fg_mask.size else 0.0
        tmpl_rgb = (
            core_tmpl[fg_mask].mean(axis=0)
            if fg_mask.any()
            else core_tmpl.reshape(-1, 3).mean(axis=0)
        )
        ref_nx = gx0 / max(sw, 1)
        ref_ny = gy0 / max(sh, 1)
        same_pos_threshold = min(threshold, max(0.52, threshold - 0.18))

        matched_regions: list[RegionItem] = []
        clean_label = str(label or "").strip() or "Logo/图形"

        for p_idx in range(scanned_pages):
            if p_idx == page - 1:
                p_pixels = src_pixels
            else:
                pix = doc[p_idx].get_pixmap(
                    matrix=fitz.Matrix(scale, scale),
                    alpha=False,
                    colorspace=fitz.csRGB,
                )
                p_pixels = np.frombuffer(pix.samples, dtype=np.uint8).reshape(
                    pix.height, pix.width, 3
                )
            ph, pw = p_pixels.shape[:2]
            if ph < ch or pw < cw:
                continue

            page_boxes: list[tuple[float, float, float, float, float]] = []
            if p_idx == page - 1:
                page_boxes.append((x0, y0, x1, y1, 1.0))

            if tmpl_std >= 3.5:
                p_gray = cv2.cvtColor(p_pixels, cv2.COLOR_RGB2GRAY)
                score_map = cv2.matchTemplate(p_gray, core_gray, cv2.TM_CCOEFF_NORMED)
                rx0 = max(0, int(round((ref_nx - 0.045) * pw)))
                ry0 = max(0, int(round((ref_ny - 0.045) * ph)))
                rx1 = min(pw, int(round((ref_nx + 0.045) * pw)) + cw)
                ry1 = min(ph, int(round((ref_ny + 0.045) * ph)) + ch)
                if rx1 - rx0 >= cw and ry1 - ry0 >= ch:
                    roi_blur = cv2.GaussianBlur(p_gray[ry0:ry1, rx0:rx1], blur_ksize, blur_sigma)
                    roi_score = cv2.matchTemplate(roi_blur, core_blur, cv2.TM_CCOEFF_NORMED) * 0.98
                    sh_roi, sw_roi = roi_score.shape[:2]
                    score_map[ry0 : ry0 + sh_roi, rx0 : rx0 + sw_roi] = np.maximum(
                        score_map[ry0 : ry0 + sh_roi, rx0 : rx0 + sw_roi],
                        roi_score,
                    )
                ys, xs = np.where(score_map >= same_pos_threshold)
                if ys.size > 0:
                    scores = score_map[ys, xs]
                    order = np.argsort(scores)[::-1][:120]
                    for idx in order:
                        ry, rx = int(ys[idx]), int(xs[idx])
                        sc = float(scores[idx])
                        same_pos = (
                            abs(rx / max(pw, 1) - ref_nx) <= 0.038
                            and abs(ry / max(ph, 1) - ref_ny) <= 0.038
                        )
                        if sc < (same_pos_threshold if same_pos else threshold):
                            continue
                        bx0_px = max(0, rx - offset_x)
                        by0_px = max(0, ry - offset_y)
                        bx1_px = min(pw, bx0_px + tw)
                        by1_px = min(ph, by0_px + th)
                        cand = (bx0_px / pw, by0_px / ph, bx1_px / pw, by1_px / ph)
                        if any(_iou(cand, prev[:4]) > 0.28 for prev in page_boxes):
                            continue
                        patch = p_pixels[ry : ry + ch, rx : rx + cw]
                        patch_gray = p_gray[ry : ry + ch, rx : rx + cw]
                        p_std = float(patch_gray.std())
                        if not (tmpl_std * 0.40 <= p_std <= max(tmpl_std * 2.5, 10.0)):
                            continue
                        p_fg = patch_gray < 242
                        if tmpl_fg_ratio > 0.02:
                            p_fg_ratio = float(p_fg.mean()) if p_fg.size else 0.0
                            if not (tmpl_fg_ratio * 0.35 <= p_fg_ratio <= min(1.0, tmpl_fg_ratio * 2.8)):
                                continue
                        p_rgb = (
                            patch[p_fg].mean(axis=0)
                            if p_fg.any()
                            else patch.reshape(-1, 3).mean(axis=0)
                        )
                        if float(np.abs(p_rgb - tmpl_rgb).mean()) > 45.0:
                            continue
                        page_boxes.append((*cand, sc))

            for bx0, by0, bx1, by1, conf in page_boxes:
                matched_regions.append(
                    RegionItem(
                        id=f"REGION_{p_idx + 1:04d}_{len(matched_regions) + 1:04d}",
                        page=p_idx + 1,
                        bbox=(round(bx0, 6), round(by0, 6), round(bx1, 6), round(by1, 6)),
                        entity_type="SEAL",
                        source="manual-region",
                        confidence=round(float(conf), 3),
                        confirmed=True,
                        action="black_box",
                        recognized_text=clean_label,
                        model_version="template-match-v1",
                        coordinate_space="normalized",
                    )
                )
    finally:
        doc.close()

    return {
        "regions": [r.to_dict() for r in matched_regions],
        "count": len(matched_regions),
    }
