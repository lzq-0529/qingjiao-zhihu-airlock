const INTERNAL_STAT_LABELS = {
  region_total: "页面区域",
};

export function buildPreviewSummary(stats, labelForType = String) {
  const values = stats && typeof stats === "object" ? stats : {};
  const entries = Object.entries(values)
    .filter(([key]) => key !== "total")
    .map(([type, rawCount]) => ({
      type,
      count: Math.max(0, Number(rawCount) || 0),
      label: INTERNAL_STAT_LABELS[type] || labelForType(type),
    }))
    .filter((entry) => entry.count > 0)
    .sort(
      (left, right) =>
        right.count - left.count
        || String(left.label).localeCompare(String(right.label), "zh-CN")
    );
  const regionTotal =
    entries.find((entry) => entry.type === "region_total")?.count || 0;
  const hasExplicitTotal =
    values.total !== null
    && values.total !== undefined
    && values.total !== ""
    && Number.isFinite(Number(values.total));
  const fieldTotal = hasExplicitTotal
    ? Math.max(0, Number(values.total))
    : entries
        .filter((entry) => entry.type !== "region_total")
        .reduce((total, entry) => total + entry.count, 0);
  const total = fieldTotal + regionTotal;
  return {
    total,
    entries,
    compact: total ? `共 ${total} 处 · ${entries.length} 类` : "",
    fullText: entries
      .map((entry) => `${entry.label} ${entry.count}`)
      .join(" · "),
  };
}
