import test from "node:test";
import assert from "node:assert/strict";
import {
  boxesEqual,
  moveBBox,
  normalizeBBox,
  resizeBBox,
} from "./pdf-box-edit.js";

test("normalizeBBox sorts corners and rejects tiny boxes", () => {
  assert.deepEqual(normalizeBBox([0.4, 0.4, 0.1, 0.2]), [0.1, 0.2, 0.4, 0.4]);
  assert.equal(normalizeBBox([0.1, 0.1, 0.101, 0.101]), null);
});

test("moveBBox keeps size and stays on the page", () => {
  assert.deepEqual(moveBBox([0.1, 0.1, 0.3, 0.2], 0.05, 0.1), [0.15, 0.2, 0.35, 0.3]);
  assert.deepEqual(moveBBox([0.8, 0.8, 0.95, 0.95], 0.2, 0.2), [0.85, 0.85, 1, 1]);
});

test("resizeBBox grows from the southeast handle", () => {
  assert.deepEqual(
    resizeBBox([0.2, 0.2, 0.4, 0.4], "se", { x: 0.55, y: 0.6 }),
    [0.2, 0.2, 0.55, 0.6]
  );
});

test("boxesEqual tolerates tiny float noise", () => {
  assert.equal(boxesEqual([0.1, 0.2, 0.3, 0.4], [0.1, 0.2, 0.3, 0.4000001]), true);
  assert.equal(boxesEqual([0.1, 0.2, 0.3, 0.4], [0.1, 0.2, 0.35, 0.4]), false);
});
