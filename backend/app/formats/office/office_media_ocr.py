"""OCR and pixel-level redaction/restoration for images embedded in Office headers, footers, and masters."""
from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import posixpath
import re
import zipfile
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from ...domain.highlight_palette import highlight_fill

REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
R_EMBED_ATTR = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}embed"
R_ID_ATTR = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
MEDIA_MAP_FILENAME = ".szzz_media_map.json"

_OCR_CACHE: OrderedDict[str, dict[str, Any] | None] = OrderedDict()
_OCR_CACHE_LIMIT = 64


@dataclass(frozen=True)
class MediaTextSegment:
    media_path: str
    text: str
    start: int
    end: int
    ocr_data: dict[str, Any]


def _derive_media_key(token: str, original_text: str) -> bytes:
    seed = f"szzz-office-media-v1:{token.strip()}:{original_text.strip()}".encode("utf-8")
    return hashlib.sha256(seed).digest()


def _encrypt_bytes(raw: bytes, key: bytes) -> str:
    nonce = os.urandom(12)
    ct = AESGCM(key).encrypt(nonce, raw, b"SZZZMEDIA1")
    return base64.b64encode(nonce + ct).decode("ascii")


def _decrypt_bytes(encoded: str, key: bytes) -> bytes | None:
    try:
         blob = base64.b64decode(encoded)
         if len(blob) < 28:
             return None
         nonce, ct = blob[:12], blob[12:]
         return AESGCM(key).decrypt(nonce, ct, b"SZZZMEDIA1")
    except Exception:
        return None


def read_media_manifest(archive: zipfile.ZipFile, prefix: str = "word/media") -> dict[str, Any]:
    manifest_path = f"{prefix}/{MEDIA_MAP_FILENAME}"
    if manifest_path not in archive.namelist():
        return {}
    try:
        data = json.loads(archive.read(manifest_path).decode("utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def referenced_media_paths(
    archive: zipfile.ZipFile,
    part_names: list[str],
) -> list[str]:
    """Return unique media zip paths referenced by the given XML parts (e.g. header/footer XMLs) in order."""
    available = set(archive.namelist())
    found: list[str] = []
    seen: set[str] = set()

    for part_name in part_names:
        if part_name not in available:
            continue
        part_dir = posixpath.dirname(part_name)
        part_base = posixpath.basename(part_name)
        rels_path = posixpath.join(part_dir, "_rels", f"{part_base}.rels")
        if rels_path not in available:
            continue
        try:
            rels_root = ET.fromstring(archive.read(rels_path))
        except Exception:
            continue
        rid_to_target: dict[str, str] = {}
        for rel in rels_root.findall(f"{{{REL_NS}}}Relationship"):
            if rel.get("TargetMode") == "External":
                continue
            rid = rel.get("Id") or ""
            target = rel.get("Target") or ""
            rel_type = rel.get("Type") or ""
            if not rid or not target:
                continue
            if not (rel_type.endswith("/image") or "media/" in target.lower()):
                continue
            if target.startswith("/"):
                resolved = target.lstrip("/")
            else:
                resolved = posixpath.normpath(posixpath.join(part_dir, target))
            if resolved in available:
                rid_to_target[rid] = resolved

        if not rid_to_target:
            continue

        try:
            part_root = ET.fromstring(archive.read(part_name))
            ordered_rids: list[str] = []
            for elem in part_root.iter():
                rid = elem.get(R_EMBED_ATTR) or elem.get(R_ID_ATTR)
                if rid and rid in rid_to_target:
                    ordered_rids.append(rid)
        except Exception:
            ordered_rids = list(rid_to_target.keys())

        for rid in ordered_rids + list(rid_to_target.keys()):
            target_path = rid_to_target.get(rid)
            if target_path and target_path not in seen:
                seen.add(target_path)
                found.append(target_path)

    return found


def ocr_image_bytes(raw_bytes: bytes) -> dict[str, Any] | None:
    """Run local RapidOCR on an embedded header/footer image and return text + per-char pixel boxes."""
    if not raw_bytes or len(raw_bytes) < 200:
        return None
    digest = hashlib.sha256(raw_bytes).hexdigest()
    if digest in _OCR_CACHE:
        _OCR_CACHE.move_to_end(digest)
        return _OCR_CACHE[digest]

    try:
        from PIL import Image
        import numpy as np
        from ...ocr.engines.rapidocr_client import (
            _assemble_page,
            _clean_red_seal_rois,
            _engine,
            _layout_lines,
            _merge_seal_cleaned_rows,
            _ocr_rows,
        )

        with Image.open(io.BytesIO(raw_bytes)) as img:
            width, height = img.size
            if width < 48 or height < 16:
                _OCR_CACHE[digest] = None
                return None
            rgb = np.asarray(img.convert("RGB"))

        engine = _engine()
        result = engine(rgb, return_word_box=True, return_single_char_box=True)
        raw_rows = _ocr_rows(result)
        clean_img, seal_rois = _clean_red_seal_rois(rgb)
        if clean_img is not None and seal_rois:
            raw_rows = _merge_seal_cleaned_rows(engine, clean_img, seal_rois, raw_rows)
        if not raw_rows:
            _OCR_CACHE[digest] = None
            return None
        assembled = _assemble_page(_layout_lines(raw_rows))
        text = str(assembled.get("text") or "")
        if not text.strip():
            _OCR_CACHE[digest] = None
            return None
        payload = {
            "text": text,
            "lines": assembled.get("lines") or [],
            "chars": assembled.get("chars") or [],
            "width": float(width),
            "height": float(height),
            "sha256": digest,
        }
        _OCR_CACHE[digest] = payload
        while len(_OCR_CACHE) > _OCR_CACHE_LIMIT:
            _OCR_CACHE.popitem(last=False)
        return payload
    except Exception:
        return None


def extract_media_ocr_for_part(
    archive: zipfile.ZipFile,
    media_path: str,
    manifest: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    if manifest and isinstance(manifest.get(media_path), dict):
        entry = manifest[media_path]
        if isinstance(entry.get("text"), str) and entry["text"].strip():
            return entry
    try:
        raw_bytes = archive.read(media_path)
    except Exception:
        return None
    return ocr_image_bytes(raw_bytes)


def _load_cjk_font(size: int):
    from PIL import ImageFont

    candidates = (
        "/System/Library/Fonts/PingFang.ttc",
        "/System/Library/Fonts/STHeiti Light.ttc",
        "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
        "C:/Windows/Fonts/msyh.ttc",
        "C:/Windows/Fonts/simhei.ttf",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
    )
    for path in candidates:
        if os.path.isfile(path):
            try:
                return ImageFont.truetype(path, max(9, int(size)))
            except Exception:
                continue
    return ImageFont.load_default()


def _hex_to_rgb(hex_color: str, fallback: tuple[int, int, int] = (221, 235, 255)) -> tuple[int, int, int]:
    cleaned = str(hex_color or "").strip().lstrip("#")
    if len(cleaned) == 6:
        try:
            return (int(cleaned[0:2], 16), int(cleaned[2:4], 16), int(cleaned[4:6], 16))
        except ValueError:
            pass
    return fallback


def _char_boxes_for_span(
    chars: list[dict[str, Any]], start: int, end: int
) -> list[list[float]]:
    """Group character bboxes in [start, end) by line into tight line rectangles."""
    by_line: dict[int, list[list[float]]] = {}
    for idx in range(max(0, start), min(len(chars), end)):
        entry = chars[idx]
        if not isinstance(entry, dict):
            continue
        bbox = entry.get("bbox")
        if not isinstance(bbox, (list, tuple)) or len(bbox) != 4:
            continue
        line_no = int(entry.get("line") or 0)
        by_line.setdefault(line_no, []).append([float(v) for v in bbox])
    line_boxes: list[list[float]] = []
    for line_no in sorted(by_line):
        boxes = by_line[line_no]
        x0 = min(b[0] for b in boxes)
        y0 = min(b[1] for b in boxes)
        x1 = max(b[2] for b in boxes)
        y1 = max(b[3] for b in boxes)
        if x1 > x0 and y1 > y0:
            line_boxes.append([x0, y0, x1, y1])
    return line_boxes


def render_redacted_media(
    raw_bytes: bytes,
    ocr_data: dict[str, Any],
    local_replacements: list[tuple[int, int, str, str, str]],
    *,
    redaction_mode: str = "placeholder",
) -> tuple[bytes, dict[str, Any]]:
    """Paint redactions onto an embedded image and return (modified_bytes, manifest_entry).

    Each item in `local_replacements` is `(local_start, local_end, original_text, redacted_text, entity_type)`.
    """
    from PIL import Image, ImageDraw

    chars = ocr_data.get("chars") or []
    orig_text = str(ocr_data.get("text") or "")
    width = float(ocr_data.get("width") or 1.0)
    height = float(ocr_data.get("height") or 1.0)

    with Image.open(io.BytesIO(raw_bytes)) as src_img:
        img_format = src_img.format or "PNG"
        canvas = src_img.convert("RGB")

    draw = ImageDraw.Draw(canvas)
    spans_meta: list[dict[str, Any]] = []
    covered_char_indices: set[int] = set()

    # Build new text from end to start
    redacted_text = orig_text
    for local_start, local_end, _orig, rep_text, _etype in sorted(
        local_replacements, key=lambda item: item[0], reverse=True
    ):
        redacted_text = redacted_text[:local_start] + rep_text + redacted_text[local_end:]

    for local_start, local_end, orig_val, rep_text, entity_type in sorted(
        local_replacements, key=lambda item: item[0]
    ):
        line_boxes = _char_boxes_for_span(chars, local_start, local_end)
        if not line_boxes:
            continue
        for idx in range(max(0, local_start), min(len(chars), local_end)):
            covered_char_indices.add(idx)

        ux0 = max(0.0, min(b[0] for b in line_boxes) - 2.0)
        uy0 = max(0.0, min(b[1] for b in line_boxes) - 2.0)
        ux1 = min(width, max(b[2] for b in line_boxes) + 2.0)
        uy1 = min(height, max(b[3] for b in line_boxes) + 2.0)

        if redaction_mode == "black_box":
            for bx0, by0, bx1, by1 in line_boxes:
                draw.rectangle(
                    [max(0, bx0 - 2), max(0, by0 - 2), min(width, bx1 + 2), min(height, by1 + 2)],
                    fill=(17, 24, 39),
                )
        elif redaction_mode == "asterisk":
            for bx0, by0, bx1, by1 in line_boxes:
                rx0, ry0, rx1, ry1 = max(0, bx0 - 2), max(0, by0 - 2), min(width, bx1 + 2), min(height, by1 + 2)
                draw.rectangle([rx0, ry0, rx1, ry1], fill=(255, 255, 255), outline=(203, 213, 225), width=1)
                font_h = max(10, int((ry1 - ry0) * 0.72))
                font = _load_cjk_font(font_h)
                stars = "*" * min(12, max(3, int((rx1 - rx0) / max(6, font_h * 0.55))))
                draw.text((rx0 + 4, ry0 + max(0, (ry1 - ry0 - font_h) / 2)), stars, fill=(17, 24, 39), font=font)
        else:
            # Placeholder mode: clean white box with subtle border and placeholder label
            for bx0, by0, bx1, by1 in line_boxes:
                rx0, ry0, rx1, ry1 = max(0, bx0 - 2), max(0, by0 - 2), min(width, bx1 + 2), min(height, by1 + 2)
                draw.rectangle([rx0, ry0, rx1, ry1], fill=(255, 255, 255), outline=(148, 163, 184), width=1)
            first_box = line_boxes[0]
            rx0, ry0, rx1, ry1 = (
                max(0, first_box[0] - 2),
                max(0, first_box[1] - 2),
                min(width, first_box[2] + 2),
                min(height, first_box[3] + 2),
            )
            box_w = max(12.0, rx1 - rx0 - 6.0)
            box_h = max(10.0, ry1 - ry0 - 2.0)
            font_size = min(int(box_h * 0.78), max(9, int(box_w / max(1, len(rep_text) * 0.82))))
            font = _load_cjk_font(font_size)
            draw.text(
                (rx0 + 3, ry0 + max(0, (ry1 - ry0 - font_size) / 2 - 1)),
                rep_text,
                fill=(30, 64, 175),
                font=font,
            )

        spans_meta.append(
            {
                "token": rep_text,
                "entity_type": entity_type,
                "bbox": [ux0 / width, uy0 / height, ux1 / width, uy1 / height],
                "line_bboxes": [[b[0] / width, b[1] / height, b[2] / width, b[3] / height] for b in line_boxes],
            }
        )

    out_buf = io.BytesIO()
    if img_format.upper() in {"JPEG", "JPG"}:
        canvas.save(out_buf, format="JPEG", quality=94)
    else:
        canvas.save(out_buf, format="PNG")
    modified_bytes = out_buf.getvalue()

    vaults: list[dict[str, str]] = []
    if redaction_mode == "placeholder":
        seen_tokens: set[str] = set()
        for _s, _e, orig_val, rep_text, _etype in local_replacements:
            if not orig_val or not rep_text or rep_text in seen_tokens:
                continue
            seen_tokens.add(rep_text)
            key = _derive_media_key(rep_text, orig_val)
            vaults.append({"token": rep_text, "blob": _encrypt_bytes(raw_bytes, key)})
            if len(vaults) >= 3:
                break

    # Build character / token boxes for the redacted preview PDF text layer
    redacted_lines: list[dict[str, Any]] = []
    for span in spans_meta:
        bx0, by0, bx1, by1 = span["bbox"]
        redacted_lines.append(
            {
                "text": span["token"],
                "bbox": [bx0 * width, by0 * height, bx1 * width, by1 * height],
            }
        )

    manifest_entry = {
        "text": redacted_text,
        "width": width,
        "height": height,
        "mode": redaction_mode,
        "spans": spans_meta,
        "lines": redacted_lines,
        "chars": [],
        "vaults": vaults,
    }
    return modified_bytes, manifest_entry


def render_highlighted_media(
    raw_bytes: bytes,
    ocr_data: dict[str, Any],
    local_spans: list[tuple[int, int, str]],
) -> bytes:
    """Tint matched spans on an embedded image with pastel highlight colors."""
    if not local_spans:
        return raw_bytes
    from PIL import Image, ImageDraw

    chars = ocr_data.get("chars") or []
    width = float(ocr_data.get("width") or 1.0)
    height = float(ocr_data.get("height") or 1.0)

    with Image.open(io.BytesIO(raw_bytes)) as src_img:
        img_format = src_img.format or "PNG"
        base = src_img.convert("RGBA")

    overlay = Image.new("RGBA", base.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    for local_start, local_end, entity_type in local_spans:
        rgb = _hex_to_rgb(highlight_fill(entity_type))
        for bx0, by0, bx1, by1 in _char_boxes_for_span(chars, local_start, local_end):
            draw.rectangle(
                [max(0, bx0 - 2), max(0, by0 - 1), min(width, bx1 + 2), min(height, by1 + 1)],
                fill=(*rgb, 110),
                outline=(*rgb, 210),
                width=1,
            )

    combined = Image.alpha_composite(base, overlay).convert("RGB")
    out_buf = io.BytesIO()
    if img_format.upper() in {"JPEG", "JPG"}:
        combined.save(out_buf, format="JPEG", quality=94)
    else:
        combined.save(out_buf, format="PNG")
    return out_buf.getvalue()


def restore_redacted_media(
    entry: dict[str, Any],
    token_to_original: dict[str, str],
) -> bytes | None:
    """Unlock the original unredacted image bytes using the restored token->original mapping or region vault."""
    for vault in entry.get("vaults") or []:
        if not isinstance(vault, dict):
            continue
        token = str(vault.get("token") or "").strip()
        blob = str(vault.get("blob") or "").strip()
        if not token or not blob:
            continue
        if token == "__REGION__":
            media_key = str(vault.get("media_path") or "__REGION__")
            decrypted = _decrypt_bytes(blob, _derive_media_key("__REGION__", media_key))
            if decrypted:
                return decrypted
            continue
        orig = token_to_original.get(token)
        if not orig:
            continue
        decrypted = _decrypt_bytes(blob, _derive_media_key(token, orig))
        if decrypted:
            return decrypted
    return None


def _media_thumb16(raw_bytes: bytes) -> tuple[list[float], float] | None:
    try:
        from PIL import Image

        with Image.open(io.BytesIO(raw_bytes)) as img:
            w, h = img.size
            if w <= 0 or h <= 0:
                return None
            small = img.convert("L").resize((16, 16))
            vals = [float(p) / 255.0 for p in small.getdata()]
            return vals, float(w) / float(h)
    except Exception:
        return None


def _normalized_region_bbox(region: Any) -> tuple[float, float, float, float]:
    bx0, by0, bx1, by1 = (float(v) for v in region.bbox[:4])
    if max(abs(bx0), abs(by0), abs(bx1), abs(by1)) > 1.05:
        pw = float(getattr(region, "page_width", None) or 595.0)
        ph = float(getattr(region, "page_height", None) or 842.0)
        bx0, bx1 = bx0 / pw, bx1 / pw
        by0, by1 = by0 / ph, by1 / ph
    return (
        max(0.0, min(1.0, min(bx0, bx1))),
        max(0.0, min(1.0, min(by0, by1))),
        max(0.0, min(1.0, max(bx0, bx1))),
        max(0.0, min(1.0, max(by0, by1))),
    )


def _match_regions_via_preview_pdf(
    archive: zipfile.ZipFile,
    input_path: Path,
    confirmed_regions: list[Any],
    all_media: list[str],
) -> tuple[
    dict[str, list[tuple[tuple[float, float, float, float], Any]]],
    set[int],
    set[int],
    set[int],
]:
    """Match confirmed regions against embedded archive media via LibreOffice preview PDF."""
    matched_by_media: dict[str, list[tuple[tuple[float, float, float, float], Any]]] = {}
    matched_region_ids: set[int] = set()
    evaluated_region_ids: set[int] = set()
    on_image_region_ids: set[int] = set()

    try:
        from . import office_preview_pdf as office_preview
        import fitz

        if input_path.is_file() and office_preview.available():
            thumbs: dict[str, tuple[list[float], float]] = {}
            for mp in all_media:
                try:
                    t = _media_thumb16(archive.read(mp))
                    if t is not None:
                        thumbs[mp] = t
                except Exception:
                    continue
            pdf_bytes = office_preview.preview_pdf(input_path.read_bytes(), input_path.name)
            pdf_doc = fitz.open(stream=pdf_bytes, filetype="pdf")
            try:
                for r_idx, region in enumerate(confirmed_regions):
                    page_no = max(1, int(getattr(region, "page", 1) or 1))
                    if page_no > len(pdf_doc):
                        continue
                    evaluated_region_ids.add(r_idx)
                    page = pdf_doc[page_no - 1]
                    pw = float(page.rect.width or 1.0)
                    ph = float(page.rect.height or 1.0)
                    nbx0, nby0, nbx1, nby1 = _normalized_region_bbox(region)
                    rx0, ry0, rx1, ry1 = nbx0 * pw, nby0 * ph, nbx1 * pw, nby1 * ph
                    r_rect = fitz.Rect(rx0, ry0, rx1, ry1)

                    seen_xrefs: set[int] = set()
                    for info in page.get_images(full=True):
                        xref = info[0]
                        if xref in seen_xrefs:
                            continue
                        seen_xrefs.add(xref)
                        rects = [rect for rect, _m in page.get_image_rects(xref, transform=True)]
                        overlapping_rects = [
                            rect for rect in rects if rect.intersects(r_rect) and rect.width > 4 and rect.height > 4
                        ]
                        if not overlapping_rects:
                            continue
                        on_image_region_ids.add(r_idx)
                        extracted = pdf_doc.extract_image(xref)
                        img_bytes = extracted.get("image") if isinstance(extracted, dict) else None
                        if not img_bytes:
                            continue
                        xref_thumb = _media_thumb16(img_bytes)
                        if xref_thumb is None or not thumbs:
                            continue
                        best_mp = None
                        best_score = 999.0
                        for mp, (mp_vec, mp_ar) in thumbs.items():
                            ar_diff = abs(mp_ar - xref_thumb[1]) / max(0.2, mp_ar, xref_thumb[1])
                            if ar_diff > 0.35:
                                continue
                            l1 = sum(abs(a - b) for a, b in zip(mp_vec, xref_thumb[0])) / len(mp_vec)
                            score = l1 + ar_diff * 0.25
                            if score < best_score:
                                best_score = score
                                best_mp = mp
                        if best_mp is None or best_score > 0.32:
                            continue
                        for rect in overlapping_rects:
                            inter = rect & r_rect
                            if inter.is_empty or inter.width <= 1 or inter.height <= 1:
                                continue
                            rel_x0 = max(0.0, min(1.0, (inter.x0 - rect.x0) / rect.width))
                            rel_y0 = max(0.0, min(1.0, (inter.y0 - rect.y0) / rect.height))
                            rel_x1 = max(0.0, min(1.0, (inter.x1 - rect.x0) / rect.width))
                            rel_y1 = max(0.0, min(1.0, (inter.y1 - rect.y0) / rect.height))
                            cov = (inter.width * inter.height) / max(1.0, rect.width * rect.height)
                            if cov >= 0.55:
                                rel_box = (0.0, 0.0, 1.0, 1.0)
                            else:
                                rel_box = (rel_x0, rel_y0, rel_x1, rel_y1)
                            matched_by_media.setdefault(best_mp, []).append((rel_box, region))
                            matched_region_ids.add(r_idx)
            finally:
                pdf_doc.close()
    except Exception:
        pass

    return matched_by_media, matched_region_ids, evaluated_region_ids, on_image_region_ids


def _paint_region_media(
    archive: zipfile.ZipFile,
    matched_by_media: dict[str, list[tuple[tuple[float, float, float, float], Any]]],
    extra_files: dict[str, bytes],
    manifest: dict[str, Any],
    *,
    redaction_mode: str = "placeholder",
) -> None:
    """Paint confirmed region masks onto matched embedded images and record placeholder vaults."""
    if not matched_by_media:
        return

    from PIL import Image, ImageDraw

    for media_path, specs in matched_by_media.items():
        try:
            orig_raw_bytes = archive.read(media_path)
            current_bytes = extra_files.get(media_path, orig_raw_bytes)
            with Image.open(io.BytesIO(current_bytes)) as src_img:
                img_format = src_img.format or "PNG"
                width, height = src_img.size
                canvas = src_img.convert("RGB")
            draw = ImageDraw.Draw(canvas)
            for (rx0, ry0, rx1, ry1), region in specs:
                px0 = max(0, int(rx0 * width))
                py0 = max(0, int(ry0 * height))
                px1 = min(width, max(px0 + 4, int(rx1 * width)))
                py1 = min(height, max(py0 + 4, int(ry1 * height)))
                if redaction_mode == "black_box":
                    draw.rectangle([px0, py0, px1, py1], fill=(17, 24, 39))
                elif redaction_mode == "asterisk":
                    draw.rectangle([px0, py0, px1, py1], fill=(255, 255, 255), outline=(203, 213, 225), width=1)
                    box_h = max(10, py1 - py0)
                    font_h = max(10, min(28, int(box_h * 0.45)))
                    font = _load_cjk_font(font_h)
                    draw.text(
                        (px0 + max(2, (px1 - px0) // 6), py0 + max(0, (py1 - py0 - font_h) // 2)),
                        "******",
                        fill=(17, 24, 39),
                        font=font,
                    )
                else:
                    label_txt = f"[{getattr(region, 'recognized_text', '') or 'Logo/图形'}]"
                    draw.rectangle([px0, py0, px1, py1], fill=(255, 255, 255), outline=(148, 163, 184), width=1)
                    box_w = max(12, px1 - px0 - 6)
                    box_h = max(10, py1 - py0 - 4)
                    font_size = min(int(box_h * 0.55), max(9, int(box_w / max(1, len(label_txt) * 0.9))))
                    font = _load_cjk_font(font_size)
                    draw.text(
                        (px0 + 3, py0 + max(0, (py1 - py0 - font_size) // 2)),
                        label_txt,
                        fill=(30, 64, 175),
                        font=font,
                    )
            out_buf = io.BytesIO()
            if img_format.upper() in {"JPEG", "JPG"}:
                canvas.save(out_buf, format="JPEG", quality=94)
            else:
                canvas.save(out_buf, format="PNG")
            extra_files[media_path] = out_buf.getvalue()

            if redaction_mode == "placeholder":
                entry = manifest.setdefault(
                    media_path,
                    {
                        "text": "",
                        "width": float(width),
                        "height": float(height),
                        "mode": redaction_mode,
                        "spans": [],
                        "lines": [],
                        "chars": [],
                        "vaults": [],
                    },
                )
                vaults = entry.setdefault("vaults", [])
                if not any(isinstance(v, dict) and v.get("token") == "__REGION__" for v in vaults):
                    vaults.append(
                        {
                            "token": "__REGION__",
                            "media_path": media_path,
                            "blob": _encrypt_bytes(
                                orig_raw_bytes, _derive_media_key("__REGION__", media_path)
                            ),
                        }
                    )
        except Exception:
            continue


def redact_docx_region_media(
    archive: zipfile.ZipFile,
    input_path: Path,
    redaction_map: Any,
    extra_files: dict[str, bytes],
    manifest: dict[str, Any],
    *,
    redaction_mode: str = "placeholder",
) -> None:
    """Apply confirmed RegionItems (e.g. boxed or detected Logos, Seals, Signatures, QR codes)
    onto the corresponding embedded images in `word/media/*` inside a `.docx` archive."""
    confirmed_regions = [
        r
        for r in (getattr(redaction_map, "regions", None) or [])
        if getattr(r, "confirmed", False)
        and not getattr(r, "redaction_disabled", False)
        and len(getattr(r, "bbox", ()) or ()) == 4
    ]
    if not confirmed_regions:
        return

    names = sorted(archive.namelist())
    header_parts = [n for n in names if re.fullmatch(r"word/header\d+\.xml", n)]
    footer_parts = [n for n in names if re.fullmatch(r"word/footer\d+\.xml", n)]
    header_media = referenced_media_paths(archive, header_parts)
    footer_media = referenced_media_paths(archive, footer_parts)
    body_media = referenced_media_paths(archive, ["word/document.xml"])
    raw_media = [
        n
        for n in names
        if n.startswith("word/media/")
        and not n.endswith(".json")
        and Path(n).suffix.lower() in {".png", ".jpg", ".jpeg", ".bmp", ".gif", ".webp", ".tif", ".tiff"}
    ]
    all_media = list(dict.fromkeys([*header_media, *footer_media, *body_media, *raw_media]))
    if not all_media:
        return

    # 1. Try exact PDF page image rect matching when LibreOffice preview PDF is available
    matched_by_media, matched_region_ids, evaluated_region_ids, on_image_region_ids = (
        _match_regions_via_preview_pdf(archive, input_path, confirmed_regions, all_media)
    )

    # 2. Fallback structural matching (header / footer / body media) only when preview
    # PDF was unavailable or the region actually overlapped an image on that page.
    for r_idx, region in enumerate(confirmed_regions):
        if r_idx in matched_region_ids:
            continue
        if r_idx in evaluated_region_ids and r_idx not in on_image_region_ids:
            continue
        nbx0, nby0, nbx1, nby1 = _normalized_region_bbox(region)
        target_mp = None
        if nby1 <= 0.24 and header_media:
            idx = min(len(header_media) - 1, int(nbx0 * len(header_media)))
            target_mp = header_media[max(0, idx)]
        elif nby0 >= 0.76 and footer_media:
            idx = min(len(footer_media) - 1, int(nbx0 * len(footer_media)))
            target_mp = footer_media[max(0, idx)]
        elif body_media:
            page_idx = max(0, int(getattr(region, "page", 1) or 1) - 1)
            target_mp = body_media[min(len(body_media) - 1, page_idx)]
        elif all_media:
            target_mp = all_media[0]
        if target_mp:
            matched_by_media.setdefault(target_mp, []).append(((0.0, 0.0, 1.0, 1.0), region))

    _paint_region_media(
        archive,
        matched_by_media,
        extra_files,
        manifest,
        redaction_mode=redaction_mode,
    )


def redact_pptx_region_media(
    input_path: Path,
    redaction_map: Any,
    *,
    redaction_mode: str = "placeholder",
) -> dict[str, bytes]:
    """Apply confirmed RegionItems onto matching embedded images in `ppt/media/*` inside a `.pptx` archive."""
    confirmed_regions = [
        r
        for r in (getattr(redaction_map, "regions", None) or [])
        if getattr(r, "confirmed", False)
        and not getattr(r, "redaction_disabled", False)
        and len(getattr(r, "bbox", ()) or ()) == 4
    ]
    if not confirmed_regions or not input_path.is_file():
        return {}

    try:
        with zipfile.ZipFile(input_path, "r") as archive:
            all_media = [
                n
                for n in sorted(archive.namelist())
                if n.startswith("ppt/media/")
                and not n.endswith(".json")
                and Path(n).suffix.lower()
                in {".png", ".jpg", ".jpeg", ".bmp", ".gif", ".webp", ".tif", ".tiff"}
            ]
            if not all_media:
                return {}
            matched_by_media, _, _, _ = _match_regions_via_preview_pdf(
                archive, input_path, confirmed_regions, all_media
            )
            if not matched_by_media:
                return {}
            extra_files: dict[str, bytes] = {}
            manifest: dict[str, Any] = {}
            _paint_region_media(
                archive,
                matched_by_media,
                extra_files,
                manifest,
                redaction_mode=redaction_mode,
            )
            return extra_files
    except Exception:
        return {}
