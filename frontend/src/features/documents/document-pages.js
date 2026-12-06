function blockCharSize(block) {
  if (!block) return 8;
  return block.kind === "table"
    ? (block.rows || []).reduce((sum, row) => sum + row.reduce((inner, cell) => inner + String(cell.text || "").length, 0), 20)
    : String(block.text || "").length || 8;
}

export function paginateDocumentBlocks(blocks, maxChars = 2200, referenceBlocks = null) {
  const list = blocks || [];
  const useRef = Array.isArray(referenceBlocks) && referenceBlocks.length === list.length;
  const pages = [];
  let current = [];
  let chars = 0;
  for (let index = 0; index < list.length; index += 1) {
    const block = list[index];
    const size = blockCharSize(useRef ? referenceBlocks[index] : block);
    if (current.length && chars + size > maxChars) {
      pages.push(current);
      current = [];
      chars = 0;
    }
    current.push(block);
    chars += size;
  }
  if (current.length) pages.push(current);
  return pages.length ? pages : [[]];
}
