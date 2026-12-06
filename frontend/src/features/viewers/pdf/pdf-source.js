// Where a PDF gets its bytes: base64 held in the browser, or the server's stored copy behind a link.

export function isPdfLink(source) {
  return typeof source === "string" && source.startsWith("/api/");
}

// A saved PDF upload (or saved image OCR PDF) lives on the server.
export function isStoredPdf(file, persisted) {
  return Boolean(
    persisted && (
      (file?.type === "pdf" && !file?.ocrPdfBase64) ||
      (file?.type === "image" && !file?.ocrPdfBase64 && file?.blobUrls?.ocrPdfBase64)
    )
  );
}

export function requestPdfBytes(file, persisted, bytes) {
  return isStoredPdf(file, persisted) ? "" : bytes;
}

export function pdfSourceAvailable(file, persisted) {
  return Boolean(
    file?.originalBase64
    || file?.ocrPdfBase64
    || (
      isStoredPdf(file, persisted)
      && (file?.blobUrls?.originalBase64 || file?.blobUrls?.ocrPdfBase64)
    )
  );
}

export function originalPdfSource(sourceFile) {
  if (sourceFile?.type === "restore-preview") {
    return (
      sourceFile?.previewPdf
      || sourceFile?.redactedBase64
      || sourceFile?.blobUrls?.previewPdf
      || sourceFile?.blobUrls?.redactedBase64
      || sourceFile?.originalBase64
      || sourceFile?.blobUrls?.originalBase64
      || ""
    );
  }
  if (sourceFile?.type === "image") return sourceFile?.ocrPdfBase64 || sourceFile?.blobUrls?.ocrPdfBase64 || "";
  return sourceFile?.originalBase64 || sourceFile?.blobUrls?.originalBase64 || "";
}

export function redactedPdfSource(sourceFile) {
  if (sourceFile?.type === "restore-preview") {
    return (
      sourceFile?.redactedPreviewPdf
      || sourceFile?.restoredBase64
      || sourceFile?.originalBase64
      || sourceFile?.blobUrls?.redactedPreviewPdf
      || sourceFile?.blobUrls?.originalBase64
      || ""
    );
  }
  return (
    sourceFile?.redactedPreviewPdf
    || sourceFile?.redactedBase64
    || sourceFile?.blobUrls?.redactedPreviewPdf
    || sourceFile?.blobUrls?.redactedBase64
    || ""
  );
}
