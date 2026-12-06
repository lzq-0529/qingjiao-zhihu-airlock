export function fileKindFromName(name, type) {
  const lower = String(name || "").toLowerCase();
  if (type === "pdf" || lower.endsWith(".pdf")) return "pdf";
  if (type === "docx" || lower.endsWith(".doc") || lower.endsWith(".docx")) return "docx";
  if (type === "xlsx" || lower.endsWith(".xls") || lower.endsWith(".xlsx")) return "xlsx";
  if (type === "pptx" || lower.endsWith(".ppt") || lower.endsWith(".pptx")) return "pptx";
  if (type === "image" || [".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp"].some((suffix) => lower.endsWith(suffix))) return "image";
  return "text";
}

export function FileTypeIcon({ name, type, size = 16 }) {
  const kind = fileKindFromName(name, type);
  const mark = { pdf: "PDF", docx: "W", xlsx: "X", pptx: "P", image: "图", text: "T" }[kind];
  return (
    <span className={`file-type-icon kind-${kind}`} style={{ width: size, height: size }} aria-hidden="true" title={kind.toUpperCase()}>
      <svg viewBox="0 0 16 16" width={size} height={size}>
        <path d="M3.1 1.2h6.4L13.2 5v9.3c0 .6-.5 1.1-1.1 1.1H3.1c-.6 0-1.1-.5-1.1-1.1V2.3c0-.6.5-1.1 1.1-1.1Z" />
        <path className="file-type-fold" d="M9.5 1.2V5h3.7" />
      </svg>
      <b>{mark}</b>
    </span>
  );
}
