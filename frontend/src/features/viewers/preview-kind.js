import { isExcelFile, isImageFile, isPptFile, isWordFile } from "../../shared/files";
import { originalPdfSource, redactedPdfSource } from "./pdf/pdf-source";

export function previewFileKind(sourceFile) {
  if (!sourceFile) return "text";
  if (sourceFile.type === "xlsx" || isExcelFile(sourceFile.name)) return "xlsx";
  if (sourceFile.type === "restore-preview" && isExcelFile(sourceFile.name)) return "xlsx";
  if (sourceFile.type === "docx" || isWordFile(sourceFile.name)) return "docx";
  if (sourceFile.type === "pptx" || isPptFile(sourceFile.name)) return "pptx";
  if (sourceFile.type === "image" && (sourceFile.pdfMeta || sourceFile.ocrPdfBase64 || sourceFile.blobUrls?.ocrPdfBase64)) return "pdf";
  if (sourceFile.type === "image" || isImageFile(sourceFile.name)) return "image";
  if (sourceFile.type === "pdf" || String(sourceFile.name || "").toLowerCase().endsWith(".pdf")) return "pdf";
  return "text";
}

export function isOfficePreviewKind(kind) {
  return kind === "xlsx" || kind === "pptx" || kind === "docx";
}

export function sourcePreviewHint(kind, sourceMode) {
  if (sourceMode === "review") return "已高亮识别结果";
  if (kind === "xlsx" || kind === "docx" || kind === "pptx") return "Office 版式预览";
  if (kind === "image") return "原图";
  if (kind === "pdf") return "原件页面";
  return "原件预览";
}

export function pdfModeLabel(mode) {
  return ({
    placeholder: "占位符",
    black_box: "不可逆涂黑",
    asterisk: "星号脱敏",
  })[mode] || "PDF 脱敏";
}

export function regionIdentity(region) {
  return [
    Number(region?.page) || 0,
    ...(Array.isArray(region?.bbox) ? region.bbox.map((value) => Number(value).toFixed(3)) : []),
  ].join(":");
}

export function sourceVisualPdf(kind, sourceFile) {
  return kind === "pdf" ? originalPdfSource(sourceFile) : "";
}

export function redactedVisualPdf(kind, sourceFile) {
  return kind === "pdf" ? redactedPdfSource(sourceFile) : "";
}

export function pdfEngineLabel(engine) {
  if (engine === "mineru") return "MinerU API";
  if (engine === "paddleocr_api") return "PaddleOCR 官方 API";
  if (engine === "rapidocr") return "本机 RapidOCR";
  if (engine?.endsWith("+rapidocr")) return "文本抽取 + 本机 RapidOCR";
  if (engine?.endsWith("+paddleocr")) return "文本抽取 + 本机 PaddleOCR";
  if (engine === "paddleocr") return "本机 PaddleOCR";
  if (["pypdf", "pymupdf", "pymupdf4llm"].includes(engine)) return "文本抽取";
  return "文本抽取";
}

export function isPdfOcrInstallError(error) {
  return String(error?.message || "").includes("PDF OCR 组件");
}
