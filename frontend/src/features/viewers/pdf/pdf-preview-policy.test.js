import test from "node:test";
import assert from "node:assert/strict";

import { originalPdfSource } from "./pdf-source.js";
import {
  pdfLiveMask,
  redactedPreviewText,
  requiresOriginalPdfPreview,
  shouldUseLivePdfLayer,
  usesLivePdfRedactionPreview,
} from "./pdf-preview-policy.js";

test("recognized PDFs never fall back to Markdown text when binary preview is missing", () => {
  const redactionMap = {
    redaction_mode: "black_box",
    items: [{ id: "ORGANIZATION_0001" }],
  };

  assert.equal(
    requiresOriginalPdfPreview({
      kind: "pdf",
      isRestorePreview: false,
      redactionMap,
    }),
    true
  );
  assert.equal(
    redactedPreviewText({
      kind: "pdf",
      isRestorePreview: false,
      redactionMap,
      showRedactedPreview: true,
      redactedText: "## 标题\n{{机构_0001}}",
    }),
    ""
  );
});

test("non-PDF previews may still use their structured text view", () => {
  assert.equal(
    redactedPreviewText({
      kind: "docx",
      isRestorePreview: false,
      redactionMap: { items: [] },
      showRedactedPreview: true,
      redactedText: "{{机构_0001}}",
    }),
    "{{机构_0001}}"
  );
});

test("recognized PDFs use the stable original pages for an instant live redaction preview", () => {
  const sourceFile = {
    type: "pdf",
    originalBase64: "original-pdf",
    redactedPreviewPdf: "rendered-pdf",
    previewPending: true,
  };
  const redactionMap = {
    redaction_mode: "black_box",
    items: [{ id: "PHONE_0001" }],
  };

  assert.equal(originalPdfSource(sourceFile), "original-pdf");
  assert.equal(
    usesLivePdfRedactionPreview({
      kind: "pdf",
      isRestorePreview: false,
      redactionMap,
      sourceFile,
    }),
    true
  );
  assert.equal(
    usesLivePdfRedactionPreview({
      kind: "pdf",
      isRestorePreview: true,
      redactionMap,
      sourceFile,
    }),
    false
  );
  assert.equal(
    usesLivePdfRedactionPreview({
      kind: "pdf",
      isRestorePreview: false,
      redactionMap,
      sourceFile: { type: "pdf", blobUrls: { originalBase64: "/api/documents/d/blob/originalBase64?v=1" } },
    }),
    true
  );
  assert.equal(
    originalPdfSource({
      type: "image",
      originalBase64: "image",
      ocrPdfBase64: "ocr-pdf",
    }),
    "ocr-pdf"
  );
});

test("live PDF masks describe blackout, asterisk, and placeholder previews", () => {
  const item = {
    original_text: "张 三 138",
    redacted_text: "{{个人信息_0001}}",
  };

  assert.deepEqual(pdfLiveMask("black_box", item), {
    kind: "blackout",
    text: "",
  });
  assert.deepEqual(pdfLiveMask("asterisk", item), {
    kind: "asterisk",
    text: "*****",
  });
  assert.deepEqual(pdfLiveMask("word_placeholder", item), {
    kind: "placeholder",
    text: "{{个人信息_0001}}",
  });
});

test("PDF edits stay on the ready live layer until the new artifact is painted", () => {
  assert.equal(
    shouldUseLivePdfLayer({
      hasPrimary: true,
      primaryReady: true,
      hasLive: true,
      liveReady: true,
      preferLive: false,
    }),
    false
  );
  assert.equal(
    shouldUseLivePdfLayer({
      hasPrimary: true,
      primaryReady: true,
      hasLive: true,
      liveReady: true,
      preferLive: true,
    }),
    true
  );
  assert.equal(
    shouldUseLivePdfLayer({
      hasPrimary: true,
      primaryReady: false,
      hasLive: true,
      liveReady: true,
      preferLive: false,
    }),
    true
  );
  assert.equal(
    shouldUseLivePdfLayer({
      hasPrimary: true,
      primaryReady: true,
      hasLive: true,
      liveReady: true,
      preferLive: false,
    }),
    false
  );
});
