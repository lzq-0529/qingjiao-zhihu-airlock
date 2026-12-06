const MODEL_SOURCES = new Set(["modelscope-raner", "ernie-ner", "ernie-raw", "gliner2.5-multi", "custom-gliner"]);

export const SOURCE_KINDS = {
  blacklist: "黑名单",
  manual: "手动添加",
  model: "模型识别",
  rule: "规则识别",
};

// One badge per group: a blacklist or hand-added value wins, then the model, then the rules.
export function sourceKind(sources) {
  const list = [].concat(sources || []);
  if (list.includes("blacklist")) return "blacklist";
  if (list.includes("manual")) return "manual";
  if (list.some((source) => MODEL_SOURCES.has(source))) return "model";
  return "rule";
}
