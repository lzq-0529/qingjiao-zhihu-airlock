import test from "node:test";
import assert from "node:assert/strict";
import { documentBytesUrl } from "./document-blobs.js";
import { isSpreadsheetFile, mergeLoadedSheet, mergeSheetForDocument, missingSheetViews, requestSheetOnce, sheetPreviewUrl } from "./sheet-loading.js";

const grid = (name, text) => ({ name, rows: [{ cells: [{ c: 0, text, start: 0, end: text.length }] }] });
const manifest = { sheetNames: ["First", "Second"], sheets: [{ name: "First" }, { name: "Second" }] };
const response = (index, text) => ({ workbook: { ...manifest, activeSheet: index, sheets: [grid(manifest.sheetNames[index], text)] } });

test("sheet requests contain only grids and initial bytes do not duplicate them", () => {
  assert.equal(sheetPreviewUrl("a b", 1, ["workbook"]), "/api/documents/a%20b/sheets/1?views=workbook");
  assert.equal(documentBytesUrl("a b", { type: "xlsx" }, { grids: false }), "/api/documents/a%20b?views=none");
  assert.equal(isSpreadsheetFile({ type: "restore-preview", name: "restored.xlsx" }), true);
  assert.equal(isSpreadsheetFile({ type: "restore-preview", name: "restored.pdf" }), false);
  assert.deepEqual(missingSheetViews({ type: "restore-preview", workbook: manifest }, 1), ["workbook", "redactedWorkbook"]);
  assert.deepEqual(missingSheetViews({ type: "xlsx", workbook: { sheets: [{ rows: [] }] } }, 0), []);
});

test("switching away and back shares the pending request and retains both results", async () => {
  const pending = new Map();
  let finishFirst;
  let calls = 0;
  let file = { type: "xlsx", workbook: manifest };
  const firstRequest = () => { calls++; return new Promise((resolve) => { finishFirst = resolve; }); };
  const apply = (index) => (bytes) => { file = mergeLoadedSheet(file, bytes, index); };
  const first = requestSheetOnce(pending, "doc:0", firstRequest, apply(0));
  await requestSheetOnce(pending, "doc:1", () => response(1, "second"), apply(1));
  const again = requestSheetOnce(pending, "doc:0", firstRequest, apply(0));
  assert.equal(first, again);
  finishFirst(response(0, "first"));
  await again;
  assert.equal(calls, 1);
  assert.equal(pending.size, 0);
  assert.deepEqual(file.workbook.sheets.map((sheet) => sheet.rows[0].cells[0].text), ["first", "second"]);
});

test("failed requests release their key and can be explicitly retried", async () => {
  const pending = new Map();
  await assert.rejects(requestSheetOnce(pending, "doc:1", () => { throw new Error("offline"); }, () => {}), /offline/);
  assert.equal(pending.size, 0);
  let result;
  await requestSheetOnce(pending, "doc:1", () => response(1, "recovered"), (value) => { result = value; });
  assert.equal(result.workbook.sheets[0].rows[0].cells[0].text, "recovered");
});

test("late sheet responses never overwrite a newer loaded revision", () => {
  const file = { type: "xlsx", workbook: { ...manifest, sheets: [grid("First", "fresh"), { name: "Second" }] } };
  const merged = mergeLoadedSheet(file, response(0, "stale"), 0);
  assert.equal(merged.workbook.sheets[0].rows[0].cells[0].text, "fresh");
});

test("a late sheet response from before source replacement cannot enter the new document", async () => {
  let finish;
  let doc = { id: "same-doc", sourceEpoch: 1, sourceFile: { type: "xlsx", workbook: manifest } };
  const pending = requestSheetOnce(new Map(), "same-doc:1:0", () => new Promise((resolve) => { finish = resolve; }), (bytes) => {
    const patch = mergeSheetForDocument(doc, bytes, 0, 1);
    if (patch) doc = { ...doc, ...patch };
  });
  await Promise.resolve();
  doc = { ...doc, sourceEpoch: 2, sourceFile: { type: "xlsx", workbook: manifest } };
  finish(response(0, "old original"));
  await pending;
  assert.equal(doc.sourceFile.workbook.sheets[0].rows, undefined);
  const fresh = mergeSheetForDocument(doc, response(0, "new original"), 0, 2);
  assert.equal(fresh.sourceFile.workbook.sheets[0].rows[0].cells[0].text, "new original");
});
