import { appliedItems, pairQueryOccurrences } from "../../review/entity-ranges.js";

// A large workbook has tens of thousands of cells and thousands of items. Looking items up per
// cell by scanning the whole list made every render cost cells × items; this index answers the
// same questions from a sorted list and a token table built once per item list.

const TOKEN_PATTERNS = [/\{\{[^{}]*\}\}/g, /【[^【】]*】/g];
const WHOLE_TOKEN = /^(?:\{\{[^{}]*\}\}|【[^【】]*】)$/;
// Spans longer than this are checked against every cell, keeping the sorted scan short.
const LONG_SPAN = 4096;

const byStart = (left, right) => left.start - right.start;
const queryOf = (item) => item.redacted_text;

export function createExcelItemIndex(items) {
  const usable = appliedItems(items);
  const order = new Map(usable.map((item, index) => [item, index]));

  const spans = [];
  const irregular = [];
  for (const item of usable) {
    const { start, end } = item;
    if (Number.isFinite(start) && Number.isFinite(end) && end - start <= LONG_SPAN) spans.push(item);
    else irregular.push(item);
  }
  spans.sort(byStart);
  const starts = spans.map((item) => item.start);
  const widest = spans.reduce((max, item) => Math.max(max, item.end - item.start), 0);

  const tokens = new Map();
  const looseQueries = new Map();
  for (const item of usable) {
    const query = String(queryOf(item) || "");
    if (!query) continue;
    const table = WHOLE_TOKEN.test(query) ? tokens : looseQueries;
    const list = table.get(query);
    if (list) list.push(item);
    else table.set(query, [item]);
  }

  function inOriginalOrder(list) {
    return list.sort((left, right) => order.get(left) - order.get(right));
  }

  // Same result as usable.filter(overlaps).sort(byStart).
  function overlapping(cell) {
    const cellStart = Number(cell?.start);
    const cellEnd = Number(cell?.end);
    if (!Number.isFinite(cellStart) || !Number.isFinite(cellEnd)) return [];
    const overlaps = (item) => item.start < cellEnd && item.end > cellStart;
    const found = irregular.filter(overlaps);
    for (let index = lowerBound(starts, cellStart - widest); index < spans.length && starts[index] < cellEnd; index += 1) {
      if (overlaps(spans[index])) found.push(spans[index]);
    }
    return inOriginalOrder(found).sort(byStart);
  }

  // Same result as pairQueryOccurrences(cell.text, usable, queryOf).map((range) => range.item).
  function tokenItems(cell) {
    const text = String(cell?.text || "");
    if (!text) return [];
    const candidates = new Set();
    for (const pattern of TOKEN_PATTERNS) {
      for (const match of text.matchAll(pattern)) {
        for (const item of tokens.get(match[0]) || []) candidates.add(item);
      }
    }
    for (const [query, list] of looseQueries) {
      if (text.includes(query)) list.forEach((item) => candidates.add(item));
    }
    if (!candidates.size) return [];
    return pairQueryOccurrences(text, inOriginalOrder([...candidates]), queryOf).map((range) => range.item);
  }

  // Same result as redactedItemsForExcelCell(cell, usable).
  function redacted(cell) {
    const paired = tokenItems(cell);
    return paired.length ? paired : overlapping(cell);
  }

  const originals = [];
  for (const item of usable) {
    const orig = String(item.original_text || "");
    if (orig) originals.push([orig, item]);
  }

  function restored(cell) {
    const text = String(cell?.text || "");
    if (!text || !originals.length) return [];
    const matched = [];
    for (const [orig, item] of originals) {
      if (text.includes(orig)) matched.push(item);
    }
    return matched;
  }

  return { size: usable.length, overlapping, redacted, restored };
}

function lowerBound(sorted, value) {
  let low = 0;
  let high = sorted.length;
  while (low < high) {
    const mid = (low + high) >> 1;
    if (sorted[mid] < value) low = mid + 1;
    else high = mid;
  }
  return low;
}
