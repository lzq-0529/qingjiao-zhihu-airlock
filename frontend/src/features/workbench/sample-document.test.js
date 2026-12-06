import test from "node:test";
import assert from "node:assert/strict";
import { SAMPLE_REDACTION, SAMPLE_TEXT } from "./sample-document.js";
import { pointSlice, redactBySpans } from "../review/span-contract.js";
import { recognitionReviewPatch } from "../review/review-state.js";

test("the built-in sample result still matches the sample text", () => {
  const items = SAMPLE_REDACTION.redaction_map.items;
  assert.ok(items.length > 0);
  for (const item of items) {
    assert.equal(pointSlice(SAMPLE_TEXT, item.start, item.end), item.original_text, item.id);
  }
  assert.equal(redactBySpans(SAMPLE_TEXT, items), SAMPLE_REDACTION.redacted_text);
  assert.equal(SAMPLE_REDACTION.redaction_map.statistics.total, items.length);
});

test("the sample opens awaiting review with the first field selected", () => {
  const patch = recognitionReviewPatch({ redactionMap: null, hints: [] }, SAMPLE_REDACTION);
  assert.equal(patch.redactionMap, SAMPLE_REDACTION.redaction_map);
  assert.equal(patch.selectedId, SAMPLE_REDACTION.redaction_map.items[0].id);
  assert.ok(patch.redactionMap.items.every((item) => item.confirmed === false));
});
