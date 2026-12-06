export function exportAuditMessage(audit) {
  const residual = Array.isArray(audit?.residual) ? audit.residual : [];
  if (!residual.length) return "";
  const counts = new Map();
  let hidden = 0;
  for (const entry of residual) {
    if (!entry || !entry.text) continue;
    const rawCount = entry.count === undefined ? 1 : Number(entry.count);
    if (!Number.isFinite(rawCount) || rawCount <= 0) continue;
    const count = rawCount;
    counts.set(entry.text, (counts.get(entry.text) || 0) + count);
    if (!entry.body) hidden += count;
  }
  const total = [...counts.values()].reduce((sum, count) => sum + count, 0);
  if (total <= 0) return "";
  const names = [...counts.entries()]
    .slice(0, 3)
    .map(([text, count]) => (count > 1 ? `「${text}」×${count}` : `「${text}」`))
    .join("、");
  const more = counts.size > 3 ? ` 等 ${counts.size} 项` : "";
  const where = hidden ? `，其中 ${hidden} 处在批注、文件属性等不直接显示的位置` : "";
  return `导出复查：脱敏稿里仍有 ${total} 处已脱敏的原文：${names}${more}${where}。请检查是否漏标。`;
}
