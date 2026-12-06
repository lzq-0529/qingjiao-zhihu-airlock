import { mergeWorkbook } from "../viewers/excel/excel-virtual.js";

// File bytes and Excel cell grids are the expensive part of a workspace, so the
// boot payload (/api/documents/workspaces) omits them. File bytes arrive per
// document; Excel grids use the lightweight /api/documents/{id}/sheets/{sheet}.
export const BLOB_KEYS = [
  "originalBase64",
  "redactedBase64",
  "restoredBase64",
  "previewBase64",
  "previewPdf",
  "redactedPreviewPdf",
  "ocrPdfBase64",
  "highlightOriginalBase64",
  "highlightRedactedBase64",
];

export const GRID_KEYS = ["workbook", "redactedWorkbook"];

// Only a restore preview draws the second grid; everything else renders the source grid.
export function gridKeysFor(sourceFile) {
  return sourceFile?.type === "restore-preview" ? GRID_KEYS : ["workbook"];
}

function wantsSheetParam(sourceFile) {
  if (sourceFile?.type === "xlsx") return true;
  if (sourceFile?.type !== "restore-preview") return false;
  const name = String(sourceFile.name || sourceFile.restoredName || "").toLowerCase();
  return [".xls", ".xlsx", ".ods", ".csv", ".tsv", ".et"].some((ext) => name.endsWith(ext));
}

export function documentBytesUrl(docId, sourceFile, options = {}) {
  if (options.grids === false) return `/api/documents/${encodeURIComponent(docId)}?views=none`;
  const views = gridKeysFor(sourceFile).join(",");
  const sheet = wantsSheetParam(sourceFile)
    ? `&sheet=${sheetQueryIndex(options.sheetIndex)}`
    : "";
  return `/api/documents/${encodeURIComponent(docId)}?views=${views}${sheet}`;
}

function sheetQueryIndex(value) {
  const index = Number(value);
  return Number.isFinite(index) && index >= 0 ? Math.trunc(index) : 0;
}

export function pickBlobs(sourceFile) {
  const bytes = {};
  for (const key of [...BLOB_KEYS, ...GRID_KEYS]) {
    const value = sourceFile?.[key];
    if (value) bytes[key] = value;
  }
  return bytes;
}

// Anything the document already holds wins: a redaction that finished while the
// fetch was in flight must not be overwritten by the bytes we asked for earlier.
export function mergeBlobs(sourceFile, bytes) {
  const merged = { ...(sourceFile || {}) };
  for (const [key, value] of Object.entries(bytes || {})) {
    if (!merged[key]) merged[key] = value;
  }
  return merged;
}

// Workbook bytes may be one sheet. Merge that grid into the name list already on screen.
export function mergeSheetBytes(sourceFile, bytes, sheetIndex = 0) {
  const { workbook, redactedWorkbook, ...rest } = bytes || {};
  const merged = mergeBlobs(sourceFile, rest);
  if (workbook) merged.workbook = mergeWorkbook(sourceFile?.workbook, workbook, sheetIndex);
  if (redactedWorkbook) {
    merged.redactedWorkbook = mergeWorkbook(sourceFile?.redactedWorkbook, redactedWorkbook, sheetIndex);
  }
  return merged;
}

// Stored PDFs stream directly through blobUrls; Excel, Office, and image files
// still need /api/documents/{id} to hydrate their inline workbook/base64 bytes.
export function hasLoadedBlobs(sourceFile) {
  if (!sourceFile || sourceFile.type === "text") return true;
  if (sourceFile.inlineTextOnly) return true;
  if (sourceFile.type === "xlsx") {
    return Boolean(sourceFile.workbook && sourceFile.originalBase64);
  }
  if (sourceFile.type === "restore-preview") {
    const name = String(sourceFile.name || sourceFile.restoredName || "").toLowerCase();
    const isExcel = [".xls", ".xlsx", ".ods", ".csv", ".tsv", ".et"].some((ext) => name.endsWith(ext));
    if (isExcel) return Boolean(sourceFile.workbook && sourceFile.redactedWorkbook);
    if (sourceFile.scratch) return true;
    const isPlainText = !name || [".txt", ".md", ".markdown"].some((ext) => name.endsWith(ext));
    if (isPlainText) return true;
    return Boolean(
      sourceFile.restoredBase64
      || sourceFile.originalBase64
      || sourceFile.redactedPreviewPdf
      || sourceFile.blobUrls?.officeSourcePdf
      || sourceFile.blobUrls?.redactedPreviewPdf
      || sourceFile.blobUrls?.originalBase64
    );
  }
  if (sourceFile.type === "docx" || sourceFile.type === "pptx") {
    if (sourceFile.originalBase64) return true;
    if (!sourceFile.blobUrls?.officeSourcePdf) return false;
    if (
      sourceFile.redactedName
      && (!sourceFile.blobUrls?.officeRedactedPdf || sourceFile.highlightVersion !== "pastel-fill-v2")
    ) {
      return false;
    }
    return true;
  }
  if (sourceFile.type === "image") {
    return Boolean(sourceFile.originalBase64 || sourceFile.ocrPdfBase64 || sourceFile.blobUrls?.ocrPdfBase64);
  }
  if (sourceFile.type === "pdf") {
    return Boolean(
      sourceFile.originalBase64
      || sourceFile.ocrPdfBase64
      || sourceFile.blobUrls?.originalBase64
      || sourceFile.blobUrls?.ocrPdfBase64
    );
  }
  return Boolean(sourceFile.originalBase64);
}

