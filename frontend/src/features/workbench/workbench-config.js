import { recognitionReviewPatch } from "../review/review-state.js";
import { SAMPLE_NAME, SAMPLE_REDACTION, SAMPLE_TEXT } from "./sample-document.js";
import {
  SUPPORTED_RESTORE_SUFFIXES,
  SUPPORTED_UPLOAD_SUFFIXES,
  isSupportedUpload,
} from "../../shared/files.js";

export { SUPPORTED_RESTORE_SUFFIXES, SUPPORTED_UPLOAD_SUFFIXES, isSupportedUpload };

export const API_BASE = "";
export const ENTITY_LABELS = {
  PERSON: "人名",
  ORGANIZATION: "组织机构全称",
  ORGANIZATION_ABBR: "组织机构简称",
  PROJECT_NAME: "项目名称",
  HONORIFIC: "称谓",
  JOB_TITLE: "职位",
  FILE_NAME: "文件名称",
  LEGAL_REGULATION: "法律法规",
  POLICY_DOCUMENT: "政策文件",
  LOCATION: "地址",
  PHONE: "电话号码",
  EMAIL: "邮箱",
  ID_CARD: "身份证号",
  BANK_ACCOUNT: "银行账号",
  SOCIAL_CREDIT_CODE: "统一社会信用代码",
  LAWYER_LICENSE_NUMBER: "律师执业证编号",
  POLICY_DOCUMENT_NUMBER: "政策文件编号",
  OTHER_NUMBER: "其他编号",
  TAX_ID: "税务编号",
  CASE_NUMBER: "案号",
  STOCK_CODE: "证券代码",
  MONEY: "金额",
  DATE: "日期",
  TIME: "时间",
  IP: "IP",
  LICENSE_PLATE: "车牌",
  WECHAT: "微信号",
  POSTAL_CODE: "邮编",
  QQ: "QQ号",
  MAC: "MAC地址",
  URL: "网址",
  IMEI: "IMEI",
  ACCOUNT: "账号",
  OTHER: "其他",
  EMPTY_FIELD: "待填字段",
};

export const RESULT_ONLY_ENTITY_LABELS = {
  SEAL: "印章/签章",
};

export const LEGACY_DEFAULT_ENTITY_TYPES = ["PERSON", "ORGANIZATION", "ORGANIZATION_ABBR", "ID_CARD", "PHONE", "EMAIL", "BANK_ACCOUNT", "SOCIAL_CREDIT_CODE"];
export const DEFAULT_ENTITY_TYPES = [
  "PERSON",
  "ORGANIZATION",
  "ORGANIZATION_ABBR",
  "PROJECT_NAME",
  "JOB_TITLE",
  "FILE_NAME",
  "LEGAL_REGULATION",
  "POLICY_DOCUMENT",
  "LOCATION",
  "ID_CARD",
  "PHONE",
  "EMAIL",
  "BANK_ACCOUNT",
  "SOCIAL_CREDIT_CODE",
  "LAWYER_LICENSE_NUMBER",
  "POLICY_DOCUMENT_NUMBER",
  "CASE_NUMBER",
  "STOCK_CODE",
  "OTHER_NUMBER",
  "MONEY",
  "DATE",
  "TIME",
  "IP",
  "MAC",
  "URL",
  "POSTAL_CODE",
  "LICENSE_PLATE",
];
// HONORIFIC (称谓) is part of JOB_TITLE (职位) now; older saved selections are moved over.
export const RETIRED_ENTITY_TYPES = ["TAX_ID", "WECHAT", "QQ", "IMEI", "ACCOUNT", "OTHER", "HONORIFIC"];
export const mergeEntityType = (type) => (type === "HONORIFIC" ? "JOB_TITLE" : type);
export const ENTITY_TYPE_GROUPS = {
  number: "号码类敏感信息",
  proper_noun: "专有名词",
  geo_time: "地理与时间信息",
  custom: "自定义类型",
  extension: "扩展类型",
};
export const ENTITY_TYPE_GROUP_BY_ID = {
  SOCIAL_CREDIT_CODE: "number",
  BANK_ACCOUNT: "number",
  ID_CARD: "number",
  PHONE: "number",
  LAWYER_LICENSE_NUMBER: "number",
  POLICY_DOCUMENT_NUMBER: "number",
  CASE_NUMBER: "number",
  STOCK_CODE: "number",
  EMAIL: "number",
  MONEY: "number",
  OTHER_NUMBER: "number",
  PERSON: "proper_noun",
  ORGANIZATION: "proper_noun",
  ORGANIZATION_ABBR: "proper_noun",
  PROJECT_NAME: "proper_noun",
  HONORIFIC: "proper_noun",
  JOB_TITLE: "proper_noun",
  FILE_NAME: "proper_noun",
  LEGAL_REGULATION: "proper_noun",
  POLICY_DOCUMENT: "proper_noun",
  LOCATION: "geo_time",
  DATE: "geo_time",
  POSTAL_CODE: "geo_time",
  TIME: "geo_time",
};
export const RETIRED_EXTRA_RULES = [
  "wechat",
  "qq",
  "imei",
  "account-legal",
  "username",
  "cn-province",
  "cn-name",
  "en-name",
];
export const SELECTABLE_ENTITY_TYPES = Object.keys(ENTITY_LABELS).filter(
  (type) => type !== "EMPTY_FIELD" && !RETIRED_ENTITY_TYPES.includes(type)
);
export const ENTITY_TYPE_STORAGE_KEY = "szzz-entity-types";
export const EXTRA_RULE_STORAGE_KEY = "szzz-extra-rules";
export const SEAL_REGION_STORAGE_KEY = "szzz-seal-region-enabled";
export const SIGNATURE_REGION_STORAGE_KEY = "szzz-signature-region-enabled";
export const QRCODE_REGION_STORAGE_KEY = "szzz-qrcode-region-enabled";
export const LOGO_REGION_STORAGE_KEY = "szzz-logo-region-enabled";
export const PANEL_STORAGE_KEY = "szzz-workbench-panels";
export const REGION_SECTION_KEY = "__regions";

// A switched-off subtype is kept in the entity-type list as "-<TYPE>.<subtype>".
export function subtypeToken(subtypeId) {
  return `-${subtypeId}`;
}

export function isSubtypeToken(value) {
  return String(value || "").startsWith("-");
}

export function selectedTypeCount(entityTypes) {
  return (entityTypes || []).filter((value) => !isSubtypeToken(value)).length;
}

export function isLegacyDefaultEntityTypes(values) {
  if (!Array.isArray(values)) return false;
  const set = new Set(values);
  return set.size === LEGACY_DEFAULT_ENTITY_TYPES.length && LEGACY_DEFAULT_ENTITY_TYPES.every((item) => set.has(item));
}

export function cleanEntityTypes(values, fallback = DEFAULT_ENTITY_TYPES) {
  return [
    ...new Set(
      (Array.isArray(values) ? values : fallback)
        .map((value) => String(value || "").trim())
        .map(mergeEntityType)
        .filter((value) => value && !RETIRED_ENTITY_TYPES.includes(value))
    ),
  ];
}

export function cleanExtraRules(values) {
  return [
    ...new Set(
      (Array.isArray(values) ? values : [])
        .map((value) => String(value || "").trim())
        .filter((value) => value && !RETIRED_EXTRA_RULES.includes(value))
    ),
  ];
}

export function splitDictionaryValues(value) {
  return [
    ...new Set(
      String(value || "")
        .split(/\r?\n|[,，;；]+/)
        .map((item) => item.trim())
        .filter(Boolean)
    ),
  ];
}

export function loadEntityTypes() {
  try {
    const scoped = userScopedKey(ENTITY_TYPE_STORAGE_KEY);
    if (!scoped) return [...DEFAULT_ENTITY_TYPES];
    const raw = JSON.parse(
      window.localStorage.getItem(scoped) || "null"
    );
    if (Array.isArray(raw)) {
      const next = cleanEntityTypes(raw, []).filter(
        (type) =>
          SELECTABLE_ENTITY_TYPES.includes(type) || String(type).startsWith("CUSTOM_") || isSubtypeToken(type)
      );
      if (isLegacyDefaultEntityTypes(next)) return [...DEFAULT_ENTITY_TYPES];
      if (selectedTypeCount(next)) return next;
    }
  } catch {
    /* ignore */
  }
  return [...DEFAULT_ENTITY_TYPES];
}

export function loadExtraRuleIds() {
  try {
    const scoped = userScopedKey(EXTRA_RULE_STORAGE_KEY);
    if (!scoped) return [];
    const raw = JSON.parse(
      window.localStorage.getItem(scoped) || "null"
    );
    if (Array.isArray(raw)) {
      return cleanExtraRules(raw);
    }
  } catch {
    /* ignore */
  }
  return [];
}

// Both side panels start expanded every time the workbench opens.
export function loadPanelPrefs() {
  return { left: true, right: true };
}

export function savePanelPref(side, open) {
  try {
    window.localStorage.setItem(PANEL_STORAGE_KEY, JSON.stringify({ ...loadPanelPrefs(), [side]: open }));
  } catch {
    /* keep the current-session layout */
  }
}

export function loadSealRegionEnabled() {
  try {
    const scoped = userScopedKey(SEAL_REGION_STORAGE_KEY);
    if (!scoped) return true;
    const stored = window.localStorage.getItem(scoped);
    return stored === null ? true : stored === "1";
  } catch {
    return true;
  }
}

export function loadSignatureRegionEnabled() {
  try {
    const scoped = userScopedKey(SIGNATURE_REGION_STORAGE_KEY);
    if (!scoped) return true;
    const stored = window.localStorage.getItem(scoped);
    return stored === null ? true : stored === "1";
  } catch {
    return true;
  }
}

export function loadQrcodeRegionEnabled() {
  try {
    const scoped = userScopedKey(QRCODE_REGION_STORAGE_KEY);
    if (!scoped) return true;
    const stored = window.localStorage.getItem(scoped);
    return stored === null ? true : stored === "1";
  } catch {
    return true;
  }
}

export function loadLogoRegionEnabled() {
  try {
    const scoped = userScopedKey(LOGO_REGION_STORAGE_KEY);
    if (!scoped) return true;
    const stored = window.localStorage.getItem(scoped);
    return stored === null ? true : stored === "1";
  } catch {
    return true;
  }
}

export const MANUAL_TYPES = Object.entries(ENTITY_LABELS).filter(
  ([type]) => type !== "EMPTY_FIELD" && !RETIRED_ENTITY_TYPES.includes(type)
);

export const SEAL_SUBTYPES = [
  { id: "SEAL.circle", label: "圆形公章", example: "单位公章、专用章（红章及黑白扫描章）" },
  { id: "SEAL.oval", label: "椭圆印章", example: "合同专用章、发票专用章、财务章" },
  { id: "SEAL.square", label: "方形印章", example: "法定代表人章、个人名章（篆体印）" },
  { id: "SEAL.edge", label: "骑缝章", example: "跨页边缘防伪骑缝章" },
];

export const SIGNATURE_SUBTYPES = [
  { id: "SIGNATURE.cursive", label: "签署区手写签字", example: "法定代表人、授权代表、当事人连笔签字" },
  { id: "SIGNATURE.blue_ink", label: "蓝黑墨水签名", example: "证书、审批单、合同手写签批" },
];

export const QRCODE_SUBTYPES = [
  { id: "QRCODE.invoice", label: "发票与票据二维码", example: "电子发票左上角查验码（含税号、金额、日期）" },
  { id: "QRCODE.contract", label: "合同与公证查验码", example: "电子签章、公证书、检测报告扫码验真二维码" },
];

export const LOGO_SUBTYPES = [
  { id: "LOGO.header", label: "跨页页眉 / 页脚徽标", example: "多页合同、报告、标书中重复出现的企业商标与抬头图标" },
  { id: "LOGO.corner", label: "页面四角独立商标", example: "封面、函件顶部角落的企业 Logo（也可框选 1 处查找全篇相似图形）" },
];

export const REGION_TYPE_OPTIONS = [
  ["Logo/图形", "Logo / 图形"],
  ["印章/签章", "印章 / 签章"],
  ["圆形公章", "圆形公章"],
  ["椭圆章", "椭圆章"],
  ["手写签名", "手写签名"],
  ["二维码", "二维码 / 条码"],
  ["人工框选", "人工框选区域"],
];

export const REGION_TEXT_LABELS = {
  圆形公章: "圆形公章",
  椭圆印章: "椭圆印章",
  椭圆章: "椭圆章",
  方形印章: "方形印章",
  骑缝章: "骑缝章",
  手写签名: "手写签名",
  二维码: "二维码",
  企业Logo: "Logo/图形",
  "Logo/图形": "Logo/图形",
  "印章/签章": "印章/签章",
  不明文字: "不明文字",
  人工框选: "人工框选",
  自动识别: "自动识别",
};

export function makeDocId() {
  return `doc_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`;
}

export function makeScratchDocId() {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return crypto.randomUUID();
  }
  return "xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx".replace(/[xy]/g, (ch) => {
    const r = (Math.random() * 16) | 0;
    const v = ch === "x" ? r : (r & 0x3) | 0x8;
    return v.toString(16);
  });
}

export function uniqueScratchName(baseName, docs = []) {
  const existing = new Set(
    (Array.isArray(docs) ? docs : [])
      .filter((doc) => doc && !doc.isDraft)
      .map((doc) => String(doc.name || doc.sourceFile?.name || "").trim())
      .filter(Boolean)
  );
  if (!existing.has(baseName)) return baseName;
  const dot = baseName.lastIndexOf(".");
  const stem = dot > 0 ? baseName.slice(0, dot) : baseName;
  const ext = dot > 0 ? baseName.slice(dot) : "";
  let index = 2;
  while (existing.has(`${stem} ${index}${ext}`)) {
    index += 1;
  }
  return `${stem} ${index}${ext}`;
}

export function createDocument(partial = {}) {
  return {
    id: makeDocId(),
    name: "未上传文本",
    isDraft: true,
    sourceText: "",
    redactedText: "",
    redactionMap: null,
    hints: [],
    selectedId: null,
    sourceMode: "edit",
    sourceFile: null,
    uploading: false,
    recognitionError: "",
    exported: { redacted: false, map: false, report: false },
    excelView: { zoom: 1, fit: true, scrollLeft: 0, scrollTop: 0, scrollRatioX: 0, scrollRatioY: 0, sheetIndex: 0 },
    ...partial,
  };
}

export function makeDraftDocument() {
  const draft = createDocument({
    id: "draft",
    name: SAMPLE_NAME,
    isDraft: true,
    sourceText: SAMPLE_TEXT,
    sourceFile: { name: `${SAMPLE_NAME}.txt`, type: "text", pdfMeta: null },
  });
  return {
    ...draft,
    redactedText: SAMPLE_REDACTION.redacted_text,
    sourceMode: "review",
    ...recognitionReviewPatch(draft, SAMPLE_REDACTION),
  };
}

export const REGEX_CATALOG_STORAGE_KEY = "szzz-regex-catalog-cache-v1";
export const WHITELIST_STORAGE_KEY = "szzz-whitelist-cache-v1";
export const BLACKLIST_STORAGE_KEY = "szzz-blacklist-cache-v1";
export const CUSTOM_TYPES_STORAGE_KEY = "szzz-custom-types-cache-v1";
export const CUSTOM_CATEGORIES_STORAGE_KEY = "szzz-custom-categories-cache-v1";
export const WORKSPACES_STORAGE_KEY = "szzz-workspaces-cache-v1";

export const BUILTIN_CATALOG_TYPES = SELECTABLE_ENTITY_TYPES.map((id) => ({
  id,
  label: ENTITY_LABELS[id],
  hint: "",
  extension: !ENTITY_TYPE_GROUP_BY_ID[id],
  group: ENTITY_TYPE_GROUP_BY_ID[id] || "extension",
  subtypes: [],
}));

let _activeCacheUserId = "";
let _memoryCatalog = null;
let _memoryWhitelist = null;
let _memoryBlacklist = null;
let _memoryCustomTypes = null;
let _memoryCustomCategories = null;
let _inFlightCatalog = null;
let _inFlightWhitelist = null;
let _inFlightBlacklist = null;
let _inFlightCustomTypes = null;
let _inFlightPreferences = null;

export function userScopedKey(baseKey, userId = _activeCacheUserId) {
  const uid = String(userId || "").trim();
  return uid ? `${baseKey}:${uid}` : "";
}

export function getActiveCacheUser() {
  return _activeCacheUserId;
}

export function setActiveCacheUser(userId) {
  const next = String(userId || "").trim();
  try {
    // Purge legacy un-scoped shared cache keys so no cross-account data ever lingers in localStorage.
    window.localStorage.removeItem(WORKSPACES_STORAGE_KEY);
    window.localStorage.removeItem(WHITELIST_STORAGE_KEY);
    window.localStorage.removeItem(BLACKLIST_STORAGE_KEY);
    window.localStorage.removeItem(CUSTOM_TYPES_STORAGE_KEY);
    window.localStorage.removeItem(CUSTOM_CATEGORIES_STORAGE_KEY);
    window.localStorage.removeItem(ENTITY_TYPE_STORAGE_KEY);
    window.localStorage.removeItem(EXTRA_RULE_STORAGE_KEY);
    window.localStorage.removeItem(SEAL_REGION_STORAGE_KEY);
    window.localStorage.removeItem(SIGNATURE_REGION_STORAGE_KEY);
    window.localStorage.removeItem(QRCODE_REGION_STORAGE_KEY);
    window.localStorage.removeItem(LOGO_REGION_STORAGE_KEY);
    window.localStorage.removeItem("szzz.redactionMode");
  } catch {
    /* ignore */
  }
  if (_activeCacheUserId === next) return;
  _activeCacheUserId = next;
  _memoryWhitelist = null;
  _memoryBlacklist = null;
  _memoryCustomTypes = null;
  _memoryCustomCategories = null;
  _inFlightWhitelist = null;
  _inFlightBlacklist = null;
  _inFlightCustomTypes = null;
  _inFlightPreferences = null;
  syncCustomTypeLabels([]);
}

export function syncCatalogMetadata(payload) {
  if (!payload || !Array.isArray(payload.types)) return;
  for (const type of payload.types) {
    if (!type || !type.id || RETIRED_ENTITY_TYPES.includes(type.id)) continue;
    if (!ENTITY_LABELS[type.id] && type.label) {
      ENTITY_LABELS[type.id] = type.label;
    }
    if (type.group && type.group !== "extension" && !ENTITY_TYPE_GROUP_BY_ID[type.id]) {
      ENTITY_TYPE_GROUP_BY_ID[type.id] = type.group;
    }
    if (!SELECTABLE_ENTITY_TYPES.includes(type.id)) {
      SELECTABLE_ENTITY_TYPES.push(type.id);
    }
    if (!MANUAL_TYPES.some(([code]) => code === type.id)) {
      MANUAL_TYPES.push([type.id, ENTITY_LABELS[type.id] || type.label || type.id]);
    }
  }
}

export function syncCustomTypeLabels(items) {
  Object.keys(ENTITY_LABELS)
    .filter((key) => key.startsWith("CUSTOM_"))
    .forEach((key) => delete ENTITY_LABELS[key]);
  if (!Array.isArray(items)) return;
  for (const item of items) {
    if (item && item.code && item.name) {
      ENTITY_LABELS[item.code] = item.name;
    }
  }
}

export function buildCatalogTypes(catalogTypes, customTypes = [], customCategories = []) {
  const categoryNames = new Map(
    (Array.isArray(customCategories) ? customCategories : []).map((item) => [item.id, item.name])
  );
  const builtInTypes = Array.isArray(catalogTypes) && catalogTypes.length
    ? catalogTypes
    : BUILTIN_CATALOG_TYPES;
  const merged = [
    ...builtInTypes,
    ...(Array.isArray(customTypes) ? customTypes : [])
      .filter((item) => item && item.enabled !== false && item.code && item.name)
      .map((item) => {
        const defaultDef = `用户自定义脱敏字段：${item.name}`;
        const rawDef = String(item.definition || "").trim();
        const note =
          rawDef && rawDef !== defaultDef && rawDef !== "用户自定义脱敏字段"
            ? rawDef
            : "";
        return {
          id: item.code,
          customId: item.id,
          label: item.name,
          hint: note,
          examples: Array.isArray(item.examples) ? item.examples : [],
          extension: false,
          group: `custom:${item.category_id || "uncategorized"}`,
          groupLabel: categoryNames.get(item.category_id) || "自定义字段",
          custom: true,
        };
      }),
  ];
  return merged
    .filter((type) => type && type.id && !RETIRED_ENTITY_TYPES.includes(type.id))
    .map((type) => ({
      ...type,
      label: ENTITY_LABELS[type.id] || type.label || type.id,
      group: type.group || ENTITY_TYPE_GROUP_BY_ID[type.id] || "extension",
    }));
}

export function buildTypeOptions(catalogTypes = [], customTypes = []) {
  const seen = new Set();
  const options = [];
  const baseTypes = Array.isArray(catalogTypes) && catalogTypes.length
    ? catalogTypes.map((item) => [item.id, ENTITY_LABELS[item.id] || item.label || item.id])
    : MANUAL_TYPES;
  for (const [code, label] of baseTypes) {
    if (!code || code === "EMPTY_FIELD" || RETIRED_ENTITY_TYPES.includes(code) || seen.has(code)) continue;
    seen.add(code);
    options.push([code, ENTITY_LABELS[code] || label || code]);
  }
  for (const [code, label] of MANUAL_TYPES) {
    if (!code || code === "EMPTY_FIELD" || RETIRED_ENTITY_TYPES.includes(code) || seen.has(code)) continue;
    seen.add(code);
    options.push([code, label]);
  }
  for (const item of Array.isArray(customTypes) ? customTypes : []) {
    if (!item || item.enabled === false || !item.code || !item.name || seen.has(item.code)) continue;
    seen.add(item.code);
    options.push([item.code, item.name]);
  }
  return options;
}

export async function createCustomTypeShared({
  postJson,
  name,
  definition = "",
  exampleText = "",
  examples = [],
  customTypes = [],
}) {
  const cleanName = String(name || "").trim();
  if (!cleanName) return null;
  const list = Array.isArray(customTypes) ? customTypes : [];
  const existing = list.find(
    (item) => String(item?.name || "").trim().toLowerCase() === cleanName.toLowerCase()
  );
  if (existing) {
    return {
      code: existing.code,
      created: existing,
      isNew: false,
      nextCustomTypes: list,
    };
  }
  const initialExamples = Array.from(
    new Set(
      [
        ...(Array.isArray(examples) ? examples : []),
        ...(exampleText && exampleText.length <= 120 ? [exampleText] : []),
      ]
        .map((val) => String(val || "").trim())
        .filter((val) => val && val.length <= 120)
    )
  );
  const cleanDef = String(definition || "").trim() || `用户自定义脱敏字段：${cleanName}`;
  const created = await postJson("/api/redaction-config/custom-types", {
    name: cleanName,
    definition: cleanDef,
    examples: initialExamples,
    enabled: true,
  });
  const nextCustomTypes = [created, ...list.filter((item) => item.id !== created.id)];
  saveCachedCustomTypes(nextCustomTypes);
  return {
    code: created.code,
    created,
    isNew: true,
    nextCustomTypes,
  };
}

export async function updateCustomTypeExamplesShared({
  putJson,
  typeOrId,
  examples,
  name,
  definition,
  customTypes = [],
}) {
  const list = Array.isArray(customTypes) ? customTypes : [];
  const target = list.find(
    (item) => item && (item.id === typeOrId || item.code === typeOrId)
  );
  if (!target) return null;
  const body = {};
  if (Array.isArray(examples)) {
    body.examples = Array.from(
      new Set(
        examples
          .map((val) => String(val || "").trim())
          .filter((val) => val && val.length <= 120)
      )
    );
  }
  if (typeof name === "string" && name.trim()) {
    body.name = name.trim();
  }
  if (typeof definition === "string") {
    const cleanName = body.name || target.name;
    body.definition = definition.trim() || `用户自定义脱敏字段：${cleanName}`;
  }
  const updated = await putJson(
    `/api/redaction-config/custom-types/${encodeURIComponent(target.id)}`,
    body
  );
  const nextCustomTypes = list.map((item) =>
    item.id === target.id ? { ...item, ...updated } : item
  );
  saveCachedCustomTypes(nextCustomTypes);
  return {
    updated,
    nextCustomTypes,
  };
}

export async function appendCustomTypeTermsShared({
  putJson,
  typeCode,
  terms = [],
  customTypes = [],
}) {
  const list = Array.isArray(customTypes) ? customTypes : [];
  const target = list.find((item) => item && item.code === typeCode);
  if (!target) return null;
  const current = Array.isArray(target.examples) ? target.examples : [];
  const currentSet = new Set(current.map((val) => String(val || "").trim()));
  const incoming = (Array.isArray(terms) ? terms : [terms])
    .map((val) => String(val || "").trim())
    .filter((val) => val && val.length <= 120 && !currentSet.has(val));
  if (!incoming.length) {
    return { updated: target, nextCustomTypes: list, added: [] };
  }
  const merged = [...current, ...incoming];
  const res = await updateCustomTypeExamplesShared({
    putJson,
    typeOrId: target.id,
    examples: merged,
    customTypes: list,
  });
  return res ? { ...res, added: incoming } : null;
}

export async function deleteCustomTypeShared({
  deleteJson,
  typeOrId,
  customTypes = [],
}) {
  const list = Array.isArray(customTypes) ? customTypes : [];
  const target = list.find(
    (item) => item && (item.id === typeOrId || item.code === typeOrId)
  );
  if (!target) return null;
  const termCount = Array.isArray(target.examples) ? target.examples.length : 0;
  if (termCount > 0) {
    throw new Error(`自定义字段「${target.name}」下包含 ${termCount} 个词条，请先清空词条后再删除该字段`);
  }
  await deleteJson(`/api/redaction-config/custom-types/${encodeURIComponent(target.id)}`);
  const nextCustomTypes = list.filter((item) => item.id !== target.id);
  saveCachedCustomTypes(nextCustomTypes);
  return {
    deleted: target,
    nextCustomTypes,
  };
}

export function loadCachedRegexCatalog() {
  if (_memoryCatalog) return _memoryCatalog;
  try {
    const raw = JSON.parse(window.localStorage.getItem(REGEX_CATALOG_STORAGE_KEY) || "null");
    if (raw && Array.isArray(raw.types) && raw.types.length > 0) {
      syncCatalogMetadata(raw);
      _memoryCatalog = { types: raw.types, rules: Array.isArray(raw.rules) ? raw.rules : [] };
      return _memoryCatalog;
    }
  } catch {
    /* ignore */
  }
  return { types: BUILTIN_CATALOG_TYPES, rules: [] };
}

export function saveCachedRegexCatalog(payload) {
  if (!payload || !Array.isArray(payload.types) || !payload.types.length) return;
  syncCatalogMetadata(payload);
  _memoryCatalog = { types: payload.types, rules: Array.isArray(payload.rules) ? payload.rules : [] };
  try {
    window.localStorage.setItem(REGEX_CATALOG_STORAGE_KEY, JSON.stringify(_memoryCatalog));
  } catch {
    /* ignore */
  }
}

export function fetchRegexCatalogShared(getJson) {
  if (!_inFlightCatalog) {
    _inFlightCatalog = getJson("/api/regex-catalog")
      .then((data) => {
        saveCachedRegexCatalog(data);
        return data;
      })
      .finally(() => {
        _inFlightCatalog = null;
      });
  }
  return _inFlightCatalog;
}

export function loadCachedWhitelist() {
  if (_memoryWhitelist !== null) return { items: _memoryWhitelist, loaded: true };
  const key = userScopedKey(WHITELIST_STORAGE_KEY);
  if (!key) return { items: [], loaded: false };
  try {
    const raw = JSON.parse(window.localStorage.getItem(key) || "null");
    if (Array.isArray(raw)) {
      _memoryWhitelist = raw;
      return { items: raw, loaded: true };
    }
  } catch {
    /* ignore */
  }
  return { items: [], loaded: false };
}

export function saveCachedWhitelist(items) {
  const clean = Array.isArray(items) ? items : [];
  _memoryWhitelist = clean;
  const key = userScopedKey(WHITELIST_STORAGE_KEY);
  if (!key) return;
  try {
    window.localStorage.setItem(key, JSON.stringify(clean));
  } catch {
    /* ignore */
  }
}

export function updateCachedWhitelist(updater, fallbackCurrent = []) {
  const cached = loadCachedWhitelist();
  const base =
    cached.loaded && Array.isArray(cached.items)
      ? cached.items
      : Array.isArray(fallbackCurrent)
        ? fallbackCurrent
        : [];
  const next = typeof updater === "function" ? updater(base) : updater;
  const clean = Array.isArray(next) ? next : [];
  saveCachedWhitelist(clean);
  return clean;
}

export function fetchWhitelistShared(getJson, { force = false } = {}) {
  if (force || !_inFlightWhitelist) {
    const reqUser = _activeCacheUserId;
    _inFlightWhitelist = getJson("/api/redaction-config/whitelist")
      .then((data) => {
        if (_activeCacheUserId === reqUser) {
          saveCachedWhitelist(data?.items || []);
        }
        return data;
      })
      .finally(() => {
        _inFlightWhitelist = null;
      });
  }
  return _inFlightWhitelist;
}

export function loadCachedBlacklist() {
  if (_memoryBlacklist !== null) return { items: _memoryBlacklist, loaded: true };
  const key = userScopedKey(BLACKLIST_STORAGE_KEY);
  if (!key) return { items: [], loaded: false };
  try {
    const raw = JSON.parse(window.localStorage.getItem(key) || "null");
    if (Array.isArray(raw)) {
      _memoryBlacklist = raw;
      return { items: raw, loaded: true };
    }
  } catch {
    /* ignore */
  }
  return { items: [], loaded: false };
}

export function saveCachedBlacklist(items) {
  const clean = Array.isArray(items) ? items : [];
  _memoryBlacklist = clean;
  const key = userScopedKey(BLACKLIST_STORAGE_KEY);
  if (!key) return;
  try {
    window.localStorage.setItem(key, JSON.stringify(clean));
  } catch {
    /* ignore */
  }
}

export function updateCachedBlacklist(updater, fallbackCurrent = []) {
  const cached = loadCachedBlacklist();
  const base =
    cached.loaded && Array.isArray(cached.items)
      ? cached.items
      : Array.isArray(fallbackCurrent)
        ? fallbackCurrent
        : [];
  const next = typeof updater === "function" ? updater(base) : updater;
  const clean = Array.isArray(next) ? next : [];
  saveCachedBlacklist(clean);
  return clean;
}

export function fetchBlacklistShared(getJson, { force = false } = {}) {
  if (force || !_inFlightBlacklist) {
    const reqUser = _activeCacheUserId;
    _inFlightBlacklist = getJson("/api/redaction-config/blacklist")
      .then((data) => {
        if (_activeCacheUserId === reqUser) {
          saveCachedBlacklist(data?.items || []);
        }
        return data;
      })
      .finally(() => {
        _inFlightBlacklist = null;
      });
  }
  return _inFlightBlacklist;
}

export function loadCachedCustomTypes() {
  if (_memoryCustomTypes !== null) return _memoryCustomTypes;
  const key = userScopedKey(CUSTOM_TYPES_STORAGE_KEY);
  if (!key) return [];
  try {
    const raw = JSON.parse(window.localStorage.getItem(key) || "null");
    if (Array.isArray(raw)) {
      _memoryCustomTypes = raw;
      syncCustomTypeLabels(raw);
      return raw;
    }
  } catch {
    /* ignore */
  }
  return [];
}

export function saveCachedCustomTypes(items) {
  const clean = Array.isArray(items) ? items : [];
  _memoryCustomTypes = clean;
  syncCustomTypeLabels(clean);
  const key = userScopedKey(CUSTOM_TYPES_STORAGE_KEY);
  if (!key) return;
  try {
    window.localStorage.setItem(key, JSON.stringify(clean));
  } catch {
    /* ignore */
  }
}

export function loadCachedCustomCategories() {
  if (_memoryCustomCategories !== null) return _memoryCustomCategories;
  const key = userScopedKey(CUSTOM_CATEGORIES_STORAGE_KEY);
  if (!key) return [];
  try {
    const raw = JSON.parse(window.localStorage.getItem(key) || "null");
    if (Array.isArray(raw)) {
      _memoryCustomCategories = raw;
      return raw;
    }
  } catch {
    /* ignore */
  }
  return [];
}

export function saveCachedCustomCategories(items) {
  const clean = Array.isArray(items) ? items : [];
  _memoryCustomCategories = clean;
  const key = userScopedKey(CUSTOM_CATEGORIES_STORAGE_KEY);
  if (!key) return;
  try {
    window.localStorage.setItem(key, JSON.stringify(clean));
  } catch {
    /* ignore */
  }
}

export function fetchCustomTypesShared(getJson, { force = false } = {}) {
  if (force || !_inFlightCustomTypes) {
    const reqUser = _activeCacheUserId;
    _inFlightCustomTypes = Promise.all([
      getJson("/api/redaction-config/custom-types"),
      getJson("/api/redaction-config/custom-categories"),
    ])
      .then(([typeData, categoryData]) => {
        if (_activeCacheUserId === reqUser) {
          saveCachedCustomTypes(typeData?.items || []);
          saveCachedCustomCategories(categoryData?.items || []);
        }
        return [typeData, categoryData];
      })
      .finally(() => {
        _inFlightCustomTypes = null;
      });
  }
  return _inFlightCustomTypes;
}

export function fetchPreferencesShared(getJson, { force = false } = {}) {
  if (force || !_inFlightPreferences) {
    const reqUser = _activeCacheUserId;
    _inFlightPreferences = getJson("/api/redaction-config/preferences")
      .then((data) => {
        if (reqUser && _activeCacheUserId && _activeCacheUserId !== reqUser) {
          return { ...(data || {}), _staleUser: true };
        }
        return data;
      })
      .finally(() => {
        _inFlightPreferences = null;
      });
  }
  return _inFlightPreferences;
}

export function loadCachedWorkspaces(userId = _activeCacheUserId) {
  const uid = String(userId || "").trim();
  if (!uid) return { items: [], activeId: "", hasCache: false };
  try {
    const key = userScopedKey(WORKSPACES_STORAGE_KEY, uid);
    const raw = key ? JSON.parse(window.localStorage.getItem(key) || "null") : null;
    if (raw && raw.userId === uid && Array.isArray(raw.items)) {
      const items = raw.items.map((item) => createDocument({ ...item, isDraft: false }));
      return {
        items,
        activeId: typeof raw.activeId === "string" ? raw.activeId : items[0]?.id || "",
        hasCache: true,
      };
    }
  } catch {
    /* ignore */
  }
  return { items: [], activeId: "", hasCache: false };
}

export function saveCachedWorkspaces(docs, activeId = "", userId = _activeCacheUserId) {
  const uid = String(userId || "").trim();
  if (!uid) return;
  try {
    const key = userScopedKey(WORKSPACES_STORAGE_KEY, uid);
    if (!key) return;
    let existingById = new Map();
    try {
      const existingRaw = JSON.parse(window.localStorage.getItem(key) || "null");
      if (existingRaw && existingRaw.userId === uid && Array.isArray(existingRaw.items)) {
        existingById = new Map(existingRaw.items.filter(Boolean).map((it) => [it.id, it]));
      }
    } catch {
      /* ignore */
    }
    const list = (Array.isArray(docs) ? docs : [])
      .filter((doc) => doc && !doc.isDraft && !doc.uploading)
      .slice(0, 40)
      .map((doc) => {
        const prev = existingById.get(doc.id);
        const prevRev = Number(prev?.redactionMap?.review_revision) || 0;
        const curRev = Number(doc.redactionMap?.review_revision) || 0;
        const effectiveDoc = prev && prevRev > curRev ? { ...doc, redactionMap: prev.redactionMap, redactedText: prev.redactedText || doc.redactedText } : doc;
        return {
        id: effectiveDoc.id,
        name: effectiveDoc.name,
        kind: effectiveDoc.kind,
        status: effectiveDoc.status,
        parent_id: effectiveDoc.parent_id || null,
        isDraft: false,
        sourceMode: effectiveDoc.sourceMode || "review",
        exported: effectiveDoc.exported || { redacted: false, map: false, report: false },
        sourceText: typeof effectiveDoc.sourceText === "string" && effectiveDoc.sourceText.length <= 16000 ? effectiveDoc.sourceText : "",
        redactedText: typeof effectiveDoc.redactedText === "string" && effectiveDoc.redactedText.length <= 16000 ? effectiveDoc.redactedText : "",
        sourceFile: effectiveDoc.sourceFile
          ? {
              name: effectiveDoc.sourceFile.name,
              type: effectiveDoc.sourceFile.type,
              scratch: Boolean(effectiveDoc.sourceFile.scratch),
              restoredName: effectiveDoc.sourceFile.restoredName || "",
              unmatchedCount: effectiveDoc.sourceFile.unmatchedCount || 0,
              storagePath: effectiveDoc.sourceFile.storagePath || "",
              redactionMode: effectiveDoc.sourceFile.redactionMode,
              ...(effectiveDoc.sourceFile.processingOptions ? { processingOptions: effectiveDoc.sourceFile.processingOptions } : {}),
              renderedMapRevision: effectiveDoc.sourceFile.renderedMapRevision,
              highlightVersion: effectiveDoc.sourceFile.highlightVersion,
              blobUrls: effectiveDoc.sourceFile.blobUrls,
              pdfMeta: effectiveDoc.sourceFile.pdfMeta
                ? {
                    page_count: effectiveDoc.sourceFile.pdfMeta.page_count,
                    engine: effectiveDoc.sourceFile.pdfMeta.engine,
                    pages_using_ocr: effectiveDoc.sourceFile.pdfMeta.pages_using_ocr,
                  }
                : null,
            }
          : null,
        redactionMap: effectiveDoc.redactionMap
          ? {
              statistics: effectiveDoc.redactionMap.statistics,
              redaction_mode: effectiveDoc.redactionMap.redaction_mode,
              review_revision: effectiveDoc.redactionMap.review_revision,
              restorable: effectiveDoc.redactionMap.restorable,
              items: (effectiveDoc.redactionMap.items || []).slice(0, 250),
              regions: effectiveDoc.redactionMap.regions || [],
              exclusions: (effectiveDoc.redactionMap.exclusions || []).slice(0, 100),
              region_exclusions: effectiveDoc.redactionMap.region_exclusions || [],
            }
          : null,
      };
      });
    window.localStorage.setItem(
      key,
      JSON.stringify({ userId: uid, items: list, activeId: String(activeId || "") })
    );
  } catch {
    /* ignore */
  }
}
