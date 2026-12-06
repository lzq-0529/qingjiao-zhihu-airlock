import { postJson as apiPost } from "../../app/api";
import { createDocument } from "../workbench/workbench-config";

export async function postJson(path, payload) {
  return apiPost(path, payload);
}

export function recognitionBytesReady(file) {
  if (["docx", "pptx"].includes(file?.type)) return Boolean(file.originalBase64 || file.blobUrls?.officeSourcePdf);
  if (file?.type === "xlsx") return Boolean(file.originalBase64);
  if (file?.type === "image") return Boolean(file.ocrPdfBase64 || file.blobUrls?.ocrPdfBase64);
  return true;
}

export function normalizeDocument(payload) {
  const sourceFile = payload.sourceFile
    || payload.source_file
    || { name: payload.name, type: "text" };
  const redactionMap = payload.redactionMap || payload.redaction_map || null;
  return createDocument({
    ...payload,
    id: payload.id,
    name: payload.name || "未命名文档",
    isDraft: false,
    kind: payload.kind,
    parent_id: payload.parent_id || payload.parentId || null,
    sourceText: payload.sourceText || payload.source_text || "",
    redactedText: payload.redactedText || payload.redacted_text || "",
    redactionMap,
    recognitionError: redactionMap ? "" : (payload.recognitionError || ""),
    hints: payload.hints || payload.redaction_hints || [],
    sourceFile: {
      ...sourceFile,
      previewPending: false,
      previewRefreshError: "",
    },
    sourceMode: payload.sourceMode || payload.source_mode || "edit",
    // Which view the pane shows is per visit; a document always opens on 原件预览.
    paneView: undefined,
    editingText: undefined,
  });
}
