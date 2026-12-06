import test from "node:test";
import assert from "node:assert/strict";
import { completedJobWorkspacePatch, jobWorkspaceSnapshot } from "./job-workspace.js";

const document = () => ({
  id: "d", sourceEpoch: 3, sourceText: "original", sourceDirty: true,
  processingOptionsDirty: false, paneView: "source", editingText: false,
  excelView: { sheetIndex: 2 }, redactionMap: { items: [{ id: "old" }], review_revision: 1 },
  sourceFile: { type: "docx", redactionMode: "placeholder", originalBase64: "ORIGINAL",
    redactedBase64: "OLD", previewBase64: "OLD", highlightRedactedBase64: "OLD",
    blobUrls: { officeRedactedPdf: "/old" }, processingOptions: { scenario: "contract" } },
});
const saved = { id: "d", sourceText: "original", redactedText: "new result",
  redactionMap: { items: [{ id: "new" }], review_revision: 2 },
  sourceFile: { type: "docx", blobUrls: { officeRedactedPdf: "/new" } } };

test("completed server result replaces old map and byte caches while preserving current view", () => {
  const current = document();
  const patch = completedJobWorkspacePatch(current, saved, jobWorkspaceSnapshot(current), "reproject");
  assert.equal(patch.redactionMap.items[0].id, "new");
  assert.equal(patch.sourceFile.blobUrls.officeRedactedPdf, "/new");
  assert.equal(patch.sourceFile.originalBase64, undefined);
  assert.equal(patch.sourceFile.redactedBase64, undefined);
  assert.equal(patch.sourceFile.previewBase64, undefined);
  assert.equal(patch.sourceFile.highlightRedactedBase64, undefined);
  assert.equal(patch.paneView, "source");
  assert.equal(patch.excelView.sheetIndex, 2);
  assert.equal(patch.sourceDirty, false);
  assert.equal(current.sourceFile.redactedBase64, "OLD");
});

test("local source, review and output edits made during observation survive completion", () => {
  const before = document(), snapshot = jobWorkspaceSnapshot(before);
  for (const changed of [
    { ...before, sourceEpoch: 4 },
    { ...before, sourceText: "user edited source" },
    { ...before, sourceDirty: false },
    { ...before, processingOptionsDirty: true },
    { ...before, redactionMap: { ...before.redactionMap, review_revision: 2 } },
    { ...before, sourceFile: { ...before.sourceFile, redactionMode: "asterisk" } },
    { ...before, sourceFile: { ...before.sourceFile, processingOptions: { scenario: "medical" } } },
  ]) assert.equal(completedJobWorkspacePatch(changed, saved, snapshot, "reproject"), null);
});

test("missing or mismatched documents never apply an observed result", () => {
  const current = document(), snapshot = jobWorkspaceSnapshot(current);
  assert.equal(completedJobWorkspacePatch(null, saved, snapshot), null);
  assert.equal(completedJobWorkspacePatch(current, { ...saved, id: "another" }, snapshot), null);
});
