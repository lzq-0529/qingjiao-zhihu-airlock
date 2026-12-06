// Persist these settings with the document, so reopening and exporting uses the
// same policy. A scenario is a starting selection, never an accuracy guarantee.
export const SCENARIO_PRESETS = [
  { id: "custom", label: "自定义", types: null },
  { id: "contract", label: "合同", types: ["PERSON", "ORGANIZATION", "ORGANIZATION_ABBR", "LOCATION", "PHONE", "EMAIL", "ID_CARD", "BANK_ACCOUNT", "SOCIAL_CREDIT_CODE", "MONEY", "DATE"] },
  { id: "judgment", label: "裁判文书", types: ["PERSON", "ORGANIZATION", "LOCATION", "ID_CARD", "PHONE", "CASE_NUMBER", "LAWYER_LICENSE_NUMBER", "BANK_ACCOUNT"] },
  { id: "payroll", label: "工资与人事", types: ["PERSON", "ID_CARD", "PHONE", "EMAIL", "BANK_ACCOUNT", "LOCATION", "MONEY", "DATE"] },
  { id: "customers", label: "客户台账", types: ["PERSON", "ORGANIZATION", "ORGANIZATION_ABBR", "PHONE", "EMAIL", "LOCATION", "BANK_ACCOUNT", "SOCIAL_CREDIT_CODE"] },
];

export const OUTPUT_MODES = [
  ["placeholder", "占位符"], ["full", "全部遮盖"], ["partial", "保留首尾"],
  ["keep", "保留原文"], ["blank", "置空"], ["date_shift", "日期偏移"], ["money", "金额变换"],
];

export function defaultOutputPolicy(mode) {
  if (mode === "full") return { mode, mask: "*" };
  if (mode === "partial") return { mode, keep_start: 3, keep_end: 4, mask: "*" };
  if (mode === "date_shift") return { mode, days: 30 };
  if (mode === "money") return { mode, multiply: "1.00", add: "0.00" };
  return { mode };
}

export function processingOptionsFor(doc, defaults = null) {
  const settings = doc?.sourceFile?.processingOptions || {};
  const policy = settings.output_policy || doc?.redactionMap?.output_policy || defaults || {};
  const items = policy.items && typeof policy.items === "object" && !Array.isArray(policy.items)
    ? Object.fromEntries(Object.entries(policy.items).map(([key, rule]) => [key, { ...rule }]))
    : {};
  return {
    scenario: SCENARIO_PRESETS.some((item) => item.id === settings.scenario) ? settings.scenario : "custom",
    ...(Array.isArray(settings.entity_types) ? { entity_types: [...settings.entity_types] } : {}),
    ...(Array.isArray(settings.extra_rule_ids) ? { extra_rule_ids: [...settings.extra_rule_ids] } : {}),
    ...(typeof settings.seal_region_enabled === "boolean" ? { seal_region_enabled: settings.seal_region_enabled } : {}),
    ...(typeof settings.signature_region_enabled === "boolean" ? { signature_region_enabled: settings.signature_region_enabled } : {}),
    ...(typeof settings.qrcode_region_enabled === "boolean" ? { qrcode_region_enabled: settings.qrcode_region_enabled } : {}),
    ...(typeof settings.logo_region_enabled === "boolean" ? { logo_region_enabled: settings.logo_region_enabled } : {}),
    output_policy: {
      types: Object.fromEntries(Object.entries(policy.types || {}).map(([type, rule]) => [type, { ...rule }])),
      ...(Object.keys(items).length ? { items } : {}),
      redact_names: policy.redact_names === true,
    },
    column_rules: Array.isArray(settings.column_rules) ? settings.column_rules.map((rule) => ({ ...rule, header: { ...rule.header }, sheets: [...(rule.sheets || [])] })) : [],
  };
}

export function resolveDocumentSelection(doc, fallbacks = {}) {
  const settings = doc?.sourceFile?.processingOptions || {};
  const entityTypes = Array.isArray(settings.entity_types)
    ? [...settings.entity_types]
    : Array.isArray(doc?.entityTypes)
      ? [...doc.entityTypes]
      : Array.isArray(doc?.redactionMap?.entity_types)
        ? [...doc.redactionMap.entity_types]
        : [...(fallbacks.entityTypes || [])];
  const extraRuleIds = Array.isArray(settings.extra_rule_ids)
    ? [...settings.extra_rule_ids]
    : [...(fallbacks.extraRuleIds || [])];
  return {
    entityTypes,
    extraRuleIds,
    sealRegionEnabled: typeof settings.seal_region_enabled === "boolean"
      ? settings.seal_region_enabled
      : Boolean(fallbacks.sealRegionEnabled ?? true),
    signatureRegionEnabled: typeof settings.signature_region_enabled === "boolean"
      ? settings.signature_region_enabled
      : Boolean(fallbacks.signatureRegionEnabled ?? true),
    qrcodeRegionEnabled: typeof settings.qrcode_region_enabled === "boolean"
      ? settings.qrcode_region_enabled
      : Boolean(fallbacks.qrcodeRegionEnabled ?? true),
    logoRegionEnabled: typeof settings.logo_region_enabled === "boolean"
      ? settings.logo_region_enabled
      : Boolean(fallbacks.logoRegionEnabled ?? true),
  };
}

export function withDocumentSelectionOptions(settings, selection = {}) {
  const base = processingOptionsFor({ sourceFile: { processingOptions: settings } });
  return {
    ...base,
    scenario: "custom",
    ...(Array.isArray(selection.entityTypes) ? { entity_types: [...selection.entityTypes] } : {}),
    ...(Array.isArray(selection.extraRuleIds) ? { extra_rule_ids: [...selection.extraRuleIds] } : {}),
    ...(typeof selection.sealRegionEnabled === "boolean" ? { seal_region_enabled: selection.sealRegionEnabled } : {}),
    ...(typeof selection.signatureRegionEnabled === "boolean" ? { signature_region_enabled: selection.signatureRegionEnabled } : {}),
    ...(typeof selection.qrcodeRegionEnabled === "boolean" ? { qrcode_region_enabled: selection.qrcodeRegionEnabled } : {}),
    ...(typeof selection.logoRegionEnabled === "boolean" ? { logo_region_enabled: selection.logoRegionEnabled } : {}),
  };
}

export function outputDefaultsFor(settings, redactionMode = "placeholder") {
  const copy = processingOptionsFor({ sourceFile: { processingOptions: settings } });
  copy.column_rules = [];
  copy.output_policy.redact_names = false;
  delete copy.output_policy.items;
  validateProcessingOptions(copy);
  if (!["placeholder", "black_box", "asterisk"].includes(redactionMode)) throw new Error("默认脱敏方式无效");
  return { types: copy.output_policy.types, redaction_mode: redactionMode };
}

export function readOutputDefaults(storage, key) {
  if (!key) return null;
  try {
    const parsed = JSON.parse(storage.getItem(key) || "null");
    if (!parsed || !parsed.types || typeof parsed.types !== "object" || Array.isArray(parsed.types)) return null;
    return outputDefaultsFor({ output_policy: { types: parsed.types } }, parsed.redaction_mode);
  } catch { return null; }
}

export function scenarioSelection(settings, scenario, selectedTypes) {
  const preset = SCENARIO_PRESETS.find((item) => item.id === scenario);
  if (!preset) throw new Error("识别场景无效");
  return { ...settings, scenario, entity_types: [...(preset.types || selectedTypes)] };
}

function validateStrategyRule(rule, type = null) {
  if (!rule || typeof rule !== "object" || !OUTPUT_MODES.some(([mode]) => mode === rule.mode)) throw new Error("脱敏策略无效");
  if (rule.mode === "date_shift" && type && type !== "DATE") throw new Error("日期偏移仅适用于日期");
  if (rule.mode === "money" && type && type !== "MONEY") throw new Error("金额变换仅适用于金额");
  if (rule.mode === "partial" && [rule.keep_start, rule.keep_end].some((n) => !Number.isInteger(n) || n < 0 || n > 100)) throw new Error("保留字符数应为 0–100 的整数");
  if (rule.mode === "date_shift" && (!Number.isInteger(rule.days) || Math.abs(rule.days) > 36500)) throw new Error("日期偏移应为 ±36500 天以内的整数");
  if (rule.mode === "money" && [rule.multiply, rule.add].some((n) => !/^-?\d{1,12}(?:\.\d{1,8})?$/.test(String(n)))) throw new Error("金额参数最多 12 位整数、8 位小数");
}

export function validateProcessingOptions(settings) {
  if (settings.column_rules.length > 100) throw new Error("列规则最多 100 条");
  for (const rule of settings.column_rules) {
    if (!String(rule.header?.pattern || "").trim()) throw new Error("请填写每条列规则的表头");
    if (String(rule.header.pattern).length > 200) throw new Error("表头匹配条件不能超过 200 字");
    if (rule.action === "redact" && !rule.entity_type) throw new Error("整列脱敏需要选择字段类型");
    if (!Number.isInteger(rule.header_row) || rule.header_row < 1 || rule.header_row > 1048575) throw new Error("表头行必须是有效行号");
    if (rule.start_row != null && (!Number.isInteger(rule.start_row) || rule.start_row <= rule.header_row)) throw new Error("数据起始行必须大于表头行");
    if (rule.end_row != null && (!Number.isInteger(rule.end_row) || rule.end_row < (rule.start_row || rule.header_row + 1))) throw new Error("数据结束行不能早于起始行");
  }
  for (const [type, rule] of Object.entries(settings.output_policy.types || {})) {
    validateStrategyRule(rule, type);
  }
  for (const [key, rule] of Object.entries(settings.output_policy.items || {})) {
    if (!String(key || "").trim()) throw new Error("单字段策略键名无效");
    validateStrategyRule(rule, null);
  }
  return settings;
}

export function outputPolicyWarning(settings) {
  const allRules = [
    ...Object.values(settings?.output_policy?.types || {}),
    ...Object.values(settings?.output_policy?.items || {}),
  ];
  return allRules.some((rule) => !["placeholder", "keep"].includes(rule.mode));
}

export function formatOutputRuleSummary(rule, { fallbackLabel = "跟随整体" } = {}) {
  if (!rule || !rule.mode) return fallbackLabel;
  if (rule.mode === "placeholder") return "占位符";
  if (rule.mode === "full") return rule.mask === "█" ? "涂黑 █" : `遮盖 (${rule.mask || "*"})`;
  if (rule.mode === "partial") return `首${rule.keep_start ?? 3}尾${rule.keep_end ?? 4}`;
  if (rule.mode === "keep") return "保留原文";
  if (rule.mode === "blank") return "置空";
  if (rule.mode === "date_shift") {
    const days = Number(rule.days ?? 30);
    return `偏移${days >= 0 ? `+${days}` : days}天`;
  }
  if (rule.mode === "money") {
    const add = Number(rule.add || 0);
    return `×${rule.multiply ?? "1.00"}${add ? (add > 0 ? `+${rule.add}` : `${rule.add}`) : ""}`;
  }
  return fallbackLabel;
}

function shiftDateString(original, days) {
  const match = /^(?<year>\d{4})(?<sep>[-/.\u5e74])(?<month>\d{1,2})(?<sep2>[-/.\u6708])(?<day>\d{1,2})(?<end>\u65e5?)$/.exec(String(original || ""));
  if (!match?.groups) return null;
  const { year, sep, month, sep2, day, end } = match.groups;
  const validPair = (sep === sep2 && ["-", "/", "."].includes(sep)) || (sep.charCodeAt(0) === 0x5e74 && sep2.charCodeAt(0) === 0x6708);
  if (!validPair) return null;
  const y = Number(year), m = Number(month), d = Number(day);
  const dt = new Date(Date.UTC(y, m - 1, d));
  if (dt.getUTCFullYear() !== y || dt.getUTCMonth() !== m - 1 || dt.getUTCDate() !== d) return null;
  dt.setUTCDate(dt.getUTCDate() + Number(days || 0));
  const ny = dt.getUTCFullYear();
  if (ny < 1 || ny > 9999) return null;
  const nm = String(dt.getUTCMonth() + 1).padStart(month.length, "0");
  const nd = String(dt.getUTCDate()).padStart(day.length, "0");
  return `${String(ny).padStart(4, "0")}${sep}${nm}${sep2}${nd}${end}`;
}

function transformMoneyString(original, strategy) {
  const raw = String(original || "");
  const accounting = raw.startsWith("(") && raw.endsWith(")");
  const body = accounting ? raw.slice(1, -1) : raw;
  const match = /^(?<lead_sign>[+-]?)(?<prefix>(?:人民币|RMB|CNY|USD|HKD|[¥￥$€£])?\s*)(?<sign>[+-]?)(?<number>\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)(?<suffix>\s*(?:元|万元|亿元|美元|港元|人民币)?)$/i.exec(body);
  if (!match?.groups) return null;
  const { lead_sign, prefix, sign, number, suffix } = match.groups;
  if ((lead_sign && sign) || (accounting && (lead_sign || sign))) return null;
  const cleanNum = number.replace(/,/g, "");
  const origSign = lead_sign || sign;
  const val = Number((accounting || origSign === "-" ? "-" : "") + cleanNum);
  const mul = Number(strategy.multiply ?? 1);
  const add = Number(strategy.add ?? 0);
  if (!Number.isFinite(val) || !Number.isFinite(mul) || !Number.isFinite(add)) return null;
  const res = val * mul + add;
  const places = number.includes(".") ? number.split(".")[1].length : 0;
  let rendered = Math.abs(res).toFixed(Math.max(places, 8));
  if (rendered.includes(".")) {
    let [whole, frac] = rendered.split(".");
    frac = frac.replace(/0+$/, "").padEnd(places, "0");
    rendered = whole + (frac ? `.${frac}` : "");
  }
  if (number.includes(",")) {
    const [whole, dot, frac] = rendered.partition ? rendered.partition(".") : [rendered.split(".")[0], rendered.includes(".") ? "." : "", rendered.split(".")[1] || ""];
    rendered = whole.replace(/\B(?=(\d{3})+(?!\d))/g, ",") + dot + frac;
  }
  const outSign = res < 0 ? "-" : origSign === "+" ? "+" : "";
  if (accounting && res < 0) return `(${prefix}${rendered}${suffix})`;
  return lead_sign ? `${outSign}${prefix}${rendered}${suffix}` : `${prefix}${outSign}${rendered}${suffix}`;
}

export function computeStrategyReplacement(item, strategy) {
  const mode = strategy?.mode;
  const original = String(item?.original_text || "");
  if (!mode || mode === "placeholder") return [item.redacted_text, "placeholder"];
  if (mode === "keep") return [original, "keep"];
  if (mode === "blank") return ["", "blank"];
  if (mode === "full" || mode === "partial") {
    const chars = Array.from(original);
    let start = mode === "partial" ? Number(strategy.keep_start ?? 0) : 0;
    let end = mode === "partial" ? Number(strategy.keep_end ?? 0) : 0;
    if (start + end >= chars.length) { start = 0; end = 0; }
    const mask = String(strategy.mask || "*")[0] || "*";
    const masked = chars.map((ch, idx) => (idx < start || idx >= chars.length - end || /\s/u.test(ch) ? ch : mask)).join("");
    return [masked, mode];
  }
  if (mode === "date_shift") {
    const shifted = shiftDateString(original, Number(strategy.days ?? 30));
    return shifted !== null ? [shifted, "date_shift"] : [item.redacted_text, "placeholder"];
  }
  if (mode === "money") {
    const transformed = transformMoneyString(original, strategy);
    return transformed !== null ? [transformed, "money"] : [item.redacted_text, "placeholder"];
  }
  return [item.redacted_text, "placeholder"];
}

export function applyOutputPolicyToItems(items, outputPolicy) {
  if (!Array.isArray(items)) return [];
  const typeRules = outputPolicy?.types || {};
  const itemRules = outputPolicy?.items || {};
  return items.map((item) => {
    let chosen = itemRules[item.id] || itemRules[item.redacted_text] || itemRules[item.original_text] || typeRules[item.entity_type];
    if (chosen && chosen.mode === "date_shift" && item.entity_type !== "DATE") chosen = typeRules[item.entity_type];
    if (chosen && chosen.mode === "money" && item.entity_type !== "MONEY") chosen = typeRules[item.entity_type];
    if (chosen) {
      const [rendered, mode] = computeStrategyReplacement(item, chosen);
      return { ...item, rendered_text: rendered, output_mode: mode };
    }
    const copy = { ...item };
    delete copy.rendered_text;
    delete copy.output_mode;
    return copy;
  });
}
