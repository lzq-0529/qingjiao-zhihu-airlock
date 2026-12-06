import { BLOB_KEYS } from "./document-blobs.js";
import { recognitionReviewPatch, reviewRevision } from "../review/review-state.js";

export function jobWorkspaceSnapshot(doc) {
  return {
    sourceEpoch: doc?.sourceEpoch || 0,
    sourceText: doc?.sourceText || "",
    sourceDirty: Boolean(doc?.sourceDirty),
    processingOptionsDirty: Boolean(doc?.processingOptionsDirty),
    processingOptions: JSON.stringify(doc?.sourceFile?.processingOptions || null),
    redactionMode: doc?.sourceFile?.redactionMode,
    reviewRevision: reviewRevision(doc?.redactionMap),
  };
}

// An existing job owns a server result, not edits made locally while it ran.
// Returning null keeps those edits and their pending saves completely intact.
export function completedJobWorkspacePatch(current, saved, snapshot, kind = "") {
  if (!current || saved?.id !== current.id
    || (current.sourceEpoch || 0) !== snapshot.sourceEpoch
    || (current.sourceText || "") !== snapshot.sourceText
    || Boolean(current.sourceDirty) !== snapshot.sourceDirty
    || Boolean(current.processingOptionsDirty) !== snapshot.processingOptionsDirty
    || JSON.stringify(current.sourceFile?.processingOptions || null) !== snapshot.processingOptions
    || current.sourceFile?.redactionMode !== snapshot.redactionMode
    || reviewRevision(current.redactionMap) > snapshot.reviewRevision) return null;
  const sourceFile = { ...current.sourceFile, ...saved.sourceFile };
  // Result bytes from an earlier map must never win over the newly saved URLs.
  // Inactive files hydrate current bytes through the normal selected-file loader.
  for (const key of BLOB_KEYS) delete sourceFile[key];
  delete sourceFile.redactedWorkbook;
  sourceFile.blobUrls = saved.sourceFile?.blobUrls;
  const recognition = kind === "reproject" || kind.startsWith("redact-");
  return {
    ...saved,
    ...recognitionReviewPatch(current, { redaction_map: saved.redactionMap, redaction_hints: saved.hints }, snapshot.reviewRevision),
    sourceFile,
    sourceEpoch: current.sourceEpoch,
    paneView: current.paneView,
    editingText: current.editingText,
    excelView: current.excelView,
    selectedSheet: current.selectedSheet,
    blobsPending: false,
    recognitionError: "",
    ...(recognition ? { sourceDirty: false, processingOptionsDirty: false, exported: { redacted: false, map: false, report: false } } : {}),
  };
}
