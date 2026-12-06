import { unitToPointIndex } from "./span-contract.js";

const ZERO_WIDTH_RE = /[\u00ad\u200b\u200c\u200e\u200f\u202a-\u202e\u2060-\u206f\ufeff]+/g;
const BRACKET_VARIANTS = {
  "(": "[(\\uff08]",
  "\uff08": "[(\\uff08]",
  ")": "[)\\uff09]",
  "\uff09": "[)\\uff09]",
  "[": "[\\[\\u3010]",
  "\u3010": "[\\[\\u3010]",
  "]": "[\\]\\u3011]",
  "\u3011": "[\\]\\u3011]",
  ":": "[:\\uff1a]",
  "\uff1a": "[:\\uff1a]",
};

// Same folding as the backend's normalize_whitelist_value, so a hit here is a value the recogniser skipped.
export function foldWhitelistText(value) {
  return String(value || "")
    .replace(ZERO_WIDTH_RE, "")
    .normalize("NFKC")
    .replace(/\s+/g, " ")
    .trim()
    .toLowerCase();
}

export function compactWhitelistText(value) {
  const normalized = String(value || "")
    .replace(ZERO_WIDTH_RE, "")
    .normalize("NFKC")
    .trim()
    .toLowerCase();
  return normalized
    .replace(/(?:(?<=[^\x00-\x7f])\s+|\s+(?=[^\x00-\x7f])|(?<=[()[\]:,])\s+|\s+(?=[()[\]:,])|\r?\n\s*)/g, "")
    .replace(/\s+/g, " ")
    .trim();
}

export function matchesDictionaryValue(a, b) {
  const fa = foldWhitelistText(a);
  const fb = foldWhitelistText(b);
  if (!fa || !fb) return false;
  if (fa === fb) return true;
  const ca = compactWhitelistText(a);
  const cb = compactWhitelistText(b);
  return Boolean(ca && cb && ca === cb);
}

function escapeRegExpChar(ch) {
  return ch.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

export function buildLiteralSearchRegExp(needle) {
  const cleaned = String(needle || "").replace(ZERO_WIDTH_RE, "").trim();
  if (!cleaned) return null;
  const tokens = [];
  let i = 0;
  const n = cleaned.length;
  while (i < n) {
    const ch = cleaned[i];
    if (/\s/.test(ch)) {
      while (i < n && /\s/.test(cleaned[i])) i += 1;
      tokens.push("\\s+");
      continue;
    }
    if (BRACKET_VARIANTS[ch]) {
      tokens.push(BRACKET_VARIANTS[ch]);
    } else {
      tokens.push(escapeRegExpChar(ch));
    }
    i += 1;
    if (i < n && !/\s/.test(cleaned[i])) {
      tokens.push("(?:[\\u00ad\\u200b\\u200c\\u200e\\u200f\\u202a-\\u202e\\u2060-\\u206f\\ufeff]*|\\r?\\n[ \\t]*)");
    }
  }
  try {
    return new RegExp(tokens.join(""), "gi");
  } catch {
    return null;
  }
}

export function findLiteralOccurrenceRanges(sourceText, needle) {
  const text = String(sourceText || "");
  if (!text) return [];
  const rx = buildLiteralSearchRegExp(needle);
  if (!rx) return [];
  const toPoint = unitToPointIndex(text);
  const ranges = [];
  let match;
  while ((match = rx.exec(text)) !== null) {
    const start = toPoint(match.index);
    const end = toPoint(match.index + match[0].length);
    if (end > start) {
      ranges.push({ start, end, text: match[0] });
    } else {
      rx.lastIndex += 1;
    }
  }
  if (!ranges.length && needle) {
    const nfcNeedle = String(needle).normalize("NFC");
    if (nfcNeedle !== needle) {
      const rxNfc = buildLiteralSearchRegExp(nfcNeedle);
      if (rxNfc) {
        while ((match = rxNfc.exec(text)) !== null) {
          const start = toPoint(match.index);
          const end = toPoint(match.index + match[0].length);
          if (end > start) ranges.push({ start, end, text: match[0] });
          else rxNfc.lastIndex += 1;
        }
      }
    }
  }
  if (!ranges.length && needle) {
    const nfdNeedle = String(needle).normalize("NFD");
    if (nfdNeedle !== needle) {
      const rxNfd = buildLiteralSearchRegExp(nfdNeedle);
      if (rxNfd) {
        while ((match = rxNfd.exec(text)) !== null) {
          const start = toPoint(match.index);
          const end = toPoint(match.index + match[0].length);
          if (end > start) ranges.push({ start, end, text: match[0] });
          else rxNfd.lastIndex += 1;
        }
      }
    }
  }
  return ranges;
}

function countOccurrences(sourceText, needle) {
  if (!needle || !sourceText) return 0;
  return findLiteralOccurrenceRanges(sourceText, needle).length;
}

function matchedItemsForEntry(entryValue, mapItems) {
  if (!entryValue || !Array.isArray(mapItems) || !mapItems.length) return [];
  return mapItems.filter((item) => {
    if (!item) return false;
    return matchesDictionaryValue(item.original_text, entryValue);
  });
}

// Enabled whitelist entries that occur in the document, most frequent first.
// For whitelist entries, NOT being redacted in the current file is the normal (green) state.
export function whitelistHits(text, entries, mapItems = [], exclusions = []) {
  const rawText = String(text || "");
  return (entries || [])
    .filter((entry) => entry && entry.enabled !== false)
    .map((entry) => {
      const ranges = findLiteralOccurrenceRanges(rawText, entry.value);
      const count = ranges.length;
      const matchedItems = matchedItemsForEntry(entry.value, mapItems);
      const excludedItems = matchedItemsForEntry(entry.value, exclusions);
      const effectiveCount = Math.max(count, matchedItems.length, excludedItems.length);
      const redactedCount = matchedItems.length;
      const isRedacted = redactedCount > 0;
      const partiallyRedacted = redactedCount > 0 && redactedCount < effectiveCount;
      const syntheticItems = ranges.map((r, idx) => ({
        id: `__dict_wl_${entry.id}_${idx}`,
        original_text: r.text || entry.value,
        redacted_text: `{{白名单_${idx + 1}}}`,
        entity_type: entry.entity_type || "ORGANIZATION",
        start: r.start,
        end: r.end,
        isPreviewFocus: true,
      }));
      const navItems = matchedItems.length
        ? matchedItems
        : excludedItems.length
          ? excludedItems
          : syntheticItems;
      return {
        entry,
        count: effectiveCount,
        redactedCount,
        isRedacted,
        partiallyRedacted,
        isNormal: !isRedacted,
        matchedItems,
        navItems,
      };
    })
    .filter((hit) => hit.count > 0)
    .sort((left, right) => right.count - left.count || String(left.entry.value).localeCompare(String(right.entry.value), "zh"));
}

// Enabled blacklist entries that occur in the document, most frequent first.
// For blacklist entries, BEING redacted in the current file is the normal (green) state.
export function blacklistHits(text, entries, mapItems = [], exclusions = []) {
  const rawText = String(text || "");
  return (entries || [])
    .filter((entry) => entry && entry.enabled !== false)
    .map((entry) => {
      const ranges = findLiteralOccurrenceRanges(rawText, entry.value);
      const count = ranges.length;
      const matchedItems = matchedItemsForEntry(entry.value, mapItems);
      const excludedItems = matchedItemsForEntry(entry.value, exclusions);
      const effectiveCount = Math.max(count, matchedItems.length, excludedItems.length);
      const redactedCount = matchedItems.length;
      const isRedacted = redactedCount > 0;
      const partiallyRedacted = redactedCount > 0 && redactedCount < effectiveCount;
      const syntheticItems = ranges.map((r, idx) => ({
        id: `__dict_bl_${entry.id}_${idx}`,
        original_text: r.text || entry.value,
        redacted_text: `{{黑名单_${idx + 1}}}`,
        entity_type: entry.entity_type || "PERSON",
        start: r.start,
        end: r.end,
        isPreviewFocus: true,
      }));
      const navItems = matchedItems.length
        ? matchedItems
        : excludedItems.length
          ? excludedItems
          : syntheticItems;
      return {
        entry,
        count: effectiveCount,
        redactedCount,
        isRedacted,
        partiallyRedacted,
        isNormal: isRedacted && !partiallyRedacted,
        matchedItems,
        navItems,
      };
    })
    .filter((hit) => hit.count > 0)
    .sort((left, right) => right.count - left.count || String(left.entry.value).localeCompare(String(right.entry.value), "zh"));
}
