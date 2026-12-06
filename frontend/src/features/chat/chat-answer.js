export function resolveChatAnswer(message, requestedMode = "original") {
  const original = String(message?.content || "");
  const restoration = message?.restoration;
  const restored = String(restoration?.content || "");
  const canRestore = Boolean(
    message?.role === "assistant"
      && !message?.streaming
      && Number(restoration?.applied_count) > 0
      && Number(restoration?.unmatched_count || 0) === 0
      && restored
      && restored !== original
  );
  const mode = canRestore && requestedMode === "restored" ? "restored" : "original";
  return {
    canRestore,
    mode,
    content: mode === "restored" ? restored : original,
    restoration: canRestore ? restoration : null,
  };
}

export function localRestoreNotice(restoration) {
  if (!restoration || typeof restoration !== "object") return "";
  const count = Number(restoration?.applied_count) || 0;
  const unmatched = Number(restoration?.unmatched_count) || 0;
  if (count <= 0 && unmatched <= 0) return "";
  const names = Array.isArray(restoration?.document_names)
    ? restoration.document_names.filter(Boolean)
    : [];
  const source =
    names.length === 0
      ? "本轮引用文件"
      : names.length === 1
        ? `「${names[0]}」`
        : `「${names[0]}」等 ${names.length} 份文件`;
  const suffix = unmatched ? `；另有 ${unmatched} 个占位符未匹配，已保留原样` : "";
  return `已按${source}的本地映射恢复 ${count} 处，此步骤未调用 AI${suffix}。`;
}
