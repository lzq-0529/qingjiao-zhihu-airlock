import test from "node:test";
import assert from "node:assert/strict";

import {
  isPdfLink,
  isStoredPdf,
  originalPdfSource,
  pdfSourceAvailable,
  redactedPdfSource,
  requestPdfBytes,
} from "./pdf-source.js";

const link = "/api/documents/d1/blob/originalBase64?v=1-2";

test("a saved PDF is read on the server, while an image's OCR PDF always travels", () => {
  assert.equal(requestPdfBytes({ type: "pdf" }, true, "JVBER"), "");
  assert.equal(requestPdfBytes({ type: "pdf" }, false, "JVBER"), "JVBER");
  const ocr = { type: "pdf", ocrPdfBase64: "OCR", originalBase64: "OCR" };
  assert.equal(isStoredPdf(ocr, true), false);
  assert.equal(requestPdfBytes(ocr, true, "OCR"), "OCR");
  const storedImage = { type: "image", blobUrls: { ocrPdfBase64: "/api/documents/d1/blob/ocrPdfBase64?v=1" } };
  assert.equal(isStoredPdf(storedImage, true), true);
  assert.equal(pdfSourceAvailable(storedImage, true), true);
  assert.equal(requestPdfBytes(storedImage, true, ""), "");
  assert.equal(originalPdfSource(storedImage), "/api/documents/d1/blob/ocrPdfBase64?v=1");
});

test("a stored PDF is available through its link alone", () => {
  assert.equal(pdfSourceAvailable({ type: "pdf", blobUrls: { originalBase64: link } }, true), true);
  assert.equal(pdfSourceAvailable({ type: "pdf", blobUrls: { originalBase64: link } }, false), false);
  assert.equal(pdfSourceAvailable({ type: "pdf" }, true), false);
  assert.equal(pdfSourceAvailable({ type: "docx", originalBase64: "UEsD" }, true), true);
});

test("previews prefer bytes held in the browser, then the stored links", () => {
  assert.equal(originalPdfSource({ type: "pdf", originalBase64: "JVBER", blobUrls: { originalBase64: link } }), "JVBER");
  assert.equal(originalPdfSource({ type: "pdf", blobUrls: { originalBase64: link } }), link);
  assert.equal(originalPdfSource({ type: "image", ocrPdfBase64: "OCR", blobUrls: { originalBase64: link } }), "OCR");
  assert.equal(redactedPdfSource({ redactedPreviewPdf: "FRESH", blobUrls: { redactedPreviewPdf: "/api/p" } }), "FRESH");
  assert.equal(redactedPdfSource({ blobUrls: { redactedPreviewPdf: "/api/p", redactedBase64: "/api/r" } }), "/api/p");
  assert.equal(isPdfLink(link), true);
  assert.equal(isPdfLink("JVBERi0xLjc"), false);
});
