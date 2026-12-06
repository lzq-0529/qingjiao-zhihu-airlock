"""Human decisions belong to a source revision, not to a recognizer run."""
from hashlib import sha256

from .models import RedactionMap
from .redaction_config import is_blacklisted, is_custom_example_active, is_whitelisted
from .span_contract import validate_map


def source_digest(text: str) -> str:
    return sha256(text.encode("utf-8")).hexdigest()


def reconcile(text, detected, previous):
    if previous is not None and not isinstance(previous, dict):
        raise ValueError("existing_map 格式无效")
    previous = previous or {}
    digest = source_digest(text)
    same_source = previous.get("source_digest") in (None, digest)
    detected_binary_digest = detected.get("source_binary_digest")
    same_binary = previous.get("source_binary_digest") in (None, detected_binary_digest)
    raw_locked = previous.get("locked_types")
    if raw_locked is not None and not isinstance(raw_locked, (list, tuple, set)):
        raise ValueError("锁定字段类型格式无效")
    locked_types = {str(t) for t in (raw_locked or []) if isinstance(t, str)} if same_source else set()

    def allowed(x):
        if not isinstance(x, dict):
            return False
        val = str(x.get("original_text") or "")
        etype = str(x.get("entity_type") or "") if isinstance(x.get("entity_type"), str) else None
        if is_blacklisted(val, etype):
            return True
        if x.get("source") == "custom-example" and not is_custom_example_active(val, etype):
            return False
        # Manual picks outrank the whitelist; recognizer findings, old or new, do not.
        if is_whitelisted(val, etype):
            return x.get("source") == "manual" or bool(x.get("whitelist_override"))
        return True

    def valid(x):
        return (
            same_source
            and isinstance(x, dict)
            and isinstance(x.get("start"), int)
            and not isinstance(x.get("start"), bool)
            and isinstance(x.get("end"), int)
            and not isinstance(x.get("end"), bool)
            and isinstance(x.get("entity_type"), str)
            and 0 <= x["start"] < x["end"] <= len(text)
            and text[x["start"] : x["end"]] == x.get("original_text")
        )

    from bisect import bisect_left

    def overlaps(a, b):
        return a["start"] < b["end"] and b["start"] < a["end"]

    def _overlaps_sorted(starts: list[int], ends: list[int], s: int, e: int) -> bool:
        if not starts:
            return False
        idx = bisect_left(ends, s + 1)
        return idx < len(starts) and starts[idx] < e

    raw_prev_exclusions = previous.get("exclusions")
    if raw_prev_exclusions is not None and not isinstance(raw_prev_exclusions, (list, tuple)):
        raise ValueError("exclusions 格式无效")
    raw_prev_items = previous.get("items")
    if raw_prev_items is not None and not isinstance(raw_prev_items, (list, tuple)):
        raise ValueError("items 格式无效")

    exclusions = [
        x
        for x in (raw_prev_exclusions or [])
        if valid(x)
        and (
            x.get("source") == "blacklist"
            or bool(x.get("blacklist_override"))
            or not is_blacklisted(str(x.get("original_text") or ""), str(x.get("entity_type") or "") or None)
        )
    ]
    exc_sorted = sorted((x["start"], x["end"]) for x in exclusions)
    exc_starts = [s for s, _ in exc_sorted]
    exc_ends = [e for _, e in exc_sorted]
    protected = [
        x
        for x in (raw_prev_items or [])
        if isinstance(x, dict)
        and (
            (
                x.get("confirmed")
                and x.get("source") not in ("blacklist", "custom-example")
            )
            or x.get("source") == "manual"
            or (
                x.get("source") == "custom-example"
                and is_custom_example_active(str(x.get("original_text") or ""), str(x.get("entity_type") or ""))
            )
            or (
                x.get("source") == "blacklist"
                and is_blacklisted(str(x.get("original_text") or ""), str(x.get("entity_type") or "") or None)
            )
            or (isinstance(x.get("entity_type"), str) and x.get("entity_type") in locked_types)
        )
        and valid(x)
        and allowed(x)
        and not _overlaps_sorted(exc_starts, exc_ends, x["start"], x["end"])
    ]

    items: list[dict] = []
    item_starts: list[int] = []
    item_ends: list[int] = []

    def take(candidates):
        for x in candidates:
            s, e = x["start"], x["end"]
            if _overlaps_sorted(item_starts, item_ends, s, e) or _overlaps_sorted(exc_starts, exc_ends, s, e):
                continue
            ins = bisect_left(item_ends, s + 1)
            items.insert(ins, x)
            item_starts.insert(ins, s)
            item_ends.insert(ins, e)

    take(protected)

    take(
        x
        for x in detected.get("items", [])
        if (x.get("entity_type") not in locked_types or x.get("source") == "blacklist") and allowed(x)
    )
    # A field the reviewer never excluded stays redacted even if this run missed it.
    take(x for x in previous.get("items", []) if valid(x) and allowed(x))
    # Propagate protected (manual/confirmed) values across all other occurrences in the text
    # unless that specific occurrence was explicitly excluded.
    for proto in sorted(protected, key=lambda x: len(str(x.get("original_text") or "")), reverse=True):
        val = str(proto.get("original_text") or "")
        if len(val.strip()) < 2:
            continue
        cursor = 0
        while True:
            idx = text.find(val, cursor)
            if idx < 0:
                break
            end_idx = idx + len(val)
            cursor = idx + 1
            candidate = {
                **proto,
                "start": idx,
                "end": end_idx,
            }
            if _overlaps_sorted(exc_starts, exc_ends, idx, end_idx):
                continue
            # Replace shorter unconfirmed model fragments inside this protected span, or add if uncovered
            lo = bisect_left(item_ends, idx + 1)
            overlapping_indices = []
            k = lo
            while k < len(items) and item_starts[k] < end_idx:
                overlapping_indices.append(k)
                k += 1
            if not overlapping_indices:
                items.insert(lo, candidate)
                item_starts.insert(lo, idx)
                item_ends.insert(lo, end_idx)
            elif all(
                not (items[m].get("confirmed") or items[m].get("source") == "manual")
                and idx <= items[m]["start"]
                and items[m]["end"] <= end_idx
                and (end_idx - idx) > (items[m]["end"] - items[m]["start"])
                for m in overlapping_indices
            ):
                for m in reversed(overlapping_indices):
                    items.pop(m)
                    item_starts.pop(m)
                    item_ends.pop(m)
                ins = bisect_left(item_ends, idx + 1)
                items.insert(ins, candidate)
                item_starts.insert(ins, idx)
                item_ends.insert(ins, end_idx)

    items.sort(key=lambda x: x["start"])
    # Preserve a single reviewed token and type for repeated instances of the same value.
    protected_ids = {id(p) for p in protected}
    canonical_by_orig = {}
    for x in [*protected, *items]:
        orig = x.get("original_text")
        if orig and x.get("redacted_text"):
            if orig not in canonical_by_orig or id(x) in protected_ids or x.get("source") == "custom-example":
                canonical_by_orig[orig] = x
    for i, x in enumerate(items):
        x = dict(x)
        proto = canonical_by_orig.get(x.get("original_text"))
        if proto is not None and x.get("redacted_text") != proto.get("redacted_text"):
            x["redacted_text"] = proto["redacted_text"]
            x["entity_type"] = proto["entity_type"]
            if proto.get("field_name"):
                x["field_name"] = proto["field_name"]
            if proto.get("custom_type_id"):
                x["custom_type_id"] = proto["custom_type_id"]
        x["id"] = f"{x['entity_type']}_{i + 1:04d}"
        items[i] = x

    try:
        revision = max(0, int(previous.get("review_revision") or 0)) if same_source else 0
    except (TypeError, ValueError):
        revision = 0
    result = {
        **detected,
        "items": items,
        "exclusions": exclusions,
        "regions": list(previous.get("regions") or detected.get("regions") or [])
        if same_source and same_binary
        else list(detected.get("regions") or []),
        "region_exclusions": list(
            previous.get("region_exclusions") or detected.get("region_exclusions") or []
        )
        if same_source and same_binary
        else list(detected.get("region_exclusions") or []),
        "source_digest": digest,
        "source_binary_digest": detected_binary_digest or previous.get("source_binary_digest"),
        "redaction_mode": previous.get("redaction_mode")
        if same_source and same_binary and previous.get("redaction_mode")
        else detected.get("redaction_mode") or "placeholder",
        "locked_types": sorted(locked_types),
        "review_revision": revision,
    }
    parsed = RedactionMap.from_dict(result)
    validate_map(text, parsed)
    result["statistics"] = parsed.statistics
    return result
