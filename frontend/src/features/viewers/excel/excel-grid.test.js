import test from "node:test";
import assert from "node:assert/strict";
import { pairAppliedOccurrences } from "../../review/entity-ranges.js";
import {
  cellsInRowOrder,
  isVerticalExcelCell,
  redactedItemsForExcelCell,
  redactExcelCellText,
  rowCoveredColumns,
  sheetWidth,
} from "./excel-grid.js";

test("vertical cells follow Excel textRotation or tall merges", () => {
  assert.equal(isVerticalExcelCell({ text: "杭州分行", style: { textRotation: 255 } }), true);
  assert.equal(isVerticalExcelCell({ text: "杭州分行", rowspan: 8, colspan: 1 }), true);
  assert.equal(isVerticalExcelCell({ text: "开放产品", rowspan: 1, colspan: 1 }), false);
});

test("sheetWidth prefers column list", () => {
  assert.equal(sheetWidth({ columns: [{}, {}, {}], rows: [] }), 3);
});

test("cellsInRowOrder keeps merges and skips covered columns", () => {
  const row = {
    cells: [
      { c: 0, text: "序号", colspan: 1, rowspan: 2 },
      { c: 4, text: "冲突案件情况", colspan: 4, rowspan: 1 },
    ],
  };
  const cells = cellsInRowOrder(row, 8);
  assert.equal(cells.length, 5);
  assert.equal(cells[0].text, "序号");
  assert.equal(cells[0].rowspan, 2);
  assert.equal(cells[4].text, "冲突案件情况");
  assert.equal(cells[4].colspan, 4);
  assert.deepEqual(
    cells.map((cell) => cell.c),
    [0, 1, 2, 3, 4]
  );
});

test("rowCoveredColumns skips cells under a rowspan", () => {
  const rows = [
    {
      cells: [
        { c: 0, text: "序号", colspan: 1, rowspan: 2 },
        { c: 1, text: "标题", colspan: 1, rowspan: 1 },
      ],
    },
    {
      cells: [{ c: 1, text: "内容", colspan: 1, rowspan: 1 }],
    },
  ];
  const covered = rowCoveredColumns(rows, 2);
  assert.deepEqual([...covered[0]], []);
  assert.deepEqual([...covered[1]], [0]);
  const second = cellsInRowOrder(rows[1], 2, covered[1]);
  assert.equal(second.length, 1);
  assert.equal(second[0].text, "内容");
});

test("redactExcelCellText replaces originals without using document offsets", () => {
  const items = [
    { original_text: "杭州分行", redacted_text: "【机构2】", start: 100, end: 104 },
    { original_text: "杭州", redacted_text: "【地名1】", start: 100, end: 102 },
  ];
  assert.equal(redactExcelCellText("杭州分行", items), "【机构2】");
  assert.equal(redactExcelCellText("【机构2】", items), "【机构2】");
  assert.equal(redactExcelCellText("私募封闭式", items), "私募封闭式");
});

test("restore preview matches an existing token instead of stale original offsets", () => {
  const cell = { text: "【日期3】", start: 407, end: 412 };
  const items = [
    { id: "date-2", original_text: "2026-11-23", redacted_text: "【日期2】", start: 398, end: 408 },
    { id: "date-3", original_text: "2026-11-30", redacted_text: "【日期3】", start: 413, end: 423 },
  ];
  assert.deepEqual(
    redactedItemsForExcelCell(cell, items).map((item) => item.id),
    ["date-3"]
  );
});

test("excel leftover title text does not steal the applied cell highlight", () => {
  const items = [
    { id: "body", original_text: "杭州分行", redacted_text: "【机构2】", start: 20, end: 24 },
  ];
  const source = "标题杭州分行系列杭州分行客户";
  const redacted = "标题杭州分行系列【机构2】客户";
  const ranges = pairAppliedOccurrences(source, redacted, items);
  assert.equal(ranges.length, 1);
  assert.equal(ranges[0].item.id, "body");
  assert.equal(source.slice(ranges[0].start, ranges[0].end), "杭州分行");
  assert.equal(source.slice(ranges[0].start - 2, ranges[0].end + 2), "系列杭州分行客户");
});
