import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { transformSync } from "esbuild";
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";

// Render the real toolbar fragment so a passive failure badge cannot masquerade
// as a working retry control. Only network/state boundaries are replaced.
const source = readFileSync(new URL("../../pages/redact-workbench.jsx", import.meta.url), "utf8");
const start = source.indexOf("                    {(restoreBusy || sourceFile?.previewPending");
assert(start >= 0, "preview status toolbar exists");
const markup = source.slice(start, source.indexOf("\n                  </div>", start));
const compiled = transformSync(`function renderStatus(scope) {
  const { recognizeBusy, activeJobPaused = false, activeJobProgress = null, restoreBusy, sourceFile, activeDoc, isRestorePreview,
    redactionMap, processing, scheduleRedactedPdfRefresh, RefreshCw, TriangleAlert } = scope;
  return <>${markup}</>;
}; module.exports = renderStatus;`, { loader: "jsx", format: "cjs" }).code;
const module = { exports: {} };
new Function("React", "module", compiled)(React, module);

function findButton(node) {
  if (!React.isValidElement(node)) return null;
  if (node.type === "button") return node;
  return React.Children.toArray(node.props.children).map(findButton).find(Boolean) || null;
}
function status(overrides = {}) {
  const calls = [];
  const redactionMap = { items: [{ source: "manual", original_text: "人工保留的字段" }], review_revision: 7 };
  const sourceFile = { type: "pdf", name: "review.pdf", previewRefreshError: "服务暂时不可用" };
  const scope = {
    recognizeBusy: false, restoreBusy: false, isRestorePreview: false, processing: false,
    activeDoc: { id: "review" }, sourceFile, redactionMap,
    scheduleRedactedPdfRefresh: (...args) => calls.push(args),
    RefreshCw: () => React.createElement("svg", { "aria-hidden": true }),
    TriangleAlert: () => React.createElement("svg", { "aria-hidden": true }),
    ...overrides,
  };
  return { element: module.exports(scope), scope, calls };
}

test("layout failure offers a refresh control that retries the current map", () => {
  const { element, scope, calls } = status();
  const button = findButton(element);
  assert(button, "版式更新失败 must expose a retry button");
  assert.equal(button.props["aria-label"], "重试版式更新");
  button.props.onClick();
  assert.deepEqual(calls, [[scope.redactionMap, scope.sourceFile, scope.activeDoc.id]]);
  assert.match(renderToStaticMarkup(element), /版式更新失败/);
});

test("layout retry does not appear during processing or for recognition failures", () => {
  for (const overrides of [
    { recognizeBusy: true }, { restoreBusy: true },
    { sourceFile: { previewPending: true } },
    { sourceFile: {}, activeDoc: { recognitionError: "识别失败" } },
  ]) assert.equal(findButton(status(overrides).element), null);
});

test("refresh control is disabled without a map or during a blocking operation", () => {
  assert.equal(findButton(status({ redactionMap: null }).element).props.disabled, true);
  assert.equal(findButton(status({ processing: true }).element).props.disabled, true);
  assert.equal(findButton(status({ isRestorePreview: true }).element), null);
});

const schedulerSource = source.slice(source.indexOf("  function scheduleRedactedPdfRefresh("), source.indexOf("  async function ensureOfficeHighlights("));
const refreshSource = source.slice(source.indexOf("  async function refreshRedactedPdf("), source.indexOf("  function updateItem("));

function refreshHarness(type) {
  const map = {
    items: [{ id: "manual", original_text: "Alice", source: "manual", confirmed: true }],
    regions: [{ id: "manual-box" }], exclusions: [{ start: 9, end: 12 }],
    locked_types: ["PERSON"], review_revision: 7,
  };
  const doc = { id: "review", sourceText: "Alice: 13800138000", redactionMap: map,
    sourceFile: { type, name: `review.${type}`, originalBase64: "original-bytes", redactionMode: "blackout" } };
  const timers = new Map();
  const requests = [];
  let timerId = 0;
  async function request(path, body) {
    requests.push({ path, body });
    if (requests.length === 1) throw new Error("服务暂时不可用");
    return { filename: `redacted.${type}`, file_base64: "rendered-bytes", redacted_text: "masked", rendered_map_revision: 7 };
  }
  const dependencies = {
    activeDoc: doc, sourceFile: doc.sourceFile,
    pdfRefreshRef: { current: new Map() }, previewRevisionRef: { current: new Map() },
    documentsRef: { current: [doc] }, hasPdfSource: () => true,
    persistableDocId: id => id, storedPdfOr: (_file, _id, bytes) => bytes,
    recognizeOptions: () => ({ enable_ocr: false }),
    window: { setTimeout: fn => { timers.set(++timerId, fn); return timerId; }, clearTimeout: id => timers.delete(id) },
    patchDocument: (_id, updater) => Object.assign(doc, updater(doc)),
    postJson: request,
    finishHeavy: async (_id, kind, body, apply) => apply(await request(kind, body)),
    addLog: () => {},
  };
  const schedule = new Function(...Object.keys(dependencies), `${schedulerSource}\n${refreshSource};return scheduleRedactedPdfRefresh;`)(...Object.values(dependencies));
  async function flush() {
    const pending = [...timers.values()]; timers.clear(); pending.forEach(fn => fn());
    await new Promise(resolve => setImmediate(resolve));
  }
  return { doc, map, requests, timers, schedule, flush };
}

for (const type of ["pdf", "docx", "pptx", "xlsx"]) {
  test(`${type}: failed generation can retry without losing manual review`, async () => {
    const h = refreshHarness(type);
    h.schedule(h.map, h.doc.sourceFile, h.doc.id);
    await h.flush();
    assert.equal(h.doc.sourceFile.previewRefreshError, "服务暂时不可用");
    const { element } = status({ activeDoc: h.doc, sourceFile: h.doc.sourceFile,
      redactionMap: h.map, scheduleRedactedPdfRefresh: h.schedule });
    const button = findButton(element);
    assert.match(renderToStaticMarkup(element), /title="版式更新失败：服务暂时不可用（点击重试）"/);
    button.props.onClick(); button.props.onClick();
    assert.equal(h.doc.sourceFile.previewPending, true);
    assert.equal(h.doc.sourceFile.previewRefreshError, "");
    assert.equal(h.timers.size, 1, "rapid clicks must coalesce into one regeneration");
    await h.flush();
    assert.equal(h.requests.length, 2, "one failed generation, one successful retry");
    assert.equal(h.requests[1].path, type === "pdf" ? "export-redacted-pdf" : `/api/export-redacted-${type}`);
    assert.equal(h.requests[1].body.redaction_map, h.map);
    assert.equal(h.requests[1].body.preview, true);
    assert.equal(h.doc.redactionMap, h.map, "manual fields, regions, exclusions and locks stay intact");
    assert.equal(h.doc.sourceFile.previewRefreshError, "");
    assert.equal(h.doc.sourceFile.previewPending, false);
    assert.equal(h.doc.sourceFile.redactedBase64, "rendered-bytes");
  });
}
