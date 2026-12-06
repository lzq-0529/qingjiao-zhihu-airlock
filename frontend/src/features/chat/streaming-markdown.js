export function splitStreamingMarkdown(text) {
  const value = String(text || "");
  if (!value) return { ready: "", tail: "" };
  const fenceCount = value.split("```").length - 1;
  if (fenceCount % 2 === 1) {
    const idx = value.lastIndexOf("```");
    return { ready: value.slice(0, idx), tail: value.slice(idx) };
  }
  const blocks = value.split(/\n\n/);
  if (blocks.length === 1) {
    return isUnstableBlock(value) ? { ready: "", tail: value } : { ready: value, tail: "" };
  }
  const last = blocks[blocks.length - 1];
  if (isUnstableBlock(last)) {
    return { ready: blocks.slice(0, -1).join("\n\n"), tail: last };
  }
  return { ready: value, tail: "" };
}

function isUnstableBlock(chunk) {
  const trimmed = String(chunk || "").replace(/\s+$/u, "");
  if (!trimmed) return false;
  const lines = trimmed.split("\n");
  if (lines.some((line) => line.trim().startsWith("|"))) return true;
  const last = lines[lines.length - 1] || "";
  if (/^\s{0,3}#{1,6}\s*$/.test(last)) return true;
  if (/^\s*[-*+]\s*$/.test(last)) return true;
  if (/^\s*\d+\.\s*$/.test(last)) return true;
  if (/\{\{[^{}\r\n]*$/.test(last) || /【[^【】\r\n]*$/.test(last)) return true;
  return false;
}
