const OFFICE_KINDS = new Set(["docx", "xlsx", "pptx"]);
export const OFFICE_HIGHLIGHT_VERSION = "pastel-fill-v2";

export function officeHighlightsMissing(sourceFile) {
  if (!OFFICE_KINDS.has(sourceFile?.type)) return false;
  if (
    sourceFile?.highlightVersion === OFFICE_HIGHLIGHT_VERSION
    && (
      (sourceFile?.highlightOriginalBase64 && sourceFile?.highlightRedactedBase64)
      || (sourceFile?.blobUrls?.officeSourcePdf && sourceFile?.blobUrls?.officeRedactedPdf)
    )
  ) {
    return false;
  }
  return Boolean(sourceFile?.originalBase64 || sourceFile?.blobUrls?.officeSourcePdf);
}

export function usesInlineExcelPreview(sourceFile) {
  const name = String(sourceFile?.name || "").toLowerCase();
  const isExcel = sourceFile?.type === "xlsx" || name.endsWith(".xlsx") || name.endsWith(".xls");
  return Boolean(isExcel && sourceFile?.workbook);
}

export function usesInlineExcelHighlights(sourceFile, viewingHighlight) {
  return Boolean(viewingHighlight && usesInlineExcelPreview(sourceFile));
}

export function usesInlineWordHighlights(sourceFile, _viewingHighlight, sourceText) {
  if (!sourceFile || sourceFile.type !== "docx") return false;
  if (sourceFile.inlineTextOnly) return true;
  return typeof sourceText === "string" && sourceText.length > 500_000;
}

// A restore preview keeps the restored file in originalBase64 and the uploaded
// redacted draft in redactedBase64, while its left pane is the draft.
function isRestorePreview(sourceFile) {
  return sourceFile?.type === "restore-preview";
}

export function sourceOfficeBytes(sourceFile, viewingHighlight) {
  if (isRestorePreview(sourceFile)) {
    if (viewingHighlight) {
      return (
        sourceFile?.highlightRedactedBase64
        || (sourceFile?.highlightVersion === OFFICE_HIGHLIGHT_VERSION && sourceFile?.blobUrls?.officeRedactedPdf)
        || sourceFile?.restoreInputBase64
        || sourceFile?.redactedBase64
        || sourceFile?.blobUrls?.officeRedactedPdf
        || ""
      );
    }
    return (
      sourceFile?.restoreInputBase64
      || sourceFile?.redactedBase64
      || sourceFile?.highlightRedactedBase64
      || sourceFile?.blobUrls?.officeRedactedPdf
      || ""
    );
  }
  if (viewingHighlight) {
    return (
      sourceFile?.highlightOriginalBase64
      || (sourceFile?.highlightVersion === OFFICE_HIGHLIGHT_VERSION && sourceFile?.blobUrls?.officeSourcePdf)
      || sourceFile?.previewBase64
      || sourceFile?.originalBase64
      || sourceFile?.blobUrls?.officeSourcePdf
      || ""
    );
  }
  return (
    sourceFile?.previewBase64
    || sourceFile?.originalBase64
    || (!sourceFile?.highlightVersion ? sourceFile?.blobUrls?.officeSourcePdf : "")
    || ""
  );
}

export function redactedOfficeBytes(sourceFile, viewingHighlight) {
  if (isRestorePreview(sourceFile)) {
    if (viewingHighlight) {
      return (
        sourceFile?.highlightOriginalBase64
        || (sourceFile?.highlightVersion === OFFICE_HIGHLIGHT_VERSION && sourceFile?.blobUrls?.officeSourcePdf)
        || sourceFile?.restoredBase64
        || sourceFile?.originalBase64
        || sourceFile?.blobUrls?.officeSourcePdf
        || ""
      );
    }
    return (
      sourceFile?.restoredBase64
      || sourceFile?.originalBase64
      || sourceFile?.highlightOriginalBase64
      || sourceFile?.blobUrls?.officeSourcePdf
      || ""
    );
  }
  if (viewingHighlight) {
    return (
      sourceFile?.highlightRedactedBase64
      || (sourceFile?.highlightVersion === OFFICE_HIGHLIGHT_VERSION && sourceFile?.blobUrls?.officeRedactedPdf)
      || sourceFile?.redactedBase64
      || sourceFile?.blobUrls?.officeRedactedPdf
      || ""
    );
  }
  return sourceFile?.redactedBase64 || sourceFile?.blobUrls?.officeRedactedPdf || "";
}
