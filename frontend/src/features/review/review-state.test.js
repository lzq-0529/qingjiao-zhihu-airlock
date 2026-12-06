import test from "node:test";
import assert from "node:assert/strict";
import { fileQueueStatus } from "../documents/file-queue-state.js";
import {
  confirmAllReviewPatch,
  recognitionReviewPatch,
  reviewHintsPatch,
} from "./review-state.js";

const item = (confirmed = false) => ({
  id: "phone-1",
  entity_type: "PHONE",
  original_text: "13800138000",
  redacted_text: "【电话1】",
  confirmed,
});

const hint = (confirmed = false) => ({
  id: "hint-1",
  entity_type: "EMPTY_FIELD",
  source: "empty-field-hint",
  confirmed,
});

test("confirm all updates fields and hints in one review revision", () => {
  const doc = {
    redactionMap: { items: [item(false)], review_revision: 3 },
    hints: [hint(false)],
  };
  const patch = confirmAllReviewPatch(doc);
  assert.equal(patch.redactionMap.review_revision, 4);
  assert.equal(patch.redactionMap.items[0].confirmed, true);
  assert.equal(patch.hints[0].confirmed, true);
  assert.deepEqual(
    fileQueueStatus({ ...doc, ...patch }, new Set()),
    { kind: "done", label: "已脱敏" }
  );
});

test("hint decisions also advance the shared review revision", () => {
  const doc = {
    redactionMap: { items: [item(false)], review_revision: 6 },
    hints: [hint(false)],
  };
  const patch = reviewHintsPatch(doc, [hint(true)]);
  assert.equal(patch.redactionMap.review_revision, 7);
  assert.equal(patch.hints[0].confirmed, true);
});

test("a late recognition response cannot empty the confirmed results", () => {
  const reviewed = {
    selectedId: "phone-1",
    redactionMap: { items: [item(true)], review_revision: 2 },
    hints: [hint(true)],
  };
  const stalePayload = {
    redaction_map: { items: [item(false)], review_revision: 1 },
    redaction_hints: [hint(false)],
  };
  const patch = recognitionReviewPatch(reviewed, stalePayload);
  assert.equal(patch.redactionMap.items[0].confirmed, true);
  assert.equal(patch.hints[0].confirmed, true);
});

test("a re-recognition replaces a map reviewed before it was requested", () => {
  const reviewed = { redactionMap: { items: [item(true)], review_revision: 9 }, hints: [] };
  const fresh = { redaction_map: { items: [item(false), item(false)], review_revision: 0 }, redaction_hints: [] };
  assert.equal(recognitionReviewPatch(reviewed, fresh, 9).redactionMap.items.length, 2);
});

test("edits made while a re-recognition runs are kept", () => {
  const edited = { redactionMap: { items: [item(true)], review_revision: 10 }, hints: [] };
  const fresh = { redaction_map: { items: [item(false), item(false)], review_revision: 0 }, redaction_hints: [] };
  assert.equal(recognitionReviewPatch(edited, fresh, 9).redactionMap.items.length, 1);
});

test("an equally current recognition response can add new proposals", () => {
  const current = {
    redactionMap: { items: [item(true)], review_revision: 2 },
    hints: [],
  };
  const incoming = {
    redaction_map: {
      items: [item(true), { ...item(false), id: "phone-2", original_text: "13900139000" }],
      review_revision: 2,
    },
    redaction_hints: [],
  };
  assert.equal(recognitionReviewPatch(current, incoming).redactionMap.items.length, 2);
});
