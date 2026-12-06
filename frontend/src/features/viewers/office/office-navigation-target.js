import { pairQueryOccurrences } from "../../review/entity-ranges.js";
import { locateHighlightRanges } from "../../review/restore-preview.js";
import { pointToUnit } from "../../review/span-contract.js";

export const OFFICE_FOCUS_EVENT = "szzz:office-focus-item";

export function officeNavigationTarget({ items = [], selectedId, mode = "source", text = "" }) {
  const selected = items.find((item) => item.id === selectedId);
  if (!selected) return null;
  const field = mode === "redacted" ? "redacted_text" : "original_text";
  const query = String(selected[field] || "").trim();
  if (!query) return null;
  const source = String(text || "");
  let start = -1;
  if (mode === "source" && Number.isFinite(selected.start)) {
    const candidate = pointToUnit(source, selected.start);
    if (source.slice(candidate, candidate + query.length) === query) start = candidate;
  }
  if (start < 0 && source) {
    const ranges = mode === "restored"
      ? locateHighlightRanges(source, items, "original_text")
      : pairQueryOccurrences(source, items, (item) => item[field]);
    start = ranges.find((range) => range.item.id === selectedId)?.start ?? -1;
  }
  let occurrence = 0;
  if (start >= 0) {
    let from = 0;
    while (from < start) {
      const found = source.indexOf(query, from);
      if (found < 0 || found >= start) break;
      occurrence += 1;
      from = found + query.length;
    }
  } else {
    // Some Office formats have no extracted text. Their result positions still
    // establish document order for repeated values.
    const matches = items.filter((item) => String(item[field] || "").trim() === query)
      .sort((left, right) => (Number(left.start) || 0) - (Number(right.start) || 0));
    occurrence = Math.max(0, matches.findIndex((item) => item.id === selectedId));
  }
  return { id: selectedId, text: query, occurrence };
}
