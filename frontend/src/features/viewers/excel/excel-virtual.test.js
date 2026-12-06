import test from "node:test";
import assert from "node:assert/strict";
import {
  expandToMerges,
  joinRanges,
  layoutSegments,
  mergeExtents,
  needsNewWindow,
  rowContaining,
  rowOffsets,
  rowsInView,
  mergeWorkbook,
  sheetIndexContaining,
  sheetIndexForItem,
  windowAround,
} from "./excel-virtual.js";

function rng(seed) {
  let state = seed >>> 0;
  return () => {
    state = (state * 1664525 + 1013904223) >>> 0;
    return state / 2 ** 32;
  };
}

function sheetWithMerges(random, count) {
  const rows = Array.from({ length: count }, (_, index) => ({ number: index + 1, cells: [] }));
  const busy = Array.from({ length: count }, () => new Set());
  for (let index = 0; index < count; index += 1) {
    for (let col = 0; col < 3; col += 1) {
      if (busy[index].has(col)) continue;
      const span = random() < 0.08 ? 2 + Math.floor(random() * 6) : 1;
      rows[index].cells.push({ c: col, rowspan: span });
      for (let covered = index; covered < Math.min(count, index + span); covered += 1) busy[covered].add(col);
    }
  }
  return rows;
}

test("a window cut through merged cells always includes each merge whole", () => {
  for (let seed = 1; seed <= 40; seed += 1) {
    const random = rng(seed);
    const rows = sheetWithMerges(random, 200);
    const extents = mergeExtents(rows);
    for (let trial = 0; trial < 50; trial += 1) {
      const start = Math.floor(random() * 200);
      const end = Math.min(200, start + 1 + Math.floor(random() * 30));
      const range = expandToMerges({ start, end }, extents);
      assert.ok(range.start <= start && range.end >= end);
      rows.forEach((row, index) => {
        for (const cell of row.cells) {
          const last = Math.min(200, index + cell.rowspan);
          const overlaps = index < range.end && last > range.start;
          if (overlaps) assert.ok(index >= range.start && last <= range.end, `seed ${seed} merge ${index}+${cell.rowspan} in ${range.start}-${range.end}`);
        }
      });
    }
  }
});

test("merges in different columns chain the window outward", () => {
  const rows = [
    { cells: [{ c: 0, rowspan: 6 }] },
    { cells: [] },
    { cells: [] },
    { cells: [{ c: 1, rowspan: 5 }] },
    { cells: [] },
    { cells: [] },
    { cells: [] },
    { cells: [{ c: 0 }] },
  ];
  assert.deepEqual(expandToMerges({ start: 6, end: 7 }, mergeExtents(rows)), { start: 0, end: 8 });
});

test("offsets, the viewport lookup and spacers add up to the whole sheet", () => {
  const rows = Array.from({ length: 10 }, (_, index) => ({ hidden: index === 4, height: index === 2 ? 50 : 0 }));
  const offsets = rowOffsets(rows, (row) => row.height || 20);
  assert.equal(offsets[10], 20 * 8 + 50);
  assert.deepEqual(rowsInView(offsets, 0, 1), { start: 0, end: 1 });
  assert.deepEqual(rowsInView(offsets, 41, 90), { start: 2, end: 3 });
  assert.deepEqual(rowsInView(offsets, 5000, 6000), { start: 9, end: 10 });

  const ranges = joinRanges([{ start: 6, end: 8 }, { start: 1, end: 3 }, { start: 2, end: 4 }]);
  assert.deepEqual(ranges, [{ start: 1, end: 4 }, { start: 6, end: 8 }]);
  const segments = layoutSegments(ranges, offsets);
  assert.deepEqual(segments.map((segment) => [segment.gap, segment.start, segment.end]), [
    [true, 0, 1],
    [false, 1, 4],
    [true, 4, 6],
    [false, 6, 8],
    [true, 8, 10],
  ]);
  const spacer = segments.filter((segment) => segment.gap).reduce((sum, segment) => sum + segment.height, 0);
  const rendered = ranges.reduce((sum, range) => sum + offsets[range.end] - offsets[range.start], 0);
  assert.equal(spacer + rendered, offsets[10]);
});

test("unmerged rows end on the next row, and a merge covers the rows beneath it", () => {
  const rows = [
    { cells: [{ rowspan: 1 }] },
    { cells: [] },
    { cells: [{ rowspan: 4 }] },
    { cells: [] },
    { cells: [] },
  ];
  const extents = mergeExtents(rows);
  assert.deepEqual([...extents.bottom], [1, 2, 5, 4, 5]);
  assert.deepEqual([...extents.top], [0, 1, 2, 2, 2]);
});

test("the rendered rows stay put until the viewport nears their edge", () => {
  const extents = mergeExtents(Array.from({ length: 1000 }, () => ({ cells: [] })));
  const current = windowAround({ start: 100, end: 130 }, 1000, extents);
  assert.deepEqual(current, { start: 60, end: 170 });
  assert.equal(needsNewWindow(current, { start: 110, end: 140 }, 1000), false);
  assert.equal(needsNewWindow(current, { start: 140, end: 165 }, 1000), true);
  assert.equal(needsNewWindow(windowAround({ start: 0, end: 30 }, 1000, extents), { start: 0, end: 30 }, 1000), false);
  assert.equal(needsNewWindow(null, { start: 0, end: 1 }, 1000), true);
});

test("the row holding a selected item is found by its source offset", () => {
  const rows = [
    { cells: [{ start: 0, end: 4 }, { start: 5, end: 9 }] },
    { cells: [{ start: 10, end: 20 }] },
  ];
  assert.equal(rowContaining(rows, 7), 0);
  assert.equal(rowContaining(rows, 12), 1);
  assert.equal(rowContaining(rows, 4), -1);
  assert.equal(rowContaining(rows, undefined), -1);
});

test("the sheet holding a selected item is found across native and fallback sheets", () => {
  const sheets = [
    { name: "填写说明", rows: [{ cells: [{ start: 0, end: 10 }] }] },
    { name: "填写", rows: [{ cells: [{ start: 12, end: 30 }] }] },
    { name: "文件索引", rows: [[{ start: 35, end: 60 }]] },
  ];
  assert.equal(sheetIndexContaining(sheets, 5), 0);
  assert.equal(sheetIndexContaining(sheets, 20), 1);
  assert.equal(sheetIndexContaining(sheets, 45), 2);
  assert.equal(sheetIndexContaining(sheets, 99), -1);
});

test("a hit on another sheet is found from its offset, sheet field, or char range", () => {
  const sheets = [
    { name: "封面", start: 0, end: 20 },
    { name: "名单", start: 20, end: 80, rows: [{ cells: [{ start: 20, end: 40 }] }] },
    { name: "附件", start: 80, end: 120 },
  ];
  assert.equal(sheetIndexForItem(sheets, { start: 10 }), 0);
  assert.equal(sheetIndexForItem(sheets, { start: 25 }), 1);
  assert.equal(sheetIndexForItem(sheets, { start: 90 }), 2);
  assert.equal(sheetIndexForItem(sheets, { start: 1, sheet: 2 }), 2);
  assert.equal(sheetIndexForItem(sheets, { start: 1, sheet: "附件" }), 2);
  assert.equal(sheetIndexForItem(sheets, { start: 999 }), -1);
});

test("a one-sheet response keeps the name list and only replaces that grid", () => {
  const previous = {
    sheetNames: ["封面", "名单"],
    sheets: [
      { name: "封面", start: 0, end: 10, rows: [{ cells: [{ start: 0, end: 4 }] }] },
      { name: "名单", start: 10, end: 20 },
    ],
  };
  const merged = mergeWorkbook(previous, {
    sheetNames: ["封面", "名单"],
    activeSheet: 1,
    sheets: [{ name: "名单", start: 10, end: 20, rows: [{ cells: [{ start: 10, end: 16 }] }] }],
  }, 1);
  assert.equal(merged.sheets.length, 2);
  assert.equal(merged.sheets[0].rows.length, 1);
  assert.equal(merged.sheets[1].rows[0].cells[0].start, 10);
  assert.equal(sheetIndexForItem(merged.sheets, { start: 12 }), 1);
});
