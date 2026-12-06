export function marksFromPdfLayout(pages, items, itemLayout, mode = "source") {
  const marksByPage = (pages || []).map(() => []);
  const itemsById = new Map(
    (items || []).map((item) => [String(item.id || ""), item])
  );
  for (const [itemId, entries] of Object.entries(itemLayout || {})) {
    const item = itemsById.get(String(itemId));
    if (!item || !Array.isArray(entries)) continue;
    for (const entry of entries) {
      const pageIndex = Number(entry?.page) - 1;
      const page = pages?.[pageIndex];
      const bbox = entry?.bbox;
      if (
        !page
        || !Array.isArray(bbox)
        || bbox.length !== 4
        || bbox.some((value) => !Number.isFinite(Number(value)))
      ) {
        continue;
      }
      const [rawX0, rawY0, rawX1, rawY1] = bbox.map(Number);
      if (rawX1 <= rawX0 || rawY1 <= rawY0) continue;
      const x0 = Math.min(1, Math.max(0, rawX0));
      const y0 = Math.min(1, Math.max(0, rawY0));
      const x1 = Math.min(1, Math.max(0, rawX1));
      const y1 = Math.min(1, Math.max(0, rawY1));
      if (x1 <= x0 || y1 <= y0) continue;
      marksByPage[pageIndex].push({
        id: item.id,
        type: item.entity_type,
        title:
          mode === "redacted" || mode === "live-redacted"
            ? item.original_text
            : item.redacted_text,
        originalText: item.original_text,
        redactedText: item.redacted_text,
        fromLayout: true,
        layoutPage: Number(entry.page),
        layoutBBox: [x0, y0, x1, y1],
        x: Math.max(0, x0 * page.width - 2),
        y: Math.max(0, y0 * page.height - 1),
        width: Math.min(page.width, (x1 - x0) * page.width + 4),
        height: Math.min(page.height, (y1 - y0) * page.height + 2),
      });
    }
  }
  return marksByPage;
}

export function hasPdfItemLayout(items, itemLayout) {
  if (!(items || []).length || !itemLayout || typeof itemLayout !== "object") {
    return false;
  }
  return (items || []).some(
    (item) =>
      Array.isArray(itemLayout[String(item?.id || "")])
      && itemLayout[String(item?.id || "")].length > 0
  );
}

/** True only when every active field has at least one page mark. */
export function pdfLayoutCoversItems(items, itemLayout) {
  const active = (items || []).filter(
    (item) =>
      item
      && String(item.original_text || "")
      && String(item.original_text || "") !== String(item.redacted_text || "")
  );
  if (!active.length) return true;
  if (!itemLayout || typeof itemLayout !== "object") return false;
  return active.every(
    (item) =>
      Array.isArray(itemLayout[String(item.id || "")])
      && itemLayout[String(item.id || "")].length > 0
  );
}
