import test from "node:test";
import assert from "node:assert/strict";
import { fileQueueStatus, isChatOnlyUpload, summarizeQueue } from "./file-queue-state.js";

test("files added from chat stay out of the redaction list until they are redacted", () => {
  assert.equal(isChatOnlyUpload({ id: "a", origin: "chat", redactionMap: null }), true);
  assert.equal(isChatOnlyUpload({ id: "b", origin: "chat", redactionMap: { items: [] } }), false);
  assert.equal(isChatOnlyUpload({ id: "c", redactionMap: null }), false);
});

test("recognised documents are redacted without confirming each field", () => {
  const doc = { id: "doc-1", redactionMap: { items: [{ id: "a", confirmed: false }, { id: "b", confirmed: true }] } };
  assert.deepEqual(fileQueueStatus(doc, new Set()), { kind: "done", label: "已脱敏" });
});

test("unapplied page regions are reported as open suggestions", () => {
  const doc = { id: "doc-1", redactionMap: { items: [], regions: [{ id: "r1", confirmed: false }, { id: "r2", confirmed: true }] } };
  assert.deepEqual(fileQueueStatus(doc, new Set()), { kind: "review", label: "1 条建议" });
});

test("a file still being uploaded is not reported as already being redacted", () => {
  const stub = { id: "uploading_1", uploading: true };
  assert.deepEqual(fileQueueStatus(stub, new Set()), { kind: "upload", label: "上传中" });
  assert.equal(summarizeQueue([stub], new Set()).uploading, 1);
});

test("queue summary separates open suggestions from unprocessed files", () => {
  const summary = summarizeQueue(
    [
      { id: "review", redactionMap: { items: [], regions: [{ confirmed: false }] } },
      { id: "done", redactionMap: { items: [{ confirmed: false }] } },
      { id: "pending", redactionMap: null },
    ],
    new Set(),
  );
  assert.deepEqual(summary, {
    uploading: 0,
    recognizing: 0,
    paused: 0,
    review: 1,
    done: 1,
    failed: 0,
    pending: 1,
  });
});

test("paused jobs report paused status separately from recognizing", () => {
  const doc = { id: "p1", redactionMap: null };
  const recognizing = new Set(["p1"]);
  const jobs = { p1: { status: "paused" } };
  assert.deepEqual(fileQueueStatus(doc, recognizing, jobs), { kind: "paused", label: "已暂停" });
  const summary = summarizeQueue([doc], recognizing, jobs);
  assert.equal(summary.paused, 1);
  assert.equal(summary.recognizing, 0);
});

test("a file whose redaction failed is reported as failed, not as waiting", () => {
  const failed = { id: "f", redactionMap: null, recognitionError: "model unavailable" };
  assert.deepEqual(fileQueueStatus(failed, new Set()), { kind: "error", label: "脱敏失败", title: "脱敏失败：model unavailable" });
  assert.equal(summarizeQueue([failed], new Set()).failed, 1);
  assert.equal(summarizeQueue([failed], new Set()).pending, 0);
  const rerunFailed = { id: "g", redactionMap: { items: [] }, recognitionError: "timeout" };
  assert.equal(fileQueueStatus(rerunFailed, new Set()).kind, "done");
});
