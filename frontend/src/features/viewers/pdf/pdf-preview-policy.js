import { originalPdfSource } from "./pdf-source.js";

export function requiresOriginalPdfPreview({
  kind,
  isRestorePreview,
  redactionMap,
}) {
  return kind === "pdf" && !isRestorePreview && Boolean(redactionMap);
}

export function usesLivePdfRedactionPreview({
  kind,
  isRestorePreview,
  redactionMap,
  sourceFile,
}) {
  return (
    requiresOriginalPdfPreview({ kind, isRestorePreview, redactionMap })
    && Boolean(originalPdfSource(sourceFile))
  );
}

export function pdfLiveMask(mode, item = {}) {
  if (mode === "black_box") {
    return { kind: "blackout", text: "" };
  }
  if (mode === "asterisk") {
    const count = Math.max(
      1,
      Math.min(120, Array.from(String(item.original_text || "").replace(/\s/g, "")).length)
    );
    return { kind: "asterisk", text: "*".repeat(count) };
  }
  return {
    kind: "placeholder",
    text: String(item.redacted_text || ""),
  };
}

export function shouldUseLivePdfLayer({
  hasPrimary,
  primaryReady,
  hasLive,
  liveReady,
  preferLive,
}) {
  return Boolean(
    hasLive
    && (
      !hasPrimary
      || (
        preferLive
          ? liveReady || !primaryReady
          : !primaryReady && liveReady
      )
    )
  );
}

export function redactedPreviewText({
  kind,
  isRestorePreview,
  redactionMap,
  showRedactedPreview,
  redactedText,
}) {
  if (!showRedactedPreview) return "";
  return requiresOriginalPdfPreview({ kind, isRestorePreview, redactionMap })
    ? ""
    : redactedText || "";
}
