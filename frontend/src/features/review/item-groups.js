import { ENTITY_LABELS, REGION_TEXT_LABELS, RESULT_ONLY_ENTITY_LABELS, loadCachedCustomTypes } from "../workbench/workbench-config";
import { redactBySpans } from "./span-contract";

const ZERO_WIDTH_CHARS = /[\u00ad\u200b\u200c\u200e\u200f\u202a-\u202e\u2060-\u206f\ufeff]+/g;

export function groupItems(items) {
  const groups = new Map();
  for (const item of items) {
    const key = groupKey(item);
    if (!groups.has(key)) {
      groups.set(key, {
        key,
        item,
        items: [],
        originalTexts: [],
        sources: new Set(),
      });
    }
    const group = groups.get(key);
    group.items.push(item);
    const displayText = String(item.original_text || "").replace(ZERO_WIDTH_CHARS, "");
    if (displayText && !group.originalTexts.includes(displayText)) group.originalTexts.push(displayText);
    if (item.source) group.sources.add(item.source);
  }
  return [...groups.values()].map((group) => {
    const confirmedCount = group.items.filter((item) => item.confirmed).length;
    return {
      ...group,
      count: group.items.length,
      confirmedCount,
      unconfirmedCount: group.items.length - confirmedCount,
      confirmed: group.items.length > 0 && confirmedCount === group.items.length,
      sources: [...group.sources],
    };
  });
}

export function groupKey(item) {
  if (!item) return "";
  return `${item.entity_type}:${item.redacted_text || compactText(item.original_text)}`;
}

export function describeGroup(group) {
  if (!group?.item) return "";
  const label = cleanToken(group.item.redacted_text) || entityLabel(group.item.entity_type);
  const text = group.originalTexts.slice(0, 2).join(" / ");
  const suffix = group.originalTexts.length > 2 ? ` 等 ${group.originalTexts.length} 种写法` : "";
  return `${label}：${text}${suffix} · 出现 ${group.count} 处`;
}

export function describeSource(group) {
  if (!group?.item) return "";
  return [
    group.item.redacted_text || "不替换",
    group.sources.length ? [...new Set(group.sources.map(sourceLabel))].join(" / ") : "",
    group.item.role ? `主体：${roleLabel(group.item.role)}` : "",
  ]
    .filter(Boolean)
    .join(" · ");
}

export function roleLabel(role) {
  return ({ 甲方: "甲方", 乙方: "乙方" })[role] || role;
}

export function regionTextLabel(text) {
  return REGION_TEXT_LABELS[text] || text;
}

export function sourceLabel(source) {
  return (
    {
      blacklist: "黑名单强制脱敏",
      "custom-example": "自定义类型示例",
      "modelscope-raner": "模型识别",
      "ernie-ner": "模型识别",
      "ernie-raw": "模型识别（纯模型）",
      "table-header": "表格列语义",
      "structured-rule": "结构化号码规则",
      manual: "人工标注",
    }[source] || "正则识别"
  );
}

export function entityLabel(type) {
  if (ENTITY_LABELS[type] || RESULT_ONLY_ENTITY_LABELS[type]) {
    return ENTITY_LABELS[type] || RESULT_ONLY_ENTITY_LABELS[type];
  }
  if (typeof type === "string" && type.startsWith("CUSTOM_")) {
    const custom = (loadCachedCustomTypes() || []).find((item) => item?.code === type);
    if (custom?.name) return custom.name;
  }
  return type;
}

export function cleanToken(value) {
  const cleaned = String(value || "").replace(/^(?:【|\{\{)|(?:】|\}\})$/g, "");
  if (/^[█\s]+$/.test(cleaned) && cleaned.includes("█")) return "█";
  if (/^[*\s]+$/.test(cleaned) && cleaned.includes("*")) return "*";
  return cleaned;
}

export function compactText(value) {
  return String(value || "").replace(ZERO_WIDTH_CHARS, "").replace(/\s+/g, " ").trim();
}

export function rebuildMap(currentMap, items, exclusions) {
  const initialStats = { total: 0 };
  if (Array.isArray(currentMap?.regions) && currentMap.regions.length > 0) {
    initialStats.region_total = currentMap.regions.filter((r) => r?.confirmed !== false).length;
  } else if (Number.isFinite(Number(currentMap?.statistics?.region_total))) {
    initialStats.region_total = Number(currentMap.statistics.region_total);
  }
  const statistics = (items || []).reduce(
    (result, item) => {
      result.total += 1;
      if (item?.entity_type) {
        const prev = Object.hasOwn(result, item.entity_type) ? Number(result[item.entity_type]) || 0 : 0;
        result[item.entity_type] = prev + 1;
      }
      return result;
    },
    initialStats
  );
  return {
    ...currentMap,
    items,
    ...(exclusions !== undefined ? { exclusions } : {}),
    statistics,
  };
}

export function redactWithItems(text, items, mode = "placeholder") { return redactBySpans(text, items, mode); }
