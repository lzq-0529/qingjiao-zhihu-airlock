import test from "node:test";
import assert from "node:assert/strict";
import { BLOB_KEYS, GRID_KEYS, documentBytesUrl, gridKeysFor, hasLoadedBlobs, mergeBlobs, mergeSheetBytes, pickBlobs } from "./document-blobs.js";

test("pickBlobs keeps only non-empty byte carriers", () => {
  const picked = pickBlobs({
    name: "合同.pdf",
    type: "pdf",
    originalBase64: "AAA",
    redactedBase64: "",
    previewPdf: "BBB",
  });
  assert.deepEqual(picked, { originalBase64: "AAA", previewPdf: "BBB" });
});

test("pickBlobs tolerates a missing sourceFile", () => {
  assert.deepEqual(pickBlobs(undefined), {});
});

test("mergeBlobs fills gaps without overwriting newer bytes", () => {
  const merged = mergeBlobs(
    { name: "合同.pdf", redactedPreviewPdf: "fresh" },
    { originalBase64: "AAA", redactedPreviewPdf: "stale" }
  );
  assert.equal(merged.name, "合同.pdf");
  assert.equal(merged.originalBase64, "AAA");
  assert.equal(merged.redactedPreviewPdf, "fresh", "a redaction that finished first wins");
});

test("every blob key the boot payload drops can be fetched back", () => {
  const sourceFile = Object.fromEntries(BLOB_KEYS.map((key) => [key, `bytes-${key}`]));
  assert.deepEqual(pickBlobs(sourceFile), sourceFile);
  assert.deepEqual(mergeBlobs({}, pickBlobs(sourceFile)), sourceFile);
});

test("Excel grids arrive with the bytes and fill the empty markers the boot payload keeps", () => {
  const workbook = { sheets: [{ name: "名单", rows: [] }] };
  const picked = pickBlobs({ originalBase64: "AAA", workbook, redactedWorkbook: null, previewHtml: "<table>" });
  assert.deepEqual(picked, { originalBase64: "AAA", workbook });
  const merged = mergeBlobs({ type: "xlsx", redactedWorkbook: null }, picked);
  assert.equal(merged.workbook, workbook);
  assert.equal(merged.originalBase64, "AAA");
});

test("a document asks only for the grids its preview draws", () => {
  assert.deepEqual(gridKeysFor({ type: "xlsx" }), ["workbook"]);
  assert.deepEqual(gridKeysFor({ type: "restore-preview" }), GRID_KEYS);
  assert.equal(documentBytesUrl("a b", { type: "xlsx" }), "/api/documents/a%20b?views=workbook&sheet=0");
  assert.equal(documentBytesUrl("a b", { type: "xlsx" }, { sheetIndex: 3 }), "/api/documents/a%20b?views=workbook&sheet=3");
  assert.equal(
    documentBytesUrl("d1", { type: "restore-preview" }),
    "/api/documents/d1?views=workbook,redactedWorkbook",
  );
});

test("a later sheet response fills that grid without dropping the other sheet names", () => {
  const merged = mergeSheetBytes(
    {
      type: "xlsx",
      originalBase64: "AAA",
      workbook: { sheetNames: ["封面", "名单"], sheets: [{ name: "封面", rows: [{ cells: [] }] }, { name: "名单" }] },
    },
    { workbook: { sheetNames: ["封面", "名单"], sheets: [{ name: "名单", rows: [{ cells: [{ start: 4, end: 8 }] }] }] }, originalBase64: "STALE" },
    1,
  );
  assert.equal(merged.originalBase64, "AAA");
  assert.equal(merged.workbook.sheets.length, 2);
  assert.equal(merged.workbook.sheets[1].rows[0].cells[0].start, 4);
});

test("hasLoadedBlobs only treats blobUrls as sufficient for stored PDFs, not Excel or Office files", () => {
  const blobUrls = { originalBase64: "/api/documents/d1/blobs/originalBase64?v=1" };
  assert.equal(hasLoadedBlobs({ type: "pdf", blobUrls }), true);
  assert.equal(hasLoadedBlobs({ type: "xlsx", workbook: null, blobUrls }), false);
  assert.equal(hasLoadedBlobs({ type: "xlsx", workbook: { sheets: [] }, originalBase64: "AAA", blobUrls }), true);
  assert.equal(hasLoadedBlobs({ type: "docx", blobUrls }), false);
  assert.equal(hasLoadedBlobs({ type: "pptx", blobUrls }), false);
  assert.equal(
    hasLoadedBlobs({
      type: "docx",
      redactedName: "合同_脱敏.docx",
      highlightVersion: "pastel-fill-v2",
      blobUrls: {
        officeSourcePdf: "/api/documents/d1/blob/officeSourcePdf?v=1",
        officeRedactedPdf: "/api/documents/d1/blob/officeRedactedPdf?v=1",
      },
    }),
    true
  );
  assert.equal(hasLoadedBlobs({ type: "restore-preview", name: "还原.txt" }), true);
  assert.equal(hasLoadedBlobs({ type: "image", blobUrls }), false);
  assert.equal(hasLoadedBlobs({ type: "image", blobUrls: { ocrPdfBase64: "/api/documents/d1/blob/ocrPdfBase64?v=1" } }), true);
  assert.equal(hasLoadedBlobs({ type: "docx", originalBase64: "AAA", blobUrls }), true);
});

