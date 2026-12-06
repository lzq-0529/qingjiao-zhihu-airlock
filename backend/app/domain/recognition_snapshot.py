from __future__ import annotations

from copy import deepcopy
import hashlib
import json
import os
from typing import Any

from sqlalchemy.orm import Session

from ..recognition.rules.field_subtypes import excluded_subtypes, item_excluded
from .models import RedactionMap
from .review_state import reconcile, source_digest
from .span_contract import validate_map
from .redaction_mode import normalize_mode, render_text


SNAPSHOT_VERSION = 2
# Bump when deterministic detectors (legal_fields, high_confidence, …) change so
# cached recognition snapshots refuse reproject and the UI falls back to a fresh
# recognize. Keep in sync with rule behavior, not with OCR/NER model ids.
DETECTOR_RULES_VERSION = "2026-10-10-format-rules-holdout4"


def build_snapshot(
    *,
    source_text: str,
    detected_map: dict[str, Any],
    reviewed_map: dict[str, Any],
    hints: list[dict[str, Any]],
    entity_types: list[str],
    extra_rule_ids: list[str],
    enable_raner: bool,
    enable_ocr: bool,
    recognizers: dict[str, Any] | None = None,
    pdf_meta: dict[str, Any] | None = None,
    config_signature: str = "",
) -> dict[str, Any]:
    candidates = deepcopy(detected_map)
    candidates["source_digest"] = source_digest(source_text)
    return {
        "version": SNAPSHOT_VERSION,
        "source_digest": source_digest(source_text),
        "source_binary_digest": reviewed_map.get("source_binary_digest")
        or detected_map.get("source_binary_digest"),
        "entity_types": list(dict.fromkeys(entity_types)),
        "extra_rule_ids": list(dict.fromkeys(extra_rule_ids)),
        "enable_raner": bool(enable_raner),
        "enable_ocr": bool(enable_ocr),
        "candidates": candidates,
        "review": deepcopy(reviewed_map),
        "hints": deepcopy(hints),
        "recognizers": deepcopy(recognizers or {}),
        "pdf_meta": deepcopy(pdf_meta or {}),
        "config_signature": config_signature,
    }


def incompatibility_reason(
    snapshot: dict[str, Any] | None,
    *,
    source_text: str,
    entity_types: list[str],
    extra_rule_ids: list[str],
    enable_raner: bool,
    enable_ocr: bool,
    config_signature: str = "",
) -> str | None:
    if not isinstance(snapshot, dict) or snapshot.get("version") != SNAPSHOT_VERSION:
        return "当前文件还没有完整识别快照，请重新识别一次。"
    if snapshot.get("source_digest") != source_digest(source_text):
        return "原文已发生变化，请重新识别后再应用脱敏字段。"
    if "`" in source_text:
        return "当前文本含旧版格式标记，请重新识别一次。"
    from ..recognition.rules.field_subtypes import is_subtype_token

    # Switching a subtype off or toggling deterministic custom fields never needs a new recognition.
    requested_types = {
        t
        for t in entity_types
        if not is_subtype_token(t) and not str(t).startswith("CUSTOM_")
    }
    if not requested_types <= set(snapshot.get("entity_types") or []):
        return "当前快照不包含新选择的脱敏字段，请重新识别一次。"
    if not set(extra_rule_ids) <= set(snapshot.get("extra_rule_ids") or []):
        return "当前快照不包含新选择的格式规则，请重新识别一次。"
    if bool(snapshot.get("enable_raner")) != bool(enable_raner):
        return "增强识别设置已变化，请重新识别一次。"
    if bool(snapshot.get("enable_ocr")) != bool(enable_ocr):
        return "扫描件解析设置已变化，请重新识别一次。"
    if snapshot.get("config_signature") != config_signature:
        return "白名单、自定义类型或识别引擎配置已变化，请重新识别一次。"
    return None


def current_config_signature(db: Session, user_id: str) -> str:
    from ..recognition.ner.ernie_ner import model_dir
    from ..ocr.parse_settings import load_settings
    from ..recognition.ner.pipeline import GLiNER25Recognizer, ModelScopeRaNERRecognizer
    from .redaction_config import load_whitelist

    parse = load_settings()
    payload = {
        "whitelist": sorted(load_whitelist(db, user_id)),
        "ocr_engine": parse.engine,
        "ner_engine": parse.ner_engine,
        "ernie_model": str(model_dir()),
        "raner_model": str(
            os.environ.get("SZZZ_RANER_MODEL")
            or ModelScopeRaNERRecognizer.model_id
        ),
        "gliner_model": GLiNER25Recognizer.model_id,
        "mineru_base_url": parse.mineru_base_url,
        "mineru_model": parse.mineru_model,
        "paddleocr_base_url": parse.paddleocr_base_url,
        "paddleocr_model": parse.paddleocr_model,
    }
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _is_auto_signature(region: dict[str, Any]) -> bool:
    return region.get("entity_type") == "SEAL" and (
        str(region.get("source") or "") == "seal-signature-candidate"
        or str(region.get("recognized_text") or "") == "手写签名"
    )


def _is_auto_qrcode(region: dict[str, Any]) -> bool:
    return region.get("entity_type") == "SEAL" and (
        str(region.get("source") or "") == "seal-qrcode-candidate"
        or str(region.get("recognized_text") or "") == "二维码"
    )


def _is_auto_logo(region: dict[str, Any]) -> bool:
    return region.get("entity_type") == "SEAL" and (
        str(region.get("source") or "") == "seal-logo-candidate"
        or str(region.get("recognized_text") or "") in ("Logo/图形", "企业Logo")
    )


def _is_auto_stamp(region: dict[str, Any]) -> bool:
    return (
        region.get("entity_type") == "SEAL"
        and str(region.get("source") or "").startswith("seal-")
        and not _is_auto_signature(region)
        and not _is_auto_qrcode(region)
        and not _is_auto_logo(region)
    )


def _bbox_area(bbox: Any) -> float:
    if not isinstance(bbox, (list, tuple)) or len(bbox) != 4:
        return 0.0
    return max(0.0, float(bbox[2]) - float(bbox[0])) * max(0.0, float(bbox[3]) - float(bbox[1]))


def _is_covered_by_larger_stamp(region: dict[str, Any], stamps: list[dict[str, Any]]) -> bool:
    rb = region.get("bbox")
    if not isinstance(rb, (list, tuple)) or len(rb) != 4:
        return False
    rx0, ry0, rx1, ry1 = (float(v) for v in rb)
    r_area = max((rx1 - rx0) * (ry1 - ry0), 1e-6)
    page = region.get("page", 1)
    for other in stamps:
        if other is region or other.get("page", 1) != page:
            continue
        ob = other.get("bbox")
        if not isinstance(ob, (list, tuple)) or len(ob) != 4:
            continue
        ox0, oy0, ox1, oy1 = (float(v) for v in ob)
        o_area = (ox1 - ox0) * (oy1 - oy0)
        if o_area <= r_area * 1.05:
            continue
        ix0, iy0 = max(rx0, ox0), max(ry0, oy0)
        ix1, iy1 = min(rx1, ox1), min(ry1, oy1)
        if ix1 > ix0 and iy1 > iy0 and ((ix1 - ix0) * (iy1 - iy0)) / r_area >= 0.60:
            return True
    return False


def _filter_auto_regions(
    regions: list[dict[str, Any]],
    seal_region_enabled: bool | None,
    signature_region_enabled: bool | None,
    qrcode_region_enabled: bool | None = None,
    logo_region_enabled: bool | None = None,
) -> list[dict[str, Any]]:
    filtered = [
        region
        for region in regions
        if not (seal_region_enabled is False and _is_auto_stamp(region))
        and not (signature_region_enabled is False and _is_auto_signature(region))
        and not (qrcode_region_enabled is False and _is_auto_qrcode(region))
        and not (logo_region_enabled is False and _is_auto_logo(region))
    ]
    stamps = [r for r in filtered if _is_auto_stamp(r)]
    if len(stamps) <= 1:
        return filtered
    return [
        r for r in filtered if not (_is_auto_stamp(r) and _is_covered_by_larger_stamp(r, stamps))
    ]


def project_snapshot(
    snapshot: dict[str, Any],
    *,
    source_text: str,
    current_map: dict[str, Any] | None,
    entity_types: list[str],
    extra_rule_ids: list[str],
    redaction_mode: str = "placeholder",
    seal_region_enabled: bool | None = None,
    signature_region_enabled: bool | None = None,
    qrcode_region_enabled: bool | None = None,
    logo_region_enabled: bool | None = None,
    reset_review: bool = False,
) -> tuple[str, dict[str, Any], dict[str, Any]]:
    selected_types = set(entity_types)
    selected_rules = set(extra_rule_ids)
    excluded = excluded_subtypes(entity_types)
    candidates = deepcopy(snapshot.get("candidates") or {})
    # Cheap rule detectors can improve after the snapshot was captured (e.g.
    # book-title marks wrapping across OCR lines). Merge fresh hits so
    # 「重新脱敏」 picks them up without a full OCR/NER re-run.
    candidates = _merge_deterministic_detections(source_text, candidates, selected_types)
    stored_review = snapshot.get("review") if isinstance(snapshot.get("review"), dict) else {}
    if reset_review:
        auto_regions = [
            {**deepcopy(region), "confirmed": True, "redaction_disabled": False}
            # Reset must not retain moved/resized automatic boxes from review.
            # Only the recognizer's original geometry may seed a clean result.
            for region in (candidates.get("regions") or [])
            if isinstance(region, dict)
            and (
                _is_auto_stamp(region)
                or _is_auto_signature(region)
                or _is_auto_qrcode(region)
                or _is_auto_logo(region)
            )
        ]
        overlay = {
            "items": [],
            "exclusions": [],
            "regions": auto_regions,
            "region_exclusions": [],
            "source_digest": (current_map or {}).get("source_digest")
            or stored_review.get("source_digest"),
            "source_binary_digest": (current_map or {}).get("source_binary_digest")
            or stored_review.get("source_binary_digest"),
            "redaction_mode": _backend_pdf_mode(redaction_mode),
            "locked_types": [],
            "review_revision": max(
                _revision(stored_review),
                _revision(current_map or {}),
            )
            + 1,
        }
    else:
        overlay = _combined_review_overlay(stored_review, current_map or {})
    full_review = reconcile(source_text, candidates, overlay)

    projected = {
        **full_review,
        "items": [
            item
            for item in full_review.get("items") or []
            if _selected(item, selected_types, selected_rules, excluded)
        ],
        "exclusions": [
            item
            for item in full_review.get("exclusions") or []
            if _selected(item, selected_types, selected_rules, excluded)
        ],
        "locked_types": [
            entity_type
            for entity_type in full_review.get("locked_types") or []
            if entity_type in selected_types
        ],
        "redaction_mode": _backend_pdf_mode(redaction_mode),
    }
    if (
        seal_region_enabled is False
        or signature_region_enabled is False
        or qrcode_region_enabled is False
        or logo_region_enabled is False
    ):
        projected["regions"] = _filter_auto_regions(
            projected.get("regions") or [],
            seal_region_enabled,
            signature_region_enabled,
            qrcode_region_enabled,
            logo_region_enabled,
        )
    parsed = RedactionMap.from_dict(projected)
    projected = parsed.to_dict()
    redacted_text = _replace_items(source_text, projected["items"], projected["redaction_mode"])
    updated_snapshot = {
        **deepcopy(snapshot),
        "candidates": candidates,
        "review": full_review,
    }
    return redacted_text, projected, updated_snapshot


def _merge_deterministic_detections(
    source_text: str,
    candidates: dict[str, Any],
    selected_types: set[str],
) -> dict[str, Any]:
    """Augment snapshot candidates with fresh blacklist, format, legal, and high-confidence regex hits."""
    if not source_text:
        return candidates
    from ..recognition.rules.format_rules import detect_format_fields
    from ..recognition.rules.high_confidence_fields import detect_high_confidence_fields
    from ..recognition.rules.legal_fields import detect_legal_fields
    from .lexicon import get_lexicon
    from .redaction_config import (
        custom_type_label,
        detect_blacklist_entities,
        detect_custom_entities,
        is_blacklisted,
        is_custom_example_active,
    )

    blacklist_hits = detect_blacklist_entities(source_text)
    custom_hits = [
        item
        for item in detect_custom_entities(source_text, None)
        if item.source == "custom-example"
    ]
    rule_hits = (
        [
            item
            for item in (
                *detect_format_fields(source_text),
                *detect_legal_fields(source_text),
                *detect_high_confidence_fields(source_text),
            )
            if item.entity_type in selected_types
        ]
        if selected_types
        else []
    )
    raw_items = [deepcopy(item) for item in candidates.get("items") or [] if isinstance(item, dict)]
    items: list[dict[str, Any]] = []
    removed_stale = False
    for item in raw_items:
        src = str(item.get("source") or "")
        val = str(item.get("original_text") or "")
        etype = str(item.get("entity_type") or "")
        if src == "custom-example" and not is_custom_example_active(val, etype):
            removed_stale = True
            continue
        if src == "blacklist" and not is_blacklisted(val, etype or None):
            removed_stale = True
            continue
        if etype.startswith("CUSTOM_"):
            latest_label = custom_type_label(etype)
            if latest_label and item.get("field_name") != latest_label:
                item["field_name"] = latest_label
                removed_stale = True
        items.append(item)

    fresh = [*blacklist_hits, *custom_hits, *rule_hits]
    if not fresh:
        if not removed_stale:
            return candidates
        merged = deepcopy(candidates)
        merged["items"] = items
        return merged

    from bisect import bisect_left

    lexicon = get_lexicon()
    added = removed_stale
    items = [item for item in items if _has_span(item)]
    items.sort(key=lambda item: (int(item["start"]), int(item["end"])))
    item_starts = [int(item["start"]) for item in items]
    item_ends = [int(item["end"]) for item in items]
    black_exclusions = sorted(
        (int(exc["start"]), int(exc["end"]))
        for exc in (candidates.get("exclusions") or [])
        if isinstance(exc, dict) and exc.get("source") == "blacklist" and _has_span(exc)
    )
    black_starts = [s for s, _ in black_exclusions]
    black_ends = [e for _, e in black_exclusions]

    def _overlaps_sorted(starts: list[int], ends: list[int], s: int, e: int) -> bool:
        if not starts:
            return False
        idx = bisect_left(ends, s + 1)
        return idx < len(starts) and starts[idx] < e

    def _rebuild_item_index() -> None:
        nonlocal item_starts, item_ends
        items.sort(key=lambda item: (int(item["start"]), int(item["end"])))
        item_starts = [int(item["start"]) for item in items]
        item_ends = [int(item["end"]) for item in items]

    # Blacklist items first, then longer legal titles so nested org fragments can be displaced.
    for entity in sorted(
        fresh,
        key=lambda item: (
            0 if item.source == "blacklist" else 1,
            item.start,
            -(item.end - item.start),
            -item.end,
        ),
    ):
        start, end = int(entity.start), int(entity.end)
        if end <= start:
            continue
        if source_text[start:end] != entity.original_text:
            continue
        if entity.source in ("blacklist", "custom-example"):
            if _overlaps_sorted(item_starts, item_ends, start, end):
                items = [
                    item
                    for item in items
                    if not (
                        start < int(item["end"])
                        and int(item["start"]) < end
                        and item.get("source") != "blacklist"
                    )
                ]
                _rebuild_item_index()
        elif entity.entity_type == "LEGAL_REGULATION":
            if _overlaps_sorted(item_starts, item_ends, start, end):
                items = [
                    item
                    for item in items
                    if not (
                        start <= int(item["start"])
                        and int(item["end"]) <= end
                        and item.get("entity_type") != "LEGAL_REGULATION"
                        and not item.get("confirmed")
                        and item.get("source") not in ("manual", "blacklist")
                    )
                ]
                _rebuild_item_index()
        if _overlaps_sorted(item_starts, item_ends, start, end) or _overlaps_sorted(black_starts, black_ends, start, end):
            continue
        label = custom_type_label(entity.entity_type) or (
            entity.field_name if str(entity.entity_type).startswith("CUSTOM_") else None
        )
        token = lexicon.assign(entity.entity_type, entity.original_text, label=label)
        if not token:
            continue
        ins = bisect_left(item_ends, start + 1)
        items.insert(
            ins,
            {
                "id": "",
                "original_text": entity.original_text,
                "redacted_text": token,
                "entity_type": entity.entity_type,
                "source": entity.source,
                "confidence": entity.confidence,
                "start": start,
                "end": end,
                "confirmed": bool(entity.confirmed),
                "role": entity.role or "",
                "field_name": entity.field_name or "",
                "custom_type_id": entity.custom_type_id or "",
                "rule_id": entity.rule_id or "",
            },
        )
        item_starts.insert(ins, start)
        item_ends.insert(ins, end)
        added = True
    if not added:
        return candidates
    merged = deepcopy(candidates)
    merged["items"] = items
    return merged


def _has_span(item: dict[str, Any]) -> bool:
    try:
        start = int(item.get("start"))
        end = int(item.get("end"))
    except (TypeError, ValueError):
        return False
    return 0 <= start < end


def project_existing_map(
    current_map: dict[str, Any],
    *,
    source_text: str,
    entity_types: list[str],
    extra_rule_ids: list[str],
    redaction_mode: str = "placeholder",
    seal_region_enabled: bool | None = None,
    signature_region_enabled: bool | None = None,
    qrcode_region_enabled: bool | None = None,
    logo_region_enabled: bool | None = None,
) -> tuple[str, dict[str, Any]]:
    digest = current_map.get("source_digest")
    if digest and digest != source_digest(source_text):
        raise ValueError("原文已发生变化，请重新识别后再应用脱敏字段。")
    selected_types = set(entity_types)
    selected_rules = set(extra_rule_ids)
    excluded = excluded_subtypes(entity_types)
    augmented_map = _merge_deterministic_detections(source_text, current_map, selected_types)
    from .redaction_config import is_blacklisted

    projected = {
        **deepcopy(augmented_map),
        "items": [
            item
            for item in augmented_map.get("items") or []
            if _selected(item, selected_types, selected_rules, excluded)
        ],
        "exclusions": [
            item
            for item in augmented_map.get("exclusions") or []
            if (
                item.get("source") == "blacklist"
                or bool(item.get("blacklist_override"))
                or not is_blacklisted(
                    str(item.get("original_text") or ""),
                    str(item.get("entity_type") or "") or None,
                )
            )
            and _selected(item, selected_types, selected_rules, excluded)
        ],
        "locked_types": [
            entity_type
            for entity_type in augmented_map.get("locked_types") or []
            if entity_type in selected_types
        ],
        "redaction_mode": _backend_pdf_mode(redaction_mode),
        "source_digest": source_digest(source_text),
        "review_revision": _revision(current_map) + 1,
    }
    if (
        seal_region_enabled is False
        or signature_region_enabled is False
        or qrcode_region_enabled is False
        or logo_region_enabled is False
    ):
        projected["regions"] = _filter_auto_regions(
            projected.get("regions") or [],
            seal_region_enabled,
            signature_region_enabled,
            qrcode_region_enabled,
            logo_region_enabled,
        )
    parsed = RedactionMap.from_dict(projected)
    validate_map(source_text, parsed)
    projected = parsed.to_dict()
    return _replace_items(source_text, projected["items"], projected["redaction_mode"]), projected


def _selected(item: dict[str, Any], types: set[str], rules: set[str], excluded: frozenset[str]) -> bool:
    from .redaction_config import is_blacklisted, is_custom_example_active, is_whitelisted

    val = str(item.get("original_text") or "")
    etype = str(item.get("entity_type") or "") or None
    if is_blacklisted(val, etype):
        return True
    if item.get("source") == "custom-example" and not is_custom_example_active(val, etype):
        return False
    if is_whitelisted(val, etype) and not (item.get("source") == "manual" or bool(item.get("whitelist_override"))):
        return False
    if item.get("source") == "blacklist" and is_blacklisted(val, etype):
        return True
    if item.get("source") == "column_rule":
        return True
    if item.get("entity_type") not in types:
        return False
    if item.get("rule_id") and item.get("rule_id") not in rules:
        return False
    return not item_excluded(
        str(item.get("entity_type") or ""), val, item.get("subtype"), excluded
    )


def _spans_overlap(a: dict[str, Any], b: dict[str, Any]) -> bool:
    if not (_has_span(a) and _has_span(b)):
        return _item_key(a) == _item_key(b)
    return int(a["start"]) < int(b["end"]) and int(b["start"]) < int(a["end"])


def _combined_review_overlay(
    stored_review: dict[str, Any],
    current_map: dict[str, Any],
) -> dict[str, Any]:
    from .redaction_config import is_custom_example_active

    current_items = list(current_map.get("items") or [])
    current_exclusions = list(current_map.get("exclusions") or [])
    protected: dict[tuple[Any, ...], dict[str, Any]] = {}
    carried: dict[tuple[Any, ...], dict[str, Any]] = {}
    for item in stored_review.get("items") or []:
        if any(_spans_overlap(item, exc) for exc in current_exclusions):
            continue
        etype = str(item.get("entity_type") or "")
        val = str(item.get("original_text") or "")
        if item.get("source") == "custom-example" or etype.startswith("CUSTOM_"):
            if not is_custom_example_active(val, etype):
                continue
        if item.get("confirmed") or item.get("source") == "manual":
            protected[_item_key(item)] = deepcopy(item)
    for item in current_items:
        etype = str(item.get("entity_type") or "")
        val = str(item.get("original_text") or "")
        if item.get("source") == "custom-example" and not is_custom_example_active(val, etype):
            continue
        if item.get("confirmed") or item.get("source") == "manual":
            protected[_item_key(item)] = deepcopy(item)
    for item in current_items:
        etype = str(item.get("entity_type") or "")
        val = str(item.get("original_text") or "")
        if item.get("source") == "custom-example" and not is_custom_example_active(val, etype):
            continue
        key = _item_key(item)
        if key not in protected:
            carried[key] = deepcopy(item)

    exclusions: dict[tuple[Any, ...], dict[str, Any]] = {}
    for item in stored_review.get("exclusions") or []:
        if any(_spans_overlap(item, cur) for cur in current_items):
            continue
        exclusions[_item_key(item)] = deepcopy(item)
    for item in current_exclusions:
        exclusions[_item_key(item)] = deepcopy(item)

    current_regions = current_map.get("regions")
    current_region_exclusions = current_map.get("region_exclusions")
    return {
        "items": [*protected.values(), *carried.values()],
        "exclusions": list(exclusions.values()),
        "regions": deepcopy(
            current_regions
            if isinstance(current_regions, list)
            else stored_review.get("regions") or []
        ),
        "region_exclusions": deepcopy(
            current_region_exclusions
            if isinstance(current_region_exclusions, list)
            else stored_review.get("region_exclusions") or []
        ),
        "source_digest": current_map.get("source_digest")
        or stored_review.get("source_digest"),
        "source_binary_digest": current_map.get("source_binary_digest")
        or stored_review.get("source_binary_digest"),
        "redaction_mode": current_map.get("redaction_mode")
        or stored_review.get("redaction_mode")
        or "placeholder",
        "locked_types": list(
            dict.fromkeys(
                [
                    *(stored_review.get("locked_types") or []),
                    *(current_map.get("locked_types") or []),
                ]
            )
        ),
        "review_revision": max(
            _revision(stored_review),
            _revision(current_map),
        ),
    }


def _item_key(item: dict[str, Any]) -> tuple[Any, ...]:
    return (
        item.get("start"),
        item.get("end"),
        item.get("entity_type"),
        item.get("original_text"),
    )


def _revision(mapping: dict[str, Any]) -> int:
    try:
        return max(0, int(mapping.get("review_revision") or 0))
    except (TypeError, ValueError):
        return 0


def _backend_pdf_mode(mode: str) -> str:
    return normalize_mode(mode)


def _replace_items(source_text: str, items: list[dict[str, Any]], mode: str = "placeholder") -> str:
    return render_text(source_text, items, mode)
