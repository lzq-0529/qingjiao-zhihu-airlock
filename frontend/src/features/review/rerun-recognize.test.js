import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

// Exercise the actual button handler, with its persistence/network boundaries
// replaced so no browser, account, or user's documents are needed.
const source = readFileSync(new URL("../../pages/redact-workbench.jsx", import.meta.url), "utf8");
const handler = source.slice(source.indexOf("  async function rerunRecognize(doc) {"), source.indexOf("  function persistableDocId(docId) {"));
const refreshHandler = source.slice(source.indexOf("  async function refreshRedactedPdf("), source.indexOf("  function updateItem("));

function harness({ confirmed = true, busy = false, pendingSave = false } = {}) {
  const calls = [];
  const doc = { id: "saved-doc", name: "sample.txt", sourceText: "原文", sourceFile: { type: "text" }, redactionMap: { items: [{ id: "manual", source: "manual" }], review_revision: 5 }, hasRecognitionSnapshot: true };
  const dependencies = {
    canManualReredact: () => true,
    recognizingRef: { current: new Set(busy ? [doc.id] : []) },
    askConfirm: async () => confirmed,
    persistableDocId: (id) => id,
    persistTimersRef: { current: pendingSave ? { [doc.id]: 1 } : {} },
    persistWorkspace: () => calls.push("save"),
    persistRunner: { idle: async () => calls.push("saved") },
    undoHistoryRef: { current: { clear: () => calls.push("clear-undo") } },
    setSelectionTool: () => {},
    setPdfPicks: () => {},
    setExcelPicks: () => {},
    setRegionEditing: () => {},
    pdfRefreshRef: { current: new Map([[doc.id, 123]]) },
    previewRevisionRef: { current: new Map([[doc.id, 7]]) },
    window: { clearTimeout: () => {} },
    markRecognizing: () => {},
    applyCachedRecognition: async () => { calls.push("cached"); return true; },
    runRecognize: async (target, options) => { calls.push({ target, options }); },
  };
  const run = new Function(...Object.keys(dependencies), `${handler}; return rerunRecognize;`)(...Object.values(dependencies));
  return { run, doc, calls, dependencies };
}

test("a preview requested before restart cannot restore the old manual map", async () => {
  const { run, doc, dependencies } = harness();
  let finishPreview;
  const preview = new Promise((resolve) => { finishPreview = resolve; });
  const writes = [];
  const previewDependencies = {
    ...dependencies,
    storedPdfOr: () => "original-file-bytes",
    documentsRef: { current: [doc] },
    recognizeOptions: () => ({ enable_ocr: false }),
    postJson: () => preview,
    patchDocument: (...args) => writes.push(args),
    addLog: (message) => { throw new Error(message); },
  };
  const refresh = new Function(...Object.keys(previewDependencies), `${refreshHandler}; return refreshRedactedPdf;`)(...Object.values(previewDependencies));
  const oldRefresh = refresh(doc.redactionMap, doc.id, { type: "docx", name: "sample.docx" }, 7);
  await run(doc);
  finishPreview({ redaction_map: doc.redactionMap, redacted_text: "old manual result", file_base64: "old" });
  await oldRefresh;
  assert.deepEqual(writes, [], "the old preview must not write its manual selections back");
  assert.equal(dependencies.pdfRefreshRef.current.has(doc.id), false);
});

test("restart runs fresh recognition even when a compatible snapshot exists", async () => {
  const { run, doc, calls } = harness();
  await run(doc);
  assert.equal(calls.includes("cached"), false, "restart must not reuse previous recognition results");
  const request = calls.find((call) => typeof call === "object");
  assert.equal(request?.target.id, doc.id);
  assert.equal(request?.options.force, true);
  assert.equal(request?.options.resetReview, true);
});

test("restart waits for an already in-flight save, even without a debounce timer", async () => {
  const { run, doc, calls } = harness();
  await run(doc);
  assert.ok(calls.indexOf("saved") >= 0);
  assert.ok(calls.indexOf("saved") < calls.indexOf("clear-undo"));
});

test("restart flushes a queued manual edit before requesting the reset", async () => {
  const { run, doc, calls } = harness({ pendingSave: true });
  await run(doc);
  assert.deepEqual(calls.slice(0, 2), ["save", "saved"]);
});

test("cancelled confirmation and busy documents keep the current review intact", async () => {
  for (const options of [{ confirmed: false }, { busy: true }]) {
    const { run, doc, calls } = harness(options);
    await run(doc);
    assert.deepEqual(calls, []);
  }
});

test("restart clears a stale 409 save conflict instead of re-flushing the conflicting edit", async () => {
  const calls = [];
  const doc = { id: "saved-doc", name: "法律文件test2.pdf", sourceText: "原文", sourceFile: { type: "pdf" }, redactionMap: { items: [], review_revision: 5 } };
  let discarded = [];
  let dismissed = [];
  let failures = { [doc.id]: { name: doc.name, message: "conflict" } };
  const deps = {
    canManualReredact: () => true,
    recognizingRef: { current: new Set() },
    askConfirm: async () => true,
    persistableDocId: (id) => id,
    persistTimersRef: { current: { [doc.id]: 99 } },
    persistLatestRef: { current: { [doc.id]: doc } },
    failedSaveIdsRef: { current: new Set([doc.id]) },
    lastSaveErrorRef: { current: { [doc.id]: Object.assign(new Error("conflict"), { status: 409 }) } },
    setSaveFailures: (fn) => { failures = fn(failures); },
    toast: (arg) => dismissed.push(arg),
    saveJournal: { discard: async (id) => discarded.push(id) },
    persistWorkspace: () => calls.push("save"),
    persistRunner: { idle: async () => calls.push("saved") },
    undoHistoryRef: { current: { clear: () => calls.push("clear-undo") } },
    setSelectionTool: () => {},
    setPdfPicks: () => {},
    setExcelPicks: () => {},
    setRegionEditing: () => {},
    pdfRefreshRef: { current: new Map() },
    previewRevisionRef: { current: new Map() },
    window: { clearTimeout: () => {} },
    markRecognizing: () => {},
    runRecognize: async (target, options) => { calls.push({ target, options }); },
  };
  const run = new Function(...Object.keys(deps), `${handler}; return rerunRecognize;`)(...Object.values(deps));
  await run(doc);
  assert.equal(calls.includes("save"), false, "conflicting stale save must not be flushed before reset");
  assert.deepEqual(discarded, [doc.id]);
  assert.equal(deps.failedSaveIdsRef.current.has(doc.id), false);
  assert.equal(deps.lastSaveErrorRef.current[doc.id], undefined);
  assert.equal(failures[doc.id], undefined);
  assert.ok(dismissed.some((entry) => entry.id === `save-${doc.id}` && entry.dismiss));
  const req = calls.find((c) => typeof c === "object");
  assert.equal(req?.options?.resetReview, true);
});
