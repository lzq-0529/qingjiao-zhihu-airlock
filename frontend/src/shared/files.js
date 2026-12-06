import { nextDownloadName } from "./download-names.js";

export const WORD_SUFFIXES = [".doc", ".docx", ".odt", ".rtf", ".wps"];
export const PDF_SUFFIXES = [".pdf"];
export const EXCEL_SUFFIXES = [".xls", ".xlsx", ".ods", ".csv", ".tsv", ".et"];
export const PPT_SUFFIXES = [".ppt", ".pptx", ".odp", ".dps"];
export const PLAIN_TEXT_SUFFIXES = [".txt", ".md", ".markdown"];
export const IMAGE_SUFFIXES = [".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".tif", ".tiff"];

export const SUPPORTED_UPLOAD_SUFFIXES = [
  ".odt", ".rtf", ".wps", ".ods", ".csv", ".tsv", ".et", ".odp", ".dps", ".tif", ".tiff",
  ".txt",
  ".md", ".markdown",
  ".doc",
  ".docx",
  ".xls",
  ".xlsx",
  ".ppt",
  ".pptx",
  ".pdf",
  ".png",
  ".jpg",
  ".jpeg",
  ".gif",
  ".webp",
  ".bmp",
];

export const SUPPORTED_RESTORE_SUFFIXES = [
  ".txt",
  ".md",
  ".markdown",
  ".docx",
  ".xls",
  ".xlsx",
  ".pptx",
  ".pdf",
];

export function isSupportedUpload(name, mode = "redact") {
  const lower = String(name || "").toLowerCase();
  const suffixes = mode === "restore" ? SUPPORTED_RESTORE_SUFFIXES : SUPPORTED_UPLOAD_SUFFIXES;
  return suffixes.some((suffix) => lower.endsWith(suffix));
}

export function isWordFile(name) {
  const lower = String(name || "").toLowerCase();
  return WORD_SUFFIXES.some((ext) => lower.endsWith(ext));
}

export function isPdfFile(name) {
  const lower = String(name || "").toLowerCase();
  return PDF_SUFFIXES.some((ext) => lower.endsWith(ext));
}

export function isExcelFile(name) {
  const lower = String(name || "").toLowerCase();
  return EXCEL_SUFFIXES.some((ext) => lower.endsWith(ext));
}

export function isPptFile(name) {
  const lower = String(name || "").toLowerCase();
  return PPT_SUFFIXES.some((ext) => lower.endsWith(ext));
}

export function isPlainTextFile(name) {
  const lower = String(name || "").toLowerCase();
  return PLAIN_TEXT_SUFFIXES.some((extension) => lower.endsWith(extension));
}

export function textDocumentExtension(name) {
  const lower = String(name || "").toLowerCase();
  if (lower.endsWith(".markdown")) return "markdown";
  if (lower.endsWith(".md")) return "md";
  return "txt";
}

export function isImageFile(name) {
  const lower = String(name || "").toLowerCase();
  return IMAGE_SUFFIXES.some((suffix) => lower.endsWith(suffix));
}

export function downloadText(filename, text, context = {}) {
  return downloadBlob(filename, new Blob([text], { type: "text/plain;charset=utf-8" }), context);
}

export function downloadBase64(filename, base64, context = {}, downloadId = "") {
  const lower = String(filename || "").toLowerCase();
  const type = lower.endsWith(".xlsx")
    ? "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    : lower.endsWith(".xls")
      ? "application/vnd.ms-excel"
      : lower.endsWith(".docx")
        ? "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        : lower.endsWith(".doc")
          ? "application/msword"
          : lower.endsWith(".pdf")
            ? "application/pdf"
            : "";
  return downloadBlob(filename, new Blob([base64ToBytes(base64)], type ? { type } : undefined), context, downloadId);
}

export async function downloadBlob(filename, blob, context = {}, downloadId = "") {
  if (typeof window !== "undefined" && typeof window.__szzzDesktopSaveBlob === "function") {
    const saved = await window.__szzzDesktopSaveBlob(filename, blob, downloadId, context);
    return !saved?.cancelled;
  }
  filename = await nextDownloadName(filename);
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  link.click();
  URL.revokeObjectURL(url);
  return true;
}

export function base64ToBytes(base64) {
  const text = atob(base64);
  return Uint8Array.from(text, (char) => char.charCodeAt(0));
}

export function textToBase64(text) {
  return btoa(unescape(encodeURIComponent(String(text || ""))));
}

export function base64ToFile(filename, base64) {
  const bytes = base64ToBytes(base64);
  const lower = String(filename || "").toLowerCase();
  const type = lower.endsWith(".xlsx")
    ? "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    : lower.endsWith(".docx")
      ? "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
      : isPlainTextFile(lower)
        ? "text/plain;charset=utf-8"
        : "application/octet-stream";
  return new File([bytes], filename || "restored.bin", { type });
}

export function fileToBase64(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result).split(",")[1]);
    reader.onerror = reject;
    reader.readAsDataURL(file);
  });
}
