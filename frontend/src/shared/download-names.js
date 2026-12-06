// Number exported redacted copies; stored workspace names and archive members stay stable.
const EXPORT_STEM = /^(?:.+_(?:占位符脱敏|星号脱敏|脱敏|涂黑|redacted|blacked_out|masked)|脱敏文件|redacted)$/i;
const STORAGE_KEY = "szzz.redacted-download-numbers.v1";
const sessionNumbers = new Map();

function exportParts(filename) {
  const dot = filename.lastIndexOf(".");
  if (dot <= 0) return null;
  const stem = filename.slice(0, dot);
  return EXPORT_STEM.test(stem) ? { stem, extension: filename.slice(dot) } : null;
}

function readNumbers() {
  try {
    const value = JSON.parse(globalThis.localStorage?.getItem(STORAGE_KEY) || "{}");
    return value && typeof value === "object" && !Array.isArray(value) ? value : {};
  } catch { return {}; }
}

export async function nextDownloadName(filename) {
  const parts = exportParts(filename);
  if (!parts) return filename;
  const reserve = () => {
    const numbers = readNumbers();
    const saved = Number(numbers[filename]);
    const previous = Number.isSafeInteger(saved) && saved > 0 ? saved : 0;
    const number = Math.max(previous, sessionNumbers.get(filename) || 0) + 1;
    sessionNumbers.set(filename, number);
    try {
      globalThis.localStorage?.setItem(STORAGE_KEY, JSON.stringify({ ...numbers, [filename]: number }));
    } catch { /* Downloads still work when browser storage is unavailable. */ }
    return `${parts.stem}_${number}${parts.extension}`;
  };
  // Reserve in one operation across tabs when the browser supports Web Locks.
  const locks = globalThis.navigator?.locks;
  return locks ? locks.request(STORAGE_KEY, reserve) : reserve();
}
