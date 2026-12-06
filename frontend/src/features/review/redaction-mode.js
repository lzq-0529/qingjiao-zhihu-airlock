// 脱敏方式: how redacted values are written into the output, the same for every file type.
// The mapping table always keeps the placeholders; only the output changes.

export const DEFAULT_REDACTION_MODE = "placeholder";
export const REDACTION_MODE_STORAGE_KEY = "szzz.redactionMode";

export const REDACTION_MODE_OPTIONS = Object.freeze([
  {
    value: "placeholder",
    label: "占位符（可还原）",
    uploadLabel: "占位符",
    restorable: true,
    statusLabel: "（可还原）",
    hint: "在原位置写入 {{人名_0001}} 这类占位符，可按映射表还原，适合交给 AI",
  },
  {
    value: "black_box",
    label: "涂黑（不可还原）",
    uploadLabel: "涂黑",
    restorable: false,
    statusLabel: "（不可还原）",
    hint: "每个字换成黑块 █，PDF 和图片在原位置涂黑，适合对外提交",
  },
  {
    value: "asterisk",
    label: "星号（不可还原）",
    uploadLabel: "星号",
    restorable: false,
    statusLabel: "（不可还原）",
    hint: "每个字换成星号 *，字数不变，不可还原",
  },
]);

const MODES = new Set(REDACTION_MODE_OPTIONS.map((option) => option.value));
// 转 Word 占位符 was retired; its files already preview as original-layout placeholders.
const RETIRED_MODES = Object.freeze({ word_placeholder: "placeholder" });
const MASK = Object.freeze({ black_box: "█", asterisk: "*" });

export function normalizeRedactionMode(mode) {
  const current = RETIRED_MODES[mode] || mode;
  return MODES.has(current) ? current : DEFAULT_REDACTION_MODE;
}

export function redactionModeOption(mode) {
  const current = normalizeRedactionMode(mode);
  return REDACTION_MODE_OPTIONS.find((option) => option.value === current);
}

export function redactionModeLabel(mode) {
  return redactionModeOption(mode).label;
}

export function isRestorableMode(mode) {
  return normalizeRedactionMode(mode) === "placeholder";
}

/** Same rule as the backend: whitespace stays, every other character becomes the mask. */
export function maskText(original, mode) {
  const character = MASK[normalizeRedactionMode(mode)];
  if (!character) return String(original || "");
  return Array.from(String(original || ""), (value) => (/\s/.test(value) ? value : character)).join("");
}

/** Single mask symbol for compact UI summaries (e.g. recognition result rows). */
export function maskSymbol(mode) {
  return MASK[normalizeRedactionMode(mode)] || "";
}

/** Copies whose redacted_text is what the output shows under `mode`. */
export function renderedItems(items, mode) {
  if (!MASK[normalizeRedactionMode(mode)] && !(items || []).some((item) => typeof item.rendered_text === "string")) return items || [];
  return (items || []).map((item) => {
    if (typeof item.rendered_text === "string") return { ...item, output_token: item.output_token ?? item.redacted_text, redacted_text: item.rendered_text };
    if (MASK[normalizeRedactionMode(mode)]) return { ...item, redacted_text: maskText(item.original_text, mode) };
    return item;
  });
}

export function loadRedactionMode(storage = globalThis.localStorage) {
  try {
    return normalizeRedactionMode(storage?.getItem(REDACTION_MODE_STORAGE_KEY));
  } catch {
    return DEFAULT_REDACTION_MODE;
  }
}

export function saveRedactionMode(mode, storage = globalThis.localStorage) {
  try {
    storage?.setItem(REDACTION_MODE_STORAGE_KEY, normalizeRedactionMode(mode));
  } catch {
    /* storage may be unavailable; the choice still applies to this session */
  }
}
