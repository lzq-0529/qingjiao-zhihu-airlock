from __future__ import annotations

import hashlib
import re
import tempfile
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Iterable

from ...domain.models import EntityItem, RedactionMap, RegionItem
from ...domain.redaction_mode import rendered_items
from ...domain.lexicon import token_aliases
from ...core.job_progress import report_progress
from .pdf_scrub import scrub_pdf_side_channels

try:
    import fitz
except ImportError:  # pragma: no cover - environments without the PDF bundle
    fitz = None  # type: ignore[assignment]


def _ensure_pymupdf() -> None:
    if fitz is None:
        raise RuntimeError(
            "在 PDF 原件上改字需要 PyMuPDF。请进入 backend 目录运行："
            ".venv/bin/python -m pip install -r requirements-pdf.txt "
            "-i https://pypi.tuna.tsinghua.edu.cn/simple"
        )


_OCR_SPAN_SLACK_CHARS = 0.8


def _compact(value: str) -> str:
    return "".join(str(value or "").split())


def replacement_pairs(redaction_map: RedactionMap) -> list[tuple[str, str]]:
    pairs: dict[str, str] = {}
    for item in redaction_map.items:
        original = str(item.original_text or "")
        token = str(item.redacted_text or "")
        key = _compact(original)
        if not key or (not _compact(token) and item.output_mode != "blank") or key == _compact(token):
            continue
        pairs.setdefault(key, (original, token))
    return sorted(pairs.values(), key=lambda pair: len(_compact(pair[0])), reverse=True)


def invert_redaction_map(redaction_map: RedactionMap) -> RedactionMap:
    return RedactionMap(
        source_file=redaction_map.source_file,
        created_at=redaction_map.created_at,
        tool_version=redaction_map.tool_version,
        items=[
            EntityItem(
                id=item.id,
                original_text=item.redacted_text,
                redacted_text=item.original_text,
                entity_type=item.entity_type,
                source=item.source,
                confidence=item.confidence,
                start=item.start,
                end=item.end,
                confirmed=item.confirmed,
                role=item.role,
                field_name=item.field_name,
                custom_type_id=item.custom_type_id,
            )
            for item in redaction_map.items
        ],
        redaction_mode="placeholder",
    )


@dataclass(frozen=True)
class _Glyph:
    text: str
    rect: Any


@dataclass
class _Hit:
    original: str
    token: str
    rects: list[Any]
    item_id: str = ""
    enabled: bool = True


def extract_pdf_plain(pdf_path: Path) -> str:
    _ensure_pymupdf()
    try:
        doc = fitz.open(pdf_path)
    except Exception as exc:
        raise ValueError("无法读取 PDF：文件已损坏或不是有效的 PDF 格式") from exc
    try:
        return "\n".join((page.get_text("text") or "").strip() for page in doc)
    finally:
        doc.close()


def export_redacted_pdf(
    input_path: Path,
    output_path: Path,
    redaction_map: RedactionMap,
    *,
    enable_ocr: bool = False,
    pages_using_ocr: Iterable[int] | None = None,
    remote_ocr_pages: Iterable[dict[str, Any]] | None = None,
    source_text: str | None = None,
    mode: str = "placeholder",
) -> dict[str, Any]:
    """Replace mapped phrases on the original PDF pages and write a new PDF."""
    _ensure_pymupdf()
    mode = str(mode or "placeholder").strip().lower()
    if mode not in {"placeholder", "black_box", "asterisk"}:
        raise ValueError("PDF 脱敏方式只能是 placeholder、black_box 或 asterisk")
    source_map = redaction_map
    if redaction_map.output_policy.get("types"):
        # Resolve all strings through the same decision as Office/TXT. Do not
        # overwrite the saved restorable tokens or the source-coordinate map.
        redaction_map = replace(redaction_map, items=rendered_items(redaction_map.items, mode))
        mode = "placeholder"
    binary_digest = hashlib.sha256(input_path.read_bytes()).hexdigest()
    if redaction_map.source_binary_digest and redaction_map.source_binary_digest != binary_digest:
        raise ValueError("页面区域不属于当前 PDF，已停止导出")
    pairs = replacement_pairs(redaction_map)
    ocr_pages = {int(page) for page in (pages_using_ocr or []) if int(page) > 0}
    remote_pages = list(remote_ocr_pages or [])
    found: set[str] = set()
    applied = 0
    region_applied = 0
    alignment_fallback: list[str] = []
    pdf_layout: dict[str, list[dict[str, Any]]] = {}
    confirmed_regions = [region for region in redaction_map.regions if region.confirmed]
    regions_by_page: dict[int, list[RegionItem]] = {}
    for region in confirmed_regions:
        regions_by_page.setdefault(region.page, []).append(region)

    # Bake OCR geometry into an invisible text layer so the ordinary glyph /
    # search path can locate fields. Character boxes (when present) land each
    # glyph on its own cell; line boxes remain the fallback.
    working_path = input_path
    sandwich_dir: tempfile.TemporaryDirectory[str] | None = None
    if remote_pages:
        try:
            from .ocr_text_layer import embed_ocr_text_layer

            sandwich_dir = tempfile.TemporaryDirectory(prefix="szzz-sandwich-")
            sandwich_path = Path(sandwich_dir.name) / "searchable.pdf"
            embed_ocr_text_layer(input_path, sandwich_path, remote_pages)
            working_path = sandwich_path
        except Exception:
            if sandwich_dir is not None:
                sandwich_dir.cleanup()
                sandwich_dir = None
            working_path = input_path

    try:
        doc = fitz.open(working_path)
    except Exception as exc:
        if sandwich_dir is not None:
            sandwich_dir.cleanup()
        raise ValueError("无法读取 PDF：文件已损坏或不是有效的 PDF 格式") from exc
    try:
        if any(page_number > len(doc) for page_number in regions_by_page):
            raise ValueError("页面区域超出当前 PDF 页数，已停止导出")
        page_hits = []
        page_total = len(doc)
        for page_index, page in enumerate(doc):
            report_progress(
                "pdf_locate",
                page_index,
                page_total,
                f"正在定位敏感内容：已完成 {page_index}/{page_total} 页",
            )
            hits = _find_page_hits(
                page,
                pairs,
                pdf_path=working_path,
                page_index=page_index,
                enable_ocr=enable_ocr or (page_index + 1) in ocr_pages,
                remote_ocr_page=remote_pages[page_index] if page_index < len(remote_pages) else None,
                cover_wrapped_blocks=mode == "black_box",
                ocr_page=(page_index + 1) in ocr_pages,
                remote_meta_present=bool(remote_pages),
            )
            if ((page_index + 1) in ocr_pages) and not (
                page_index < len(remote_pages) and remote_pages[page_index]
            ):
                for hit in hits:
                    hit.rects = [_ocr_margin(rect, page.rect) for rect in hit.rects]
            page_hits.append(hits)
        report_progress("pdf_align", page_total, page_total, f"敏感内容定位完成，共 {page_total} 页；正在校验文字位置")
        if source_text is not None:
            from ...domain.span_contract import validate_map
            import re
            validate_map(source_text, source_map)
            # Drop the provisional tokens from geometry search; only spans that
            # finish the source-text alignment below may paint or highlight.
            for hits in page_hits:
                for hit in hits:
                    hit.token = ""
                    hit.item_id = ""
                    hit.enabled = False
            compact_source = _compact(source_text)
            selected: dict[str, dict[int, EntityItem]] = {}
            for item in redaction_map.items:
                key = _compact(item.original_text)
                if not key or item.original_text == item.redacted_text: continue
                positions = [m.start() for m in re.finditer(re.escape(key), compact_source)]
                offset = len(_compact(source_text[:item.start]))
                if offset not in positions:
                    raise ValueError("PDF 字段坐标无法对齐，请重新识别后导出。")
                selected.setdefault(key, {})[positions.index(offset)] = item
            for key, ordinals in selected.items():
                located = [
                    (page_idx, hit)
                    for page_idx, hits in enumerate(page_hits)
                    for hit in hits
                    if _compact(hit.original) == key
                ]
                expected = len(re.findall(re.escape(key), compact_source))
                ordered_items = [ordinals[index] for index in sorted(ordinals)]
                if len(located) != expected:
                    tokens = {
                        item.redacted_text
                        for item in ordinals.values()
                    }
                    excluded = any(
                        _compact(item.original_text) == key
                        for item in redaction_map.exclusions
                    )
                    token_originals = {
                        _compact(item.original_text)
                        for item in redaction_map.items
                        if item.redacted_text in tokens
                    }
                    if mode == "placeholder" and (
                        len(tokens) != 1
                        or excluded
                        or token_originals != {key}
                    ):
                        raise ValueError(
                            "PDF 原文与版面数量不一致，且包含逐处排除或复用占位符，"
                            "无法安全生成可还原 PDF。"
                        )
                    # Markdown/OCR extraction and the original PDF text layer
                    # can contain different occurrence counts (logos, hidden
                    # text, line reconstruction). For irreversible modes every
                    # physical occurrence should be covered. A single,
                    # unambiguous placeholder is also safe to apply to every
                    # physical occurrence because restoration maps all copies
                    # back to the same original value.
                    fallback_token = next(iter(tokens), key)
                    for loc_index, (page_index, hit) in enumerate(located):
                        hit.token = fallback_token
                        hit.enabled = True
                        if not ordered_items:
                            continue
                        # Every painted box must keep a highlight mark. Extra
                        # physical copies stick to the nearest map item so the
                        # left pane stays in sync with the redacted preview.
                        item = ordered_items[
                            _scaled_occurrence_index(
                                loc_index,
                                len(located),
                                len(ordered_items),
                            )
                        ]
                        hit.item_id = item.id
                        _record_pdf_layout(
                            pdf_layout,
                            item.id,
                            page_index,
                            hit.rects,
                            doc[page_index],
                        )
                    alignment_fallback.append(key)
                    continue
                for occurrence_index, (page_index, hit) in enumerate(located):
                    item = ordinals.get(occurrence_index)
                    hit.token = item.redacted_text if item else ""
                    hit.enabled = item is not None
                    if item:
                        hit.item_id = item.id
                        _record_pdf_layout(
                            pdf_layout,
                            item.id,
                            page_index,
                            hit.rects,
                            doc[page_index],
                        )
        redaction_map.pdf_layout = pdf_layout
        source_map.pdf_layout = pdf_layout
        report_progress("pdf_scrub", 0, 0, "正在清理 PDF 隐藏信息")
        side_channels = scrub_pdf_side_channels(doc, redaction_map)
        for page_number, (page, hits) in enumerate(zip(doc, page_hits), start=1):
            report_progress("pdf_redact", page_number - 1, page_total,
                            f"正在应用脱敏：已完成 {page_number - 1}/{page_total} 页")
            hits = [hit for hit in hits if hit.enabled and (hit.token or redaction_map.output_policy.get("types"))]
            page_regions = regions_by_page.get(page_number, [])
            if hits or page_regions:
                applied += _apply_hits(page, hits, regions=page_regions, mode=mode)
                region_applied += len(page_regions)
                found.update(_compact(hit.original) for hit in hits)
        report_progress("pdf_write", page_total, page_total,
                        f"页面脱敏已完成，共 {page_total} 页；正在生成文件")
        _fix_builtin_cjk_widths(doc)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        doc.save(str(output_path), garbage=4, deflate=True)
    finally:
        doc.close()
        if sandwich_dir is not None:
            sandwich_dir.cleanup()

    missed = [_compact(original) for original, _token in pairs if _compact(original) not in found]
    return {
        "applied": applied,
        "missed": missed,
        "total": len(pairs),
        "mode": mode,
        "region_total": len(redaction_map.regions),
        "region_applied": region_applied,
        "region_unconfirmed": len(redaction_map.regions) - len(confirmed_regions),
        "alignment_fallback": alignment_fallback,
        "side_channels": side_channels,
    }


def _scaled_occurrence_index(
    source_ordinal: int,
    source_count: int,
    layout_count: int,
) -> int:
    if layout_count <= 1 or source_count <= 1:
        return 0
    ratio = source_ordinal / max(source_count - 1, 1)
    return min(layout_count - 1, max(0, round(ratio * (layout_count - 1))))


def _record_pdf_layout(
    layout: dict[str, list[dict[str, Any]]],
    item_id: str,
    page_index: int,
    rects: list[Any],
    page_or_rect: Any,
) -> None:
    page_rect = getattr(page_or_rect, "rect", page_or_rect)
    rot_matrix = getattr(page_or_rect, "rotation_matrix", None)
    rot = getattr(page_or_rect, "rotation", 0)
    if not item_id or not rects or page_rect.width <= 0 or page_rect.height <= 0:
        return
    marks = layout.setdefault(item_id, [])
    for raw_rect in rects:
        rect = (fitz.Rect(raw_rect) * rot_matrix) if (rot and rot_matrix is not None) else fitz.Rect(raw_rect)
        x0 = max(0.0, min(1.0, (rect.x0 - page_rect.x0) / page_rect.width))
        y0 = max(0.0, min(1.0, (rect.y0 - page_rect.y0) / page_rect.height))
        x1 = max(0.0, min(1.0, (rect.x1 - page_rect.x0) / page_rect.width))
        y1 = max(0.0, min(1.0, (rect.y1 - page_rect.y0) / page_rect.height))
        if x1 <= x0 or y1 <= y0:
            continue
        marks.append(
            {
                "page": page_index + 1,
                "bbox": [
                    round(x0, 6),
                    round(y0, 6),
                    round(x1, 6),
                    round(y1, 6),
                ],
                "coordinate_space": "normalized",
            }
        )


def _extract_page_redaction_patches(page: Any) -> tuple[list[Any], list[Any]]:
    white_patches: list[Any] = []
    region_patches: list[Any] = []
    try:
        drawings = page.get_drawings() or []
    except Exception:
        return white_patches, region_patches
    pw, ph = float(page.rect.width), float(page.rect.height)
    for dr in drawings:
        r = dr.get("rect")
        if not r or r.width <= 1.0 or r.height <= 1.0:
            continue
        if r.width > pw * 0.92 or r.height > ph * 0.45:
            continue
        fill = dr.get("fill")
        color = dr.get("color")
        dashes = str(dr.get("dashes") or "")
        if "3 2" in dashes:
            region_patches.append(fitz.Rect(r))
        elif fill == (1.0, 1.0, 1.0) and (color is None or color == (1.0, 1.0, 1.0)):
            white_patches.append(fitz.Rect(r))
    return white_patches, region_patches


def restore_pdf(
    input_path: Path,
    output_path: Path,
    redaction_map: RedactionMap,
    *,
    original_pdf_path: Path | None = None,
) -> dict[str, Any]:
    """Restore alias tokens occurrence-by-occurrence instead of as one dict value.
    When `original_pdf_path` is available in the user's server-side workspace, also
    stamp the exact original page slices (`show_pdf_page(..., clip=rect)`) so fonts,
    glyph metrics, and scanned paper backgrounds are restored losslessly."""
    _ensure_pymupdf()
    originals_by_token: dict[str, list[str]] = {}
    alias_to_token: dict[str, str] = {}
    for item in sorted(redaction_map.items, key=lambda value: (value.start, value.end)):
        if (
            item.redacted_text
            and item.original_text
            and item.redacted_text != item.original_text
        ):
            aliases = token_aliases(item.redacted_text)
            canonical = next((token for token in aliases if token.startswith("{{")), aliases[0])
            originals_by_token.setdefault(canonical, []).append(item.original_text)
            for token in aliases:
                alias_to_token[token] = canonical
    pairs = [(token, originals_by_token[canonical][0]) for token, canonical in alias_to_token.items()]
    indexes = {token: 0 for token in originals_by_token}
    restored_layout: dict[str, list[dict[str, Any]]] = {}
    applied = 0

    src_doc = None
    if original_pdf_path is not None and original_pdf_path.is_file():
        try:
            src_doc = fitz.open(original_pdf_path)
        except Exception:
            src_doc = None

    try:
        doc = fitz.open(input_path)
    except Exception as exc:
        if src_doc is not None:
            src_doc.close()
        raise ValueError("无法读取 PDF：文件已损坏或不是有效的 PDF 格式") from exc
    try:
        # Exports made before the width fix lay their tokens out a full em per glyph.
        _fix_builtin_cjk_widths(doc)
        for page_index, page in enumerate(doc):
            white_patches, region_patches = _extract_page_redaction_patches(page)
            glyphs = _page_glyphs(page)
            hits = (
                _hits_from_glyphs(glyphs, pairs)
                if glyphs
                else _find_page_hits(
                    page,
                    pairs,
                    pdf_path=input_path,
                    page_index=page.number,
                    enable_ocr=False,
                )
            )
            restored_hits: list[_Hit] = []
            for hit in hits:
                canonical = alias_to_token.get(hit.original, hit.original)
                values = originals_by_token.get(canonical) or []
                index = indexes.get(canonical, 0)
                if index < len(values):
                    replacement = values[index]
                elif len(set(values)) == 1:
                    replacement = values[0]
                else:
                    continue
                hit.token = replacement
                hit.item_id = f"{canonical}#{index}"
                indexes[canonical] = index + 1
                restored_hits.append(hit)
            src_page = (
                src_doc[page_index]
                if src_doc is not None
                and page_index < len(src_doc)
                and abs(src_doc[page_index].rect.width - page.rect.width) <= 2.0
                and abs(src_doc[page_index].rect.height - page.rect.height) <= 2.0
                else None
            )
            page_regions = [
                r
                for r in (redaction_map.regions or [])
                if r.confirmed and int(r.page or 0) == page_index + 1
            ]
            if src_page is not None and (restored_hits or region_patches or page_regions or white_patches):
                applied += _apply_lossless_page_restore(
                    page,
                    src_doc,
                    page_index,
                    restored_hits,
                    redaction_map=redaction_map,
                    white_patches=white_patches,
                    region_patches=region_patches,
                    page_regions=page_regions,
                    restored_layout=restored_layout,
                )
            elif restored_hits:
                for hit in restored_hits:
                    expanded_rects = []
                    for r in hit.rects:
                        er = fitz.Rect(r)
                        for wp in white_patches:
                            if _rects_overlap(er, wp):
                                er.y0 = min(er.y0, wp.y0)
                                er.y1 = max(er.y1, wp.y1)
                        expanded_rects.append(er)
                    hit.rects = expanded_rects
                    _record_pdf_layout(restored_layout, hit.item_id, page_index, hit.rects, page)
                applied += _apply_hits(page, restored_hits)
        _fix_builtin_cjk_widths(doc)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        doc.save(str(output_path), garbage=4, deflate=True)
    finally:
        doc.close()
        if src_doc is not None:
            src_doc.close()

    missed = [
        token
        for token, values in originals_by_token.items()
        for _index in range(indexes[token], len(values))
    ]
    return {
        "applied": applied,
        "missed": missed,
        "total": sum(len(values) for values in originals_by_token.values()),
        "restored_layout": restored_layout,
    }


def _find_page_hits(
    page: Any,
    pairs: list[tuple[str, str]],
    *,
    pdf_path: Path,
    page_index: int,
    enable_ocr: bool,
    remote_ocr_page: dict[str, Any] | None = None,
    cover_wrapped_blocks: bool = False,
    ocr_page: bool = False,
    remote_meta_present: bool = False,
) -> list[_Hit]:
    glyphs = _page_glyphs(page)
    hits = _hits_from_glyphs(glyphs, pairs) if glyphs else []
    covered = {_compact(hit.original) for hit in hits}
    if len(covered) < len(pairs):
        hits.extend(_hits_from_search(page, pairs, covered))
        covered = {_compact(hit.original) for hit in hits}
    missing = [pair for pair in pairs if _compact(pair[0]) not in covered]
    if missing and remote_ocr_page:
        hits.extend(
            _hits_from_remote_ocr(
                page,
                missing,
                remote_ocr_page,
                cover_wrapped_blocks=cover_wrapped_blocks,
            )
        )
        covered = {_compact(hit.original) for hit in hits}
        missing = [pair for pair in pairs if _compact(pair[0]) not in covered]
    # Items are document-wide, so almost every page "misses" some of them.
    # Avoid re-running full-page RapidOCR on digital text pages that do not need OCR.
    need_local_ocr = ocr_page or (
        enable_ocr
        and (
            _page_looks_scanned(page, glyphs)
            or (not remote_meta_present and bool(page.get_images()))
        )
    )
    if missing and need_local_ocr and not (remote_ocr_page and remote_ocr_page.get("chars")):
        hits.extend(_hits_from_ocr(pdf_path, page_index, missing))
    return hits


def _page_looks_scanned(page: Any, glyphs: list[_Glyph]) -> bool:
    compact = _compact("".join(glyph.text for glyph in glyphs))
    if len(compact) >= 20:
        return False
    return len(_compact(page.get_text("text") or "")) < 20


def _page_glyphs(page: Any) -> list[_Glyph]:
    glyphs: list[_Glyph] = []
    # Without TEXT_PRESERVE_IMAGES: a scanned page's image would otherwise be
    # decoded into the result on every call.
    raw = page.get_text("rawdict", flags=fitz.TEXTFLAGS_RAWDICT & ~fitz.TEXT_PRESERVE_IMAGES) or {}
    for block in raw.get("blocks", []):
        if block.get("type") != 0:
            continue
        for line in block.get("lines", []):
            for span in line.get("spans", []):
                chars = span.get("chars") or []
                if chars:
                    for char in chars:
                        text = str(char.get("c") or "")
                        bbox = char.get("bbox")
                        if text and bbox:
                            glyphs.append(_Glyph(text, fitz.Rect(bbox)))
                    continue
                text = str(span.get("text") or "")
                bbox = span.get("bbox")
                if not text or not bbox:
                    continue
                rect = fitz.Rect(bbox)
                units = list(text)
                unit_width = rect.width / max(len(units), 1)
                for index, unit in enumerate(units):
                    glyphs.append(
                        _Glyph(
                            unit,
                            fitz.Rect(
                                rect.x0 + index * unit_width,
                                rect.y0,
                                rect.x0 + (index + 1) * unit_width,
                                rect.y1,
                            ),
                        )
                    )
    return glyphs


def _hits_from_glyphs(glyphs: list[_Glyph], pairs: list[tuple[str, str]]) -> list[_Hit]:
    compact_parts: list[str] = []
    index_map: list[int] = []
    for index, glyph in enumerate(glyphs):
        if not glyph.text or glyph.text.isspace():
            continue
        compact_parts.append(glyph.text)
        index_map.append(index)
    compact = "".join(compact_parts)
    taken = [False] * len(compact)
    hits: list[_Hit] = []
    for original, token in pairs:
        needle = _compact(original)
        if not needle:
            continue
        start = 0
        while start <= len(compact) - len(needle):
            pos = compact.find(needle, start)
            if pos < 0:
                break
            end = pos + len(needle)
            if any(taken[pos:end]):
                start = pos + 1
                continue
            for index in range(pos, end):
                taken[index] = True
            selected = [glyphs[index_map[index]] for index in range(pos, end)]
            hits.append(_Hit(original, token, _merge_glyph_rects(selected)))
            start = end
    return hits


def _hits_from_search(page: Any, pairs: list[tuple[str, str]], covered: set[str]) -> list[_Hit]:
    hits: list[_Hit] = []
    used: list[Any] = []
    for original, token in pairs:
        if _compact(original) in covered:
            continue
        rects = list(page.search_for(original) or [])
        if not rects and original != _compact(original):
            rects = list(page.search_for(_compact(original)) or [])
        kept = [rect for rect in rects if not _overlaps_any(rect, used)]
        if not kept:
            continue
        used.extend(kept)
        hits.append(_Hit(original, token, kept))
    return hits


def _hits_from_ocr(pdf_path: Path, page_index: int, pairs: list[tuple[str, str]]) -> list[_Hit]:
    from .pdf_io import ocr_page_boxes

    try:
        entries = ocr_page_boxes(pdf_path, page_index)
    except Exception:
        return []
    if not entries:
        return []

    compact_parts: list[str] = []
    spans: list[tuple[int, int, dict[str, Any]]] = []
    cursor = 0
    for entry in entries:
        text = _compact(str(entry.get("text") or ""))
        if not text:
            continue
        compact_parts.append(text)
        spans.append((cursor, cursor + len(text), entry))
        cursor += len(text)
    compact = "".join(compact_parts)
    taken = [False] * len(compact)
    hits: list[_Hit] = []
    for original, token in pairs:
        needle = _compact(original)
        if not needle:
            continue
        start = 0
        while start <= len(compact) - len(needle):
            pos = compact.find(needle, start)
            if pos < 0:
                break
            end = pos + len(needle)
            if any(taken[pos:end]):
                start = pos + 1
                continue
            for index in range(pos, end):
                taken[index] = True
            hits.append(_Hit(original, token, _rects_for_ocr_span(spans, pos, end)))
            start = end
    return hits


def _hits_from_remote_ocr(
    page: Any,
    pairs: list[tuple[str, str]],
    remote_page: dict[str, Any],
    *,
    cover_wrapped_blocks: bool = False,
) -> list[_Hit]:
    try:
        remote_width = float(remote_page.get("width") or 0)
        remote_height = float(remote_page.get("height") or 0)
    except (TypeError, ValueError):
        return []
    if remote_width <= 0 or remote_height <= 0:
        return []
    scale_x = page.rect.width / remote_width
    scale_y = page.rect.height / remote_height
    char_hits = _hits_from_ocr_chars(
        page, pairs, remote_page.get("chars") or [], scale_x, scale_y
    )
    if char_hits:
        return char_hits
    hits: list[_Hit] = []
    taken_by_block: dict[int, list[tuple[int, int]]] = {}
    # One recognition line is a tight, single-axis box. Paragraph blocks are a
    # coarse fallback whose text also carries markdown, tables and LaTeX.
    boxes = remote_page.get("lines") or remote_page.get("blocks") or []
    for original, token in pairs:
        needle = _compact(original)
        if not needle:
            continue
        for block_index, block in enumerate(boxes):
            if not isinstance(block, dict):
                continue
            text = str(block.get("text") or "")
            # A single box for a multi-line/table block cannot locate a field
            # inside it. Blacking out the whole block over-covers; leaving it
            # unlocated leaks the field, so only a reversible mode may skip it.
            wrapped = "\n" in text or "\r" in text or "<table" in text.lower()
            if wrapped and not cover_wrapped_blocks:
                continue
            compact = _compact(text)
            bbox = block.get("bbox")
            if not compact or not isinstance(bbox, (list, tuple)) or len(bbox) != 4:
                continue
            try:
                x0, y0, x1, y1 = (float(value) for value in bbox)
            except (TypeError, ValueError):
                continue
            if x1 <= x0 or y1 <= y0:
                continue
            total_units = _visual_width_units(compact)
            axis = "wrapped" if wrapped else _block_text_axis(x1 - x0, y1 - y0, total_units)
            lines = (
                _block_lines(text, x1 - x0, y1 - y0)
                if axis in {"wrapped", "unknown"}
                else [compact]
            )
            start = 0
            while start <= len(compact) - len(needle):
                pos = compact.find(needle, start)
                if pos < 0:
                    break
                end = pos + len(needle)
                used = taken_by_block.setdefault(block_index, [])
                if any(left < end and pos < right for left, right in used):
                    start = pos + 1
                    continue
                if pos == 0 and end == len(compact):
                    rect = fitz.Rect(x0 * scale_x, y0 * scale_y, x1 * scale_x, y1 * scale_y)
                elif axis == "horizontal":
                    span = x1 - x0
                    rect = fitz.Rect(
                        (x0 + span * _visual_width_units(compact[:pos]) / total_units) * scale_x,
                        y0 * scale_y,
                        (x0 + span * _visual_width_units(compact[:end]) / total_units) * scale_x,
                        y1 * scale_y,
                    )
                elif axis == "vertical":
                    span = y1 - y0
                    rect = fitz.Rect(
                        x0 * scale_x,
                        (y0 + span * _visual_width_units(compact[:pos]) / total_units) * scale_y,
                        x1 * scale_x,
                        (y0 + span * _visual_width_units(compact[:end]) / total_units) * scale_y,
                    )
                elif cover_wrapped_blocks:
                    # The block holds several lines behind one box. Rebuild the
                    # line grid so the mask lands on the field, not on the whole
                    # paragraph and not as a sliver down unrelated rows.
                    rects = [
                        piece & page.rect
                        for piece in _wrapped_block_rects(
                            lines, pos, end, x0, y0, x1, y1, scale_x, scale_y
                        )
                    ]
                    if not rects:
                        break
                    used.append((pos, end))
                    hits.append(_Hit(original, token, rects))
                    start = end
                    continue
                else:
                    # A reversible export must not destroy neighbouring text.
                    # Leave the field unlocated for the caller's guard to report.
                    break
                used.append((pos, end))
                hits.append(_Hit(original, token, [rect & page.rect]))
                start = end
    return hits


def _hits_from_ocr_chars(
    page: Any,
    pairs: list[tuple[str, str]],
    chars: Iterable[Any],
    scale_x: float,
    scale_y: float,
) -> list[_Hit]:
    """Locate fields by slicing the OCR character list — no interpolation."""
    glyphs: list[_Glyph] = []
    for entry in chars or ():
        if not isinstance(entry, dict):
            continue
        text = str(entry.get("c") or "")
        bbox = entry.get("bbox")
        if not text or text.isspace():
            continue
        if not isinstance(bbox, (list, tuple)) or len(bbox) != 4:
            continue
        try:
            x0, y0, x1, y1 = (float(value) for value in bbox)
        except (TypeError, ValueError):
            continue
        if x1 <= x0 or y1 <= y0:
            continue
        rect = fitz.Rect(x0 * scale_x, y0 * scale_y, x1 * scale_x, y1 * scale_y) & page.rect
        if rect.width <= 0 or rect.height <= 0:
            continue
        glyphs.append(_Glyph(text, rect))
    return _hits_from_glyphs(glyphs, pairs) if glyphs else []


def _block_lines(text: str, width: float, height: float) -> list[str]:
    """Split one OCR block into the lines it is laid out as.

    Explicit newlines are authoritative. A block with none but a box far too
    square for a single line was wrapped by the recogniser, so estimate the
    grid from a square character cell: units ~= (width/cell) * (height/cell).
    """
    explicit = [_compact(line) for line in str(text or "").splitlines()]
    explicit = [line for line in explicit if line]
    if len(explicit) > 1:
        return explicit
    compact = _compact(text)
    units = _visual_width_units(compact)
    if not compact or width <= 0 or height <= 0:
        return [compact] if compact else []
    cell = ((width * height) / units) ** 0.5
    rows = max(1, round(height / cell)) if cell > 0 else 1
    if rows <= 1:
        return [compact]
    per_row = max(1, round(len(compact) / rows))
    return [compact[index : index + per_row] for index in range(0, len(compact), per_row)]


def _wrapped_block_rects(
    lines: list[str],
    start: int,
    end: int,
    x0: float,
    y0: float,
    x1: float,
    y1: float,
    scale_x: float,
    scale_y: float,
) -> list[Any]:
    """Box the [start, end) slice of the joined lines, one rect per line."""
    if not lines or end <= start:
        return []
    widest = max(_visual_width_units(line) for line in lines)
    if widest <= 0:
        return []
    column = (x1 - x0) / widest
    row_height = (y1 - y0) / len(lines)
    rects: list[Any] = []
    cursor = 0
    for index, line in enumerate(lines):
        line_start, line_end = cursor, cursor + len(line)
        cursor = line_end
        left = max(start, line_start)
        right = min(end, line_end)
        if right <= left:
            continue
        # _visual_width_units floors at 0.01; an empty prefix must measure zero.
        prefix = line[: left - line_start]
        head = _visual_width_units(prefix) if prefix else 0.0
        tail = _visual_width_units(line[: right - line_start])
        rects.append(
            fitz.Rect(
                (x0 + column * head) * scale_x,
                (y0 + row_height * index) * scale_y,
                (x0 + column * tail) * scale_x,
                (y0 + row_height * (index + 1)) * scale_y,
            )
        )
    return rects


def _block_text_axis(width: float, height: float, units: float) -> str:
    """Which way does one line of `units` characters run inside this box?

    A single line is about `units` characters long and one character thick, so
    its long side is roughly `units` times its short side. A box far squarer
    than that holds wrapped text, and no proportional slice of it is meaningful.
    """
    if width <= 0 or height <= 0:
        return "unknown"
    if units <= 1.01:
        return "horizontal" if width >= height else "vertical"
    slack = 0.5
    if width / height >= units * slack:
        return "horizontal"
    if height / width >= units * slack:
        return "vertical"
    return "unknown"


def _visual_width_units(text: str) -> float:
    return max(
        sum(1.0 if ord(char) > 127 else 0.55 for char in str(text or "")),
        0.01,
    )


def _rects_for_ocr_span(spans: list[tuple[int, int, dict[str, Any]]], start: int, end: int) -> list[Any]:
    rects: list[Any] = []
    for span_start, span_end, entry in spans:
        if span_end <= start or span_start >= end:
            continue
        line_x0 = float(entry["x_min"])
        line_x1 = float(entry["x_max"])
        width = max(line_x1 - line_x0, 1.0)
        length = max(span_end - span_start, 1)
        left = max(start, span_start)
        right = min(end, span_end)
        # OCR recognises characters, not their advances: dropped spaces and
        # mixed half/full-width glyphs make a character index line up with the
        # line box only approximately. Widen so the mask over-covers rather
        # than leaking the tail of a name, and stay inside the OCR line.
        slack = width / length * _OCR_SPAN_SLACK_CHARS
        x0 = max(line_x0, line_x0 + width * (left - span_start) / length - slack)
        x1 = min(line_x1, line_x0 + width * (right - span_start) / length + slack)
        rects.append(fitz.Rect(x0, float(entry["y_min"]), x1, float(entry["y_max"])))
    return rects


def _merge_glyph_rects(glyphs: list[_Glyph]) -> list[Any]:
    if not glyphs:
        return []
    lines: list[Any] = []
    for glyph in glyphs:
        rect = glyph.rect
        center = (rect.y0 + rect.y1) / 2
        line = next(
            (
                item
                for item in lines
                if abs((item.y0 + item.y1) / 2 - center) <= max(3.0, rect.height * 0.7)
            ),
            None,
        )
        if line is None:
            lines.append(fitz.Rect(rect))
            continue
        line.x0 = min(line.x0, rect.x0)
        line.y0 = min(line.y0, rect.y0)
        line.x1 = max(line.x1, rect.x1)
        line.y1 = max(line.y1, rect.y1)
    return lines


def _overlaps_any(rect: Any, used: list[Any]) -> bool:
    return any(_rects_overlap(rect, other) for other in used)


def _rects_overlap(left: Any, right: Any) -> bool:
    return not (
        left.x1 <= right.x0 or right.x1 <= left.x0 or left.y1 <= right.y0 or right.y1 <= left.y0
    )


def _deoverlap_write_boxes(painted: list[tuple[Any, str]]) -> list[tuple[Any, str]]:
    if len(painted) <= 1:
        return painted
    boxes = [fitz.Rect(rect) for rect, _token in painted]
    tokens = [token for _rect, token in painted]
    drop: set[int] = set()
    n = len(boxes)
    for i in range(n):
        if i in drop:
            continue
        for j in range(i + 1, n):
            if j in drop:
                continue
            a, b = boxes[i], boxes[j]
            if not _rects_overlap(a, b):
                continue
            ov_x = min(a.x1, b.x1) - max(a.x0, b.x0)
            ov_y = min(a.y1, b.y1) - max(a.y0, b.y0)
            if ov_x <= 0 or ov_y <= 0:
                continue
            inter = ov_x * ov_y
            area_a = max(a.width * a.height, 0.1)
            area_b = max(b.width * b.height, 0.1)
            # If one write box is mostly inside another write box (>68% overlap),
            # drop the smaller inner write box if it shares the same token or is a nested sub-span
            if tokens[i] == tokens[j] and inter / min(area_a, area_b) >= 0.55:
                if area_a >= area_b:
                    drop.add(j)
                else:
                    drop.add(i)
                    break
                continue
            min_w = max(min(a.width, b.width), 0.1)
            min_h = max(min(a.height, b.height), 0.1)
            if ov_y / min_h >= 0.45 and 0 < ov_x < min_w * 0.65:
                if a.x0 < b.x0:
                    mid = (a.x1 + b.x0) / 2.0
                    if mid - a.x0 >= 3.5 and b.x1 - mid >= 3.5:
                        a.x1 = mid - 0.25
                        b.x0 = mid + 0.25
                elif b.x0 < a.x0:
                    mid = (b.x1 + a.x0) / 2.0
                    if mid - b.x0 >= 3.5 and a.x1 - mid >= 3.5:
                        b.x1 = mid - 0.25
                        a.x0 = mid + 0.25
            elif ov_x / min_w >= 0.25 and 0 < ov_y < min_h * 0.65:
                if a.y0 < b.y0:
                    mid = (a.y1 + b.y0) / 2.0
                    if mid - a.y0 >= 3.5 and b.y1 - mid >= 3.5:
                        a.y1 = mid - 0.2
                        b.y0 = mid + 0.2
                elif b.y0 < a.y0:
                    mid = (b.y1 + a.y0) / 2.0
                    if mid - b.y0 >= 3.5 and a.y1 - mid >= 3.5:
                        b.y1 = mid - 0.2
                        a.y0 = mid + 0.2
    return [(boxes[idx], tokens[idx]) for idx in range(n) if idx not in drop]


def _apply_lossless_page_restore(
    page: Any,
    src_doc: Any,
    page_index: int,
    hits: list[_Hit],
    *,
    redaction_map: RedactionMap | None = None,
    white_patches: list[Any] | None = None,
    region_patches: list[Any] | None = None,
    page_regions: list[RegionItem] | None = None,
    restored_layout: dict[str, list[dict[str, Any]]] | None = None,
) -> int:
    layout = (redaction_map.pdf_layout or {}) if redaction_map is not None else {}
    pw, ph = float(page.rect.width), float(page.rect.height)
    layout_rects: list[Any] = []
    if isinstance(layout, dict) and pw > 0 and ph > 0:
        for entries in layout.values():
            if not isinstance(entries, list):
                continue
            for entry in entries:
                if not isinstance(entry, dict) or int(entry.get("page") or 0) != page_index + 1:
                    continue
                bbox = entry.get("bbox")
                if not isinstance(bbox, (list, tuple)) or len(bbox) != 4:
                    continue
                try:
                    x0, y0, x1, y1 = (float(v) for v in bbox)
                except (TypeError, ValueError):
                    continue
                if entry.get("coordinate_space", "normalized") == "normalized":
                    r = fitz.Rect(
                        page.rect.x0 + x0 * pw,
                        page.rect.y0 + y0 * ph,
                        page.rect.x0 + x1 * pw,
                        page.rect.y0 + y1 * ph,
                    )
                    if getattr(page, "rotation", 0):
                        r = r * page.derotation_matrix
                else:
                    r = fitz.Rect(x0, y0, x1, y1)
                if r.width > 0.5 and r.height > 0.5:
                    layout_rects.append(_pad_rect(r, page))

    w_patches = list(white_patches or [])
    r_patches = list(region_patches or [])
    for reg in page_regions or []:
        try:
            r_patches.append(_region_rect(reg, page))
        except Exception:
            pass

    clips: list[tuple[Any, Any, str, str]] = []
    for hit in hits:
        for rect in hit.rects:
            padded = _pad_rect(rect, page)
            page.add_redact_annot(padded, fill=(1, 1, 1))
        if hit.rects:
            write_box = _line_write_box(hit.rects, page)
            union_rect = fitz.Rect(hit.rects[0])
            for r in hit.rects[1:]:
                union_rect |= fitz.Rect(r)
            stamp_rect = _pad_rect(union_rect, page)
            for wp in w_patches:
                if _rects_overlap(stamp_rect, wp):
                    padded_wp = _pad_rect(wp, page)
                    stamp_rect |= padded_wp
            for lr in layout_rects:
                if _rects_overlap(stamp_rect, lr):
                    stamp_rect |= lr
            page.add_redact_annot(stamp_rect, fill=(1, 1, 1))
            clips.append((stamp_rect, write_box, hit.token, hit.item_id))

    extra_patches: list[Any] = []
    for patch in [*w_patches, *r_patches]:
        padded_patch = _pad_rect(patch, page)
        page.add_redact_annot(padded_patch, fill=(1, 1, 1))
        if not any(_rects_overlap(padded_patch, sr) for sr, _, _, _ in clips) and not any(
            _rects_overlap(padded_patch, ep) for ep in extra_patches
        ):
            extra_patches.append(padded_patch)

    image_mode = getattr(fitz, "PDF_REDACT_IMAGE_PIXELS", 2)
    try:
        page.apply_redactions(images=image_mode)
    except TypeError:  # pragma: no cover
        page.apply_redactions()

    for ep in extra_patches:
        try:
            page.show_pdf_page(ep, src_doc, page_index, clip=ep, overlay=True)
        except Exception:
            pass

    stamped_rects: list[Any] = []
    for stamp_rect, write_box, token, item_id in clips:
        if restored_layout is not None and item_id:
            _record_pdf_layout(restored_layout, item_id, page_index, [stamp_rect], page)
        try:
            if not any(_rects_overlap(stamp_rect, prev) for prev in stamped_rects):
                page.show_pdf_page(stamp_rect, src_doc, page_index, clip=stamp_rect, overlay=True)
                stamped_rects.append(stamp_rect)
            extracted_in_clip = _compact(page.get_text("text", clip=stamp_rect) or "")
            src_in_clip = _compact(src_doc[page_index].get_text("text", clip=stamp_rect) or "")
            if _compact(token) not in extracted_in_clip and not src_in_clip:
                fontsize = _fit_fontsize(stamp_rect, token)
                font = fitz.Font("china-ss")
                text_width = (font.text_length(token, fontsize=1) or 1.0) * fontsize
                x = stamp_rect.x0 + max(0.4, (stamp_rect.width - text_width) / 2.0)
                page.insert_text(
                    (
                        x,
                        min(
                            stamp_rect.y1 - 0.2,
                            stamp_rect.y0 + (stamp_rect.height + fontsize * 0.72) / 2.0,
                        ),
                    ),
                    token,
                    fontname="china-ss",
                    fontsize=fontsize,
                    render_mode=3,
                    overlay=True,
                )
        except Exception:
            _write_token(page, stamp_rect, token)
    return len(hits)


def _apply_hits(
    page: Any,
    hits: list[_Hit],
    *,
    regions: list[RegionItem] | None = None,
    mode: str = "placeholder",
) -> int:
    painted: list[tuple[Any, str]] = []
    region_placeholders: list[tuple[Any, RegionItem]] = []
    fill = (0, 0, 0) if mode == "black_box" else (1, 1, 1)
    for hit in hits:
        for rect in hit.rects:
            page.add_redact_annot(_pad_rect(rect, page), fill=fill)
        if hit.rects and mode != "black_box" and hit.token:
            token = _asterisk_mask(hit.original) if mode == "asterisk" else hit.token
            painted.append((_line_write_box(hit.rects, page), token))
    for region in regions or []:
        r_rect = _region_rect(region, page)
        page.add_redact_annot(r_rect, fill=fill)
        if mode != "black_box":
            region_placeholders.append((r_rect, region))
    image_mode = getattr(fitz, "PDF_REDACT_IMAGE_PIXELS", 2)
    try:
        page.apply_redactions(images=image_mode)
    except TypeError:  # pragma: no cover - older PyMuPDF
        page.apply_redactions()
    painted = _deoverlap_write_boxes(painted)
    text_rects = [rect for rect, _token in painted]
    for r_rect, region in region_placeholders:
        _write_region_placeholder(page, r_rect, region, mode=mode, text_rects=text_rects)
    for rect, token in painted:
        if region_placeholders and any(_rects_overlap(rect, r_rect) for r_rect, _ in region_placeholders):
            page.draw_rect(rect, color=None, fill=(1.0, 1.0, 1.0), overlay=True)
        _write_token(page, rect, token)
    return len(hits) + len(regions or [])


def _region_placeholder_label(region: RegionItem, mode: str) -> str:
    if mode == "asterisk":
        return "******"
    raw = str(region.recognized_text or "").strip()
    if region.source == "manual-region":
        core = "不明文字" if raw == "不明文字" else "人工框选"
    else:
        core = raw or ("印章" if region.entity_type == "SEAL" else "页面区域")
    return f"[{core}]"


def _write_region_placeholder(
    page: Any,
    rect: Any,
    region: RegionItem,
    *,
    mode: str,
    text_rects: list[Any] | None = None,
) -> None:
    inset = fitz.Rect(
        rect.x0 + 0.6,
        rect.y0 + 0.6,
        max(rect.x0 + 1.2, rect.x1 - 0.6),
        max(rect.y0 + 1.2, rect.y1 - 0.6),
    )
    page.draw_rect(
        inset,
        color=(0.58, 0.64, 0.72),
        fill=(0.97, 0.98, 0.99),
        width=0.75,
        dashes="[3 2] 0",
        overlay=True,
    )
    label = _region_placeholder_label(region, mode)
    upright = rect.height <= rect.width * 1.8
    label_box = fitz.Rect(
        0,
        0,
        max(4.0, rect.width * (0.80 if upright else 0.28)),
        max(4.0, rect.height * (0.28 if upright else 0.80)),
    )
    font = fitz.Font("china-ss")
    fontsize = _fit_fontsize(label_box, label, max_size=28.0, height_ratio=0.84)
    text_width = (font.text_length(label, fontsize=1) or 1.0) * fontsize
    center_band = fitz.Rect(
        rect.x0 + rect.width * 0.05,
        rect.y0 + rect.height * 0.15,
        rect.x0 + rect.width * 0.95,
        rect.y0 + rect.height * 0.85,
    )
    center_overlapped = any(_rects_overlap(center_band, other) for other in (text_rects or []))
    if center_overlapped:
        x = max(rect.x0 + 2.0, rect.x1 - text_width - 4.0)
        y = min(rect.y1 - 2.0, rect.y0 + fontsize + 3.0)
    else:
        x = rect.x0 + max(2.0, (rect.width - text_width) / 2.0)
        y = rect.y0 + (rect.height + fontsize * 0.72) / 2.0
    page.insert_text(
        (x, min(rect.y1 - 2.0, y)),
        label,
        fontname="china-ss",
        fontsize=fontsize,
        color=(0.35, 0.41, 0.49),
        overlay=True,
    )


def _asterisk_mask(original: str) -> str:
    from ...domain.redaction_mode import mask_text

    return mask_text(original, "asterisk")


def _unrotated_bounds(page_or_rect: Any) -> Any:
    if hasattr(page_or_rect, "cropbox") and hasattr(page_or_rect, "rect"):
        cb = page_or_rect.cropbox
        if cb and cb.width > 0 and cb.height > 0:
            return cb
        return page_or_rect.rect
    return page_or_rect


def _region_rect(region: RegionItem, page_or_rect: Any) -> Any:
    vis_rect = getattr(page_or_rect, "rect", page_or_rect)
    unrot_bounds = _unrotated_bounds(page_or_rect)
    derot = getattr(page_or_rect, "derotation_matrix", None)
    rot = getattr(page_or_rect, "rotation", 0)
    x0, y0, x1, y1 = region.bbox
    if region.coordinate_space == "normalized":
        if not all(0 <= value <= 1 for value in (x0, y0, x1, y1)):
            raise ValueError("归一化页面区域坐标必须在 0 到 1 之间")
        rect = fitz.Rect(
            vis_rect.x0 + x0 * vis_rect.width,
            vis_rect.y0 + y0 * vis_rect.height,
            vis_rect.x0 + x1 * vis_rect.width,
            vis_rect.y0 + y1 * vis_rect.height,
        )
        if rot and derot is not None:
            rect = rect * derot
    elif region.coordinate_space == "pdf_points":
        if region.page_width and abs(region.page_width - vis_rect.width) > 1 and abs(region.page_width - unrot_bounds.width) > 1:
            raise ValueError("页面区域宽度与当前 PDF 不一致")
        if region.page_height and abs(region.page_height - vis_rect.height) > 1 and abs(region.page_height - unrot_bounds.height) > 1:
            raise ValueError("页面区域高度与当前 PDF 不一致")
        rect = fitz.Rect(
            vis_rect.x0 + x0,
            vis_rect.y0 + y0,
            vis_rect.x0 + x1,
            vis_rect.y0 + y1,
        )
    else:
        raise ValueError("不支持的页面区域坐标系")
    clipped = rect & unrot_bounds
    if clipped.width < 1 or clipped.height < 1:
        raise ValueError("页面区域为空或超出页面")
    return clipped


def _line_write_box(rects: list[Any], page_or_rect: Any) -> Any:
    # A field wrapped over lines gets its token on the widest line, not the first
    # fragment, which is often a sliver at the end of a line.
    lines: list[Any] = []
    for rect in rects:
        center = (rect.y0 + rect.y1) / 2
        for index, line in enumerate(lines):
            if abs((line.y0 + line.y1) / 2 - center) <= max(3.0, line.height * 0.7):
                lines[index] = line | rect
                break
        else:
            lines.append(fitz.Rect(rect))
    return _pad_rect(max(lines, key=lambda line: line.width), page_or_rect)


def _ocr_margin(rect: Any, page_or_rect: Any) -> Any:
    """OCR boxes hug the ink and may be a pixel or two off; widen them so the
    whole glyph stays under the mask."""
    bounds = _unrotated_bounds(page_or_rect)
    pad_x = rect.height * 0.1
    pad_y = rect.height * 0.15
    return fitz.Rect(rect.x0 - pad_x, rect.y0 - pad_y, rect.x1 + pad_x, rect.y1 + pad_y) & bounds


def _pad_rect(rect: Any, page_or_rect: Any) -> Any:
    bounds = _unrotated_bounds(page_or_rect)
    pad_x = min(0.8, max(0.2, rect.width * 0.02))
    pad_y = min(0.6, max(0.15, rect.height * 0.08))
    padded = fitz.Rect(rect.x0 - pad_x, rect.y0 - pad_y, rect.x1 + pad_x, rect.y1 + pad_y)
    return padded & bounds


# PyMuPDF writes its built-in simplified-Chinese fonts (china-ss -> /Song,
# china-s -> /Heiti) without embedding them and without a /W array, so every
# reader, MuPDF included, lays each glyph out a full em wide. _fit_fontsize
# measured the Latin glyphs at about half that, so tokens spilled over the next
# words. Giving those fonts the advances they were fitted with fixes both.
_BUILTIN_CJK_BASEFONTS = {"/Song", "/Heiti"}
_builtin_cjk_widths_cache: str | None = None


def _builtin_cjk_widths() -> str:
    global _builtin_cjk_widths_cache
    if _builtin_cjk_widths_cache is None:
        font = fitz.Font("china-ss")
        # UniGB-UTF16-H maps U+0020..U+007E to CIDs 1..95; CJK stays at the default 1000.
        advances = " ".join(str(round(font.text_length(chr(code), fontsize=1) * 1000)) for code in range(0x20, 0x7F))
        _builtin_cjk_widths_cache = f"[1 [{advances}]]"
    return _builtin_cjk_widths_cache


def _fix_builtin_cjk_widths(doc: Any) -> None:
    seen: set[int] = set()
    for page in doc:
        for font in page.get_fonts(full=True):
            xref, encoding = font[0], font[5]
            if xref in seen or encoding != "UniGB-UTF16-H":
                continue
            seen.add(xref)
            kind, value = doc.xref_get_key(xref, "DescendantFonts")
            match = re.search(r"(\d+) 0 R", value or "") if kind in {"array", "xref"} else None
            if not match:
                continue
            descendant = int(match.group(1))
            if (
                doc.xref_get_key(descendant, "Subtype")[1] != "/CIDFontType0"
                or doc.xref_get_key(descendant, "BaseFont")[1] not in _BUILTIN_CJK_BASEFONTS
                or doc.xref_get_key(descendant, "W")[0] != "null"
            ):
                continue
            kind, value = doc.xref_get_key(descendant, "FontDescriptor")
            descriptor = re.search(r"(\d+) 0 R", value or "") if kind == "xref" else None
            if descriptor and any(
                doc.xref_get_key(int(descriptor.group(1)), key)[0] != "null"
                for key in ("FontFile", "FontFile2", "FontFile3")
            ):
                continue
            doc.xref_set_key(descendant, "W", _builtin_cjk_widths())


def _token_width(token: str, fontsize: float) -> float:
    return fontsize * sum(1.0 if ord(char) > 127 else 0.55 for char in token)


def _fit_fontsize(
    rect: Any,
    token: str,
    *,
    max_size: float = 28.0,
    height_ratio: float = 0.72,
) -> float:
    font = fitz.Font("china-ss")
    avail_w = max(0.0, rect.width - max(1.0, rect.width * 0.06) * 2.0)
    avail_h = max(0.0, rect.height - max(1.0, rect.height * 0.04) * 2.0)
    if not token or avail_w <= 0.0 or avail_h <= 0.0:
        return 1.0
    unit_width = font.text_length(token, fontsize=1) or 1.0
    floor_cap = max(1.0, min(8.0, avail_h))
    max_cap = max(
        floor_cap,
        min(max(floor_cap, min(max_size, avail_h)), rect.height * height_ratio),
    )
    low, high, best = 1, max(1, int(max_cap)), 0
    while low <= high:
        mid = low + (high - low) // 2
        if unit_width * mid <= avail_w:
            best = mid
            low = mid + 1
        else:
            high = mid - 1
    if best > 0:
        return round(float(best), 1)
    return round(max(0.5, min(avail_w / unit_width, avail_h)), 1)


def _write_token(page: Any, rect: Any, token: str) -> None:
    # Never expand the white patch into neighbouring, non-sensitive content.
    # Vertically and horizontally center the placeholder inside its box so
    # tall calligraphy/multi-line boxes do not collide with adjacent lines.
    font = fitz.Font("china-ss")
    unit_width = font.text_length(token, fontsize=1) or 1.0
    fontsize = _fit_fontsize(rect, token)
    text_width = unit_width * fontsize
    x = rect.x0 + max(0.4, (rect.width - text_width) / 2.0)
    baseline_y = rect.y0 + (rect.height + fontsize * 0.72) / 2.0
    y = max(rect.y0 + fontsize * 0.82, min(rect.y1 - 0.2, baseline_y))
    page.insert_text(
        (x, y),
        token,
        fontname="china-ss",
        fontsize=fontsize,
        color=(0, 0, 0),
        overlay=True,
    )
