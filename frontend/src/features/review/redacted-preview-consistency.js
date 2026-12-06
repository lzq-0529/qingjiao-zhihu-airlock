import { appliedItems, isMaskedItem, maskedRanges, pairQueryOccurrences } from "./entity-ranges.js";

export function redactedPreviewMatchesMap(text, items) {
  const expected = appliedItems(items);
  if (!expected.length) return true;
  const source = String(text || "");
  if (expected.every(isMaskedItem)) {
    const ranges = maskedRanges(source, expected);
    return (
      ranges.length === expected.length
      && ranges.every((range) => source.slice(range.start, range.end) === range.item.redacted_text)
    );
  }
  return (
    pairQueryOccurrences(
      source,
      expected,
      (item) => item.redacted_text
    ).length === expected.length
  );
}
