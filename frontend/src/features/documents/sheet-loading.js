import { gridKeysFor, mergeSheetBytes } from "./document-blobs.js";
import { normalizeWorkbookSheets } from "../viewers/excel/excel-virtual.js";

export function isSpreadsheetFile(file) {
  return file?.type === "xlsx" || (file?.type === "restore-preview"
    && /\.(xls|xlsx|ods|csv|tsv|et)$/i.test(file.name || file.restoredName || ""));
}

export function missingSheetViews(file, sheetIndex) {
  return gridKeysFor(file).filter((key) =>
    !Array.isArray(normalizeWorkbookSheets(file?.[key])[sheetIndex]?.rows));
}

export function sheetPreviewUrl(docId, sheetIndex, views) {
  return `/api/documents/${encodeURIComponent(docId)}/sheets/${sheetIndex}?views=${views.join(",")}`;
}

export function mergeLoadedSheet(file, bytes, sheetIndex) {
  // Another request or a new redaction may have already supplied a newer grid.
  const missing = missingSheetViews(file, sheetIndex);
  return mergeSheetBytes(file, Object.fromEntries(
    missing.filter((key) => bytes?.[key]).map((key) => [key, bytes[key]])
  ), sheetIndex);
}

export function mergeSheetForDocument(doc, bytes, sheetIndex, sourceEpoch = 0) {
  if ((doc?.sourceEpoch || 0) !== sourceEpoch) return null;
  return { sourceFile: mergeLoadedSheet(doc.sourceFile, bytes, sheetIndex) };
}

export function requestSheetOnce(pending, key, request, apply) {
  if (pending.has(key)) return pending.get(key);
  const promise = Promise.resolve().then(request).then(apply).finally(() => pending.delete(key));
  pending.set(key, promise);
  return promise;
}
