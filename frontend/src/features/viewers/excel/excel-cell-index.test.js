import test from "node:test";
import assert from "node:assert/strict";
import { createExcelItemIndex } from "./excel-cell-index.js";
import { appliedItems } from "../../review/entity-ranges.js";
import { redactedItemsForExcelCell } from "./excel-grid.js";

function rng(seed) {
  let state = seed >>> 0;
  return () => {
    state = (state * 1664525 + 1013904223) >>> 0;
    return state / 2 ** 32;
  };
}

function naiveOverlapping(cell, items) {
  const cellStart = Number(cell?.start);
  const cellEnd = Number(cell?.end);
  if (!Number.isFinite(cellStart) || !Number.isFinite(cellEnd)) return [];
  return appliedItems(items)
    .filter((item) => item.start < cellEnd && item.end > cellStart)
    .sort((left, right) => left.start - right.start);
}

function randomCase(random) {
  const pick = (list) => list[Math.floor(random() * list.length)];
  const tokens = [
    ...Array.from({ length: 12 }, (_, index) => `{{人名_${String(index + 1).padStart(4, "0")}}}`),
    ...Array.from({ length: 4 }, (_, index) => `【电话${index + 1}】`),
    "***",
    "张*",
    "{{机构_0001}}x",
  ];
  const originals = ["张三", "李四", "13800138000", "北京星河", "王五", "  ", ""];
  const items = Array.from({ length: 80 }, (_, index) => {
    const start = Math.floor(random() * 600);
    const long = random() < 0.03;
    const item = {
      id: `e${index}`,
      original_text: pick(originals),
      redacted_text: random() < 0.05 ? "" : pick(tokens),
      start,
      end: start + (long ? 5000 : 1 + Math.floor(random() * 12)),
    };
    if (random() < 0.03) item.start = undefined;
    if (random() < 0.03) item.redacted_text = item.original_text;
    return item;
  });
  const cells = Array.from({ length: 120 }, () => {
    const start = Math.floor(random() * 620);
    const parts = Array.from({ length: Math.floor(random() * 5) }, () =>
      random() < 0.6 ? pick(tokens) : pick(["，", "{", "{{", "}}", "【", "备注", "张三", " "]),
    );
    const cell = { start, end: start + Math.floor(random() * 30), text: parts.join("") };
    if (random() < 0.03) cell.start = undefined;
    return cell;
  });
  return { items, cells };
}

test("the index returns exactly what scanning every item returned", () => {
  for (let seed = 1; seed <= 60; seed += 1) {
    const { items, cells } = randomCase(rng(seed));
    const index = createExcelItemIndex(items);
    const usable = appliedItems(items);
    assert.equal(index.size, usable.length);
    for (const cell of cells) {
      assert.deepStrictEqual(index.overlapping(cell), naiveOverlapping(cell, items), `seed ${seed} overlap`);
      assert.deepStrictEqual(index.redacted(cell), redactedItemsForExcelCell(cell, usable), `seed ${seed} redacted`);
    }
  }
});

test("repeated placeholders in one cell pair with items in the same order as before", () => {
  const items = [
    { id: "b", original_text: "李四", redacted_text: "{{人名_0001}}", start: 40, end: 42 },
    { id: "a", original_text: "李四", redacted_text: "{{人名_0001}}", start: 10, end: 12 },
    { id: "c", original_text: "13800138000", redacted_text: "【电话1】", start: 20, end: 31 },
  ];
  const cell = { start: 0, end: 60, text: "{{人名_0001}} 与 {{人名_0001}}，电话【电话1】" };
  const index = createExcelItemIndex(items);
  assert.deepStrictEqual(index.redacted(cell), redactedItemsForExcelCell(cell, appliedItems(items)));
  assert.deepStrictEqual(index.redacted(cell).map((item) => item.id), ["a", "b", "c"]);
});

test("a large sheet is answered without scanning every item per cell", () => {
  const items = Array.from({ length: 9000 }, (_, index) => ({
    id: `e${index}`,
    original_text: `张${index}`,
    redacted_text: `{{人名_${String(index).padStart(5, "0")}}}`,
    start: index * 10,
    end: index * 10 + 2,
  }));
  const cells = Array.from({ length: 40000 }, (_, index) => ({
    start: index * 2.25,
    end: index * 2.25 + 2,
    text: index % 4 ? "普通文字" : `{{人名_${String(index / 4).padStart(5, "0")}}}`,
  }));
  const index = createExcelItemIndex(items);
  const started = Date.now();
  let found = 0;
  for (const cell of cells) found += index.redacted(cell).length + index.overlapping(cell).length;
  assert.ok(found > 0);
  assert.ok(Date.now() - started < 2000, `took ${Date.now() - started}ms`);
});
