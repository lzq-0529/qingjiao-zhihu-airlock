import test from "node:test";
import assert from "node:assert/strict";
import { pdfPreviewFailure } from "./pdf-preview-error.js";

test("module worker failures request a page refresh without exposing internal URLs", () => {
  const failure = pdfPreviewFailure(new Error('Setting up fake worker failed: Failed to fetch dynamically imported module: https://example.test/assets/pdf.worker.min-x.mjs'));
  assert.equal(failure.reloadPage, true);
  assert.doesNotMatch(failure.title + failure.detail, /example[.]test|fake worker|assets\//);
});

test("document/network failures can retry only the preview", () => {
  assert.equal(pdfPreviewFailure(new Error("Unexpected server response (503)")).reloadPage, false);
  assert.equal(pdfPreviewFailure(new Error("Invalid PDF structure")).reloadPage, false);
});
