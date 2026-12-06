import assert from "node:assert/strict";
import test from "node:test";
import { SIDE_WIDTHS, clampSideWidth, dragSideWidth, loadSideWidths, saveSideWidths } from "./side-width.js";

function memoryStorage() {
  const data = new Map();
  return { getItem: (key) => data.get(key) ?? null, setItem: (key, value) => data.set(key, String(value)) };
}

test("widths stay inside each side's limits", () => {
  assert.equal(clampSideWidth("left", 50), SIDE_WIDTHS.left.min);
  assert.equal(clampSideWidth("right", 5000), SIDE_WIDTHS.right.max);
  assert.equal(clampSideWidth("right", undefined), SIDE_WIDTHS.right.initial);
});

test("the room left by the document pane caps the width", () => {
  assert.equal(clampSideWidth("right", 600, 450), 450);
});

test("dragging moves the left edge with the pointer and the right edge against it", () => {
  assert.equal(dragSideWidth("left", 260, 40), 300);
  assert.equal(dragSideWidth("right", 400, 40), 360);
  assert.equal(dragSideWidth("right", 400, -60), 460);
});

test("saved widths come back clamped", () => {
  const storage = memoryStorage();
  saveSideWidths({ left: 9999, right: 420 }, storage);
  assert.deepEqual(loadSideWidths(storage), { left: SIDE_WIDTHS.left.max, right: 420 });
});

test("broken storage falls back to the initial widths", () => {
  const storage = { getItem: () => "{oops", setItem() {} };
  assert.deepEqual(loadSideWidths(storage), { left: SIDE_WIDTHS.left.initial, right: SIDE_WIDTHS.right.initial });
});
