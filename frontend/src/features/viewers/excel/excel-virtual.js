// Row windowing for the Excel preview: only rows near the viewport are rendered, with spacer
// rows standing in for the rest so the scrollbar keeps the full sheet height.

export const ESTIMATED_ROW_HEIGHT = 21;
export const OVERSCAN_ROWS = 40;
// Re-window only once the viewport comes this close to an edge of the rendered rows.
export const EDGE_MARGIN_ROWS = 12;

// A merged cell spans rows. A rendered window must reach up to the first row of any merge it
// cuts and down to the last row of any merge it starts, or the table shifts cells into the gap.
export function mergeExtents(rows) {
  const count = (rows || []).length;
  const top = Int32Array.from({ length: count }, (_, index) => index);
  const bottom = Int32Array.from({ length: count }, (_, index) => index + 1);
  (rows || []).forEach((row, index) => {
    for (const cell of row?.cells || []) {
      const span = Math.max(1, Number(cell?.rowspan) || 1);
      if (span <= 1) continue;
      const last = Math.min(count, index + span);
      if (last > bottom[index]) bottom[index] = last;
      for (let covered = index + 1; covered < last; covered += 1) {
        if (index < top[covered]) top[covered] = index;
      }
    }
  });
  return { top, bottom };
}

export function expandToMerges(range, extents) {
  if (!range) return null;
  let start = range.start;
  for (let row = range.start; row >= start && row >= 0; row -= 1) {
    if (extents.top[row] < start) start = extents.top[row];
  }
  let end = range.end;
  for (let row = start; row < end; row += 1) {
    if (extents.bottom[row] > end) end = extents.bottom[row];
  }
  return { start, end };
}

export function rowOffsets(rows, heightOf) {
  const offsets = new Float64Array((rows || []).length + 1);
  (rows || []).forEach((row, index) => {
    offsets[index + 1] = offsets[index] + (row?.hidden ? 0 : Math.max(0, heightOf(row, index)));
  });
  return offsets;
}

// Rows whose box intersects [top, bottom), as a half-open index range.
export function rowsInView(offsets, top, bottom) {
  const count = offsets.length - 1;
  if (count <= 0 || offsets[count] <= 0) return { start: 0, end: 0 };
  let start = upperBound(offsets, top) - 1;
  start = Math.min(Math.max(start, 0), count - 1);
  let end = lowerBound(offsets, bottom);
  end = Math.min(Math.max(end, start + 1), count);
  return { start, end };
}

export function windowAround(view, count, extents, overscan = OVERSCAN_ROWS) {
  if (count <= 0) return { start: 0, end: 0 };
  return expandToMerges(
    { start: Math.max(0, view.start - overscan), end: Math.min(count, view.end + overscan) },
    extents
  );
}

// Keep the rendered rows while the viewport stays well inside them.
export function needsNewWindow(current, view, count, margin = EDGE_MARGIN_ROWS) {
  if (!current) return true;
  const topOk = current.start === 0 || view.start >= current.start + margin;
  const bottomOk = current.end === count || view.end <= current.end - margin;
  return !(topOk && bottomOk);
}

export function joinRanges(ranges) {
  const sorted = ranges
    .filter((range) => range && range.end > range.start)
    .sort((left, right) => left.start - right.start);
  const joined = [];
  for (const range of sorted) {
    const last = joined[joined.length - 1];
    if (last && range.start <= last.end) last.end = Math.max(last.end, range.end);
    else joined.push({ ...range });
  }
  return joined;
}

// Rendered row ranges plus the spacer heights before, between and after them.
export function layoutSegments(ranges, offsets) {
  const count = offsets.length - 1;
  const segments = [];
  let cursor = 0;
  for (const range of ranges) {
    if (range.start > cursor) segments.push({ gap: true, start: cursor, end: range.start, height: offsets[range.start] - offsets[cursor] });
    segments.push({ gap: false, start: range.start, end: range.end });
    cursor = range.end;
  }
  if (cursor < count) segments.push({ gap: true, start: cursor, end: count, height: offsets[count] - offsets[cursor] });
  return segments;
}

export function rowContaining(rows, offset) {
  const target = Number(offset);
  if (!Number.isFinite(target)) return -1;
  return (rows || []).findIndex((row) => {
    const cells = Array.isArray(row) ? row : row?.cells || [];
    return cells.some((cell) => cell && Number(cell.start) <= target && target < Number(cell.end));
  });
}

function finiteNumber(...values) {
  for (const value of values) {
    if (value == null || value === "" || typeof value === "boolean") continue;
    const number = Number(value);
    if (Number.isFinite(number)) return number;
  }
  return null;
}

export function sheetCharRange(sheet) {
  if (!sheet || typeof sheet !== "object") return null;
  const start = finiteNumber(sheet.start, sheet.char_start, sheet.charStart, sheet.text_start, sheet.textStart);
  const end = finiteNumber(sheet.end, sheet.char_end, sheet.charEnd, sheet.text_end, sheet.textEnd);
  if (start == null || end == null || end <= start) return null;
  return { start, end };
}

export function sheetIndexContaining(sheets, offset) {
  const target = Number(offset);
  if (!Number.isFinite(target) || !Array.isArray(sheets)) return -1;
  for (let sIdx = 0; sIdx < sheets.length; sIdx += 1) {
    if (rowContaining(sheets[sIdx]?.rows, target) >= 0) return sIdx;
  }
  for (let sIdx = 0; sIdx < sheets.length; sIdx += 1) {
    const range = sheetCharRange(sheets[sIdx]);
    if (range && range.start <= target && target < range.end) return sIdx;
  }
  return -1;
}

// Redaction items store a source offset (`start` / `end`). Some also carry
// `sheet` as a 0-based index or a sheet name. Workbook sheets may only have a
// char range once rows for the other sheets are no longer inlined.
export function sheetIndexForItem(sheets, item) {
  if (!item || !Array.isArray(sheets) || !sheets.length) return -1;
  const explicit = item.sheet ?? item.sheet_index ?? item.sheetIndex;
  if (typeof explicit === "number" && Number.isFinite(explicit)) {
    const index = Math.trunc(explicit);
    if (index >= 0 && index < sheets.length) return index;
  }
  if (typeof explicit === "string" && explicit) {
    const byName = sheets.findIndex((sheet) => sheet?.name === explicit);
    if (byName >= 0) return byName;
  }
  return sheetIndexContaining(sheets, item.start);
}

export function normalizeWorkbookSheets(workbook) {
  const rawSheets = Array.isArray(workbook?.sheets) ? workbook.sheets : [];
  const names = workbook?.sheetNames || workbook?.sheet_names;
  const ranges = workbook?.ranges || workbook?.sheetRanges || workbook?.sheet_ranges || [];
  if (!Array.isArray(names) || !names.length) return rawSheets;
  return names.map((name, index) => {
    const named = rawSheets.find((sheet) => sheet?.name === name);
    const positional = rawSheets.length === names.length ? rawSheets[index] : null;
    const range = ranges.find((item) => item?.name === name || item?.index === index) || ranges[index] || {};
    const base = named || positional || {};
    return {
      ...range,
      ...base,
      name: base.name || range.name || name,
    };
  });
}

// Keep the sheet-name manifest and splice in whichever grid this response carried.
export function mergeWorkbook(previous, incoming, requestedIndex = 0) {
  if (!incoming) return previous || null;
  const prevSheets = previous ? normalizeWorkbookSheets(previous) : [];
  const nextSheets = normalizeWorkbookSheets(incoming);
  const declared = Math.max(
    prevSheets.length,
    nextSheets.length,
    Number(incoming.sheetCount || incoming.sheet_count) || 0,
  );
  const fullGrid = nextSheets.length > 0 && nextSheets.every((sheet) => Array.isArray(sheet?.rows));
  if (!prevSheets.length || (fullGrid && nextSheets.length >= prevSheets.length)) {
    const sheets = nextSheets.length ? nextSheets : prevSheets;
    return {
      ...(previous || {}),
      ...incoming,
      sheetNames: sheets.map((sheet, index) => sheet?.name || `Sheet${index + 1}`),
      sheets,
    };
  }
  const sheets = prevSheets.map((sheet) => ({ ...sheet }));
  while (sheets.length < declared) sheets.push({ name: `Sheet${sheets.length + 1}` });
  const place = (sheet, fallbackIndex) => {
    const byName = sheet?.name ? sheets.findIndex((item) => item?.name === sheet.name) : -1;
    const index = byName >= 0 ? byName : fallbackIndex;
    if (index < 0 || index >= sheets.length) return;
    sheets[index] = { ...sheets[index], ...sheet, name: sheet.name || sheets[index].name };
  };
  const loaded = nextSheets.filter((sheet) => Array.isArray(sheet?.rows));
  if (loaded.length === 1) {
    const rawHint = incoming.activeSheet ?? incoming.active_sheet;
    const hinted = typeof rawHint === "boolean" ? Number.NaN : Number(rawHint);
    place(loaded[0], Number.isFinite(hinted) ? Math.trunc(hinted) : requestedIndex);
  } else {
    nextSheets.forEach((sheet, index) => place(sheet, index));
  }
  return {
    ...(previous || {}),
    ...incoming,
    sheetNames: sheets.map((sheet, index) => sheet?.name || `Sheet${index + 1}`),
    sheets,
  };
}

function upperBound(sorted, value) {
  let low = 0;
  let high = sorted.length;
  while (low < high) {
    const mid = (low + high) >> 1;
    if (sorted[mid] <= value) low = mid + 1;
    else high = mid;
  }
  return low;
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
