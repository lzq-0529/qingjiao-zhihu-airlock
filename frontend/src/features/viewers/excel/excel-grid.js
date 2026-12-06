import { pairQueryOccurrences } from "../../review/entity-ranges.js";

export function isVerticalExcelCell(cell) {
  const rotation = Number(cell?.style?.textRotation);
  if (rotation === 255) return true;
  const text = String(cell?.text || "").replace(/\s+/g, "");
  const rowspan = Math.max(1, Number(cell?.rowspan) || 1);
  const colspan = Math.max(1, Number(cell?.colspan) || 1);
  return rowspan >= 4 && colspan === 1 && text.length >= 2 && text.length <= 10 && !String(cell?.text || "").includes("\n");
}

export function sheetWidth(sheet) {
  const columns = sheet?.columns || [];
  if (columns.length) return columns.length;
  const rows = sheet?.rows || [];
  return Math.max(
    1,
    ...rows.map((row) =>
      (row.cells || []).reduce((max, cell) => Math.max(max, (cell.c || 0) + (cell.colspan || 1)), 1)
    )
  );
}

export function cellsInRowOrder(row, width, coveredCols = new Set()) {
  const byCol = new Map((row?.cells || []).map((cell) => [cell.c, cell]));
  const cells = [];
  for (let col = 0; col < width; ) {
    if (coveredCols.has(col)) {
      col += 1;
      continue;
    }
    const cell = byCol.get(col);
    if (cell) {
      const colspan = Math.max(1, Number(cell.colspan) || 1);
      const rowspan = Math.max(1, Number(cell.rowspan) || 1);
      cells.push({ ...cell, colspan, rowspan });
      col += colspan;
      continue;
    }
    cells.push({
      c: col,
      text: "",
      start: -1,
      end: -1,
      colspan: 1,
      rowspan: 1,
      style: {},
    });
    col += 1;
  }
  return cells;
}

export function redactExcelCellText(cellText, items) {
  const next = String(cellText || "");
  if (!next || !items?.length) return next;

  const hasToken = items.some((item) => item.redacted_text && next.includes(item.redacted_text));
  const hasOriginal = items.some((item) => item.original_text && next.includes(item.original_text));
  if (hasToken && !hasOriginal) return next;

  const map = new Map();
  for (const item of items) {
    const original = String(item?.original_text || "");
    const token = String(item?.redacted_text || "");
    if (!original || !token || map.has(original)) continue;
    map.set(original, token);
  }
  if (!map.size) return next;
  const originals = [...map.keys()].sort((left, right) => right.length - left.length);
  const escaped = originals.map((orig) => orig.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
  const pattern = new RegExp(escaped.join("|"), "g");
  return next.replace(pattern, (matched) => map.get(matched) ?? matched);
}

export function redactedItemsForExcelCell(cell, items) {
  const text = String(cell?.text || "");
  const tokenItems = pairQueryOccurrences(text, items, (item) => item.redacted_text)
    .map((range) => range.item);
  if (tokenItems.length) return tokenItems;

  const start = Number(cell?.start);
  const end = Number(cell?.end);
  if (!Number.isFinite(start) || !Number.isFinite(end)) return [];
  return (items || [])
    .filter((item) => item.start < end && item.end > start)
    .sort((left, right) => left.start - right.start);
}

export function rowCoveredColumns(rows, width) {
  const remaining = Array.from({ length: width }, () => 0);
  const result = [];

  for (const row of rows || []) {
    const covered = new Set();
    for (let col = 0; col < width; col += 1) {
      if (remaining[col] > 0) {
        covered.add(col);
        remaining[col] -= 1;
      }
    }
    result.push(covered);

    const byCol = new Map((row.cells || []).map((cell) => [cell.c, cell]));
    for (let col = 0; col < width; ) {
      if (covered.has(col)) {
        col += 1;
        continue;
      }
      const cell = byCol.get(col);
      const colspan = Math.max(1, Number(cell?.colspan) || 1);
      const rowspan = Math.max(1, Number(cell?.rowspan) || 1);
      if (rowspan > 1) {
        for (let index = col; index < col + colspan && index < width; index += 1) {
          remaining[index] = Math.max(remaining[index], rowspan - 1);
        }
      }
      col += cell ? colspan : 1;
    }
  }

  return result;
}

export function collectSheetColumnCells(sheet, colIndex, { skipHeader = true } = {}) {
  const rows = sheet?.rows || [];
  const allCells = [];
  rows.forEach((row, rowIndex) => {
    if (!row || row.hidden) return;
    const cell = Array.isArray(row)
      ? row[colIndex]
      : (row.cells || []).find((item) => item.c === colIndex);
    if (!cell) return;
    const start = Number(cell.start);
    const end = Number(cell.end);
    const text = String(cell.text || "").trim();
    if (!Number.isFinite(start) || !Number.isFinite(end) || !(end > start) || !text) return;
    allCells.push({
      start,
      end,
      originalText: text,
      value: text,
      rowIndex,
      colIndex,
    });
  });
  const hasHeader = skipHeader && allCells.length >= 2 && allCells[0].rowIndex === 0;
  return {
    cells: hasHeader ? allCells.slice(1) : allCells,
    headerCell: allCells[0] || null,
    allCells,
  };
}

export function collectSheetRowCells(sheet, rowIndex) {
  const row = (sheet?.rows || [])[rowIndex];
  if (!row || row.hidden) return { cells: [], headerCell: null };
  const rawCells = Array.isArray(row) ? row : row.cells || [];
  const cells = [];
  rawCells.forEach((cell, idx) => {
    if (!cell) return;
    const start = Number(cell.start);
    const end = Number(cell.end);
    const text = String(cell.text || "").trim();
    if (!Number.isFinite(start) || !Number.isFinite(end) || !(end > start) || !text) return;
    cells.push({
      start,
      end,
      originalText: text,
      value: text,
      rowIndex,
      colIndex: Number.isFinite(cell.c) ? cell.c : idx,
    });
  });
  return {
    cells,
    headerCell: cells[0] || null,
  };
}
