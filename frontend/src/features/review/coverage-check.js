// Pre-export check: places in the source that look sensitive but are not covered.
// Two kinds, both in code-point positions like the redaction map:
//   same-text  another occurrence of text that is already redacted elsewhere
//   format     an enabled number type (phone, ID card...) that nothing covers
// Text the user removed (exclusions) or whitelisted is never reported.
import { isAppliedItem } from "./entity-ranges.js";
import { buildLiteralSearchRegExp } from "./whitelist-hits.js";

const FORMAT_RULES = [
  { type: "ID_CARD", pattern: /(?<![0-9A-Za-z])\d{17}[\dXx](?![0-9A-Za-z])/g, valid: validIdCard },
  { type: "SOCIAL_CREDIT_CODE", pattern: /(?<![0-9A-Z])[0-9A-HJ-NPQRTUWXY]{2}\d{6}[0-9A-HJ-NPQRTUWXY]{10}(?![0-9A-Z])/g },
  { type: "BANK_ACCOUNT", pattern: /(?<!\d)\d{16,19}(?!\d)/g, valid: luhn },
  { type: "PHONE", pattern: /(?<!\d)1[3-9]\d{9}(?!\d)/g },
  { type: "EMAIL", pattern: /[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}/g },
];

export function findUncovered(sourceText, { items = [], exclusions = [], enabledTypes = [], whitelist = [] } = {}) {
  const text = String(sourceText || "");
  if (!text) return [];
  const toPoint = unitToPointTable(text);
  const taken = sortedRanges([...items, ...exclusions]);
  const allowed = new Set((whitelist || []).map(compact).filter(Boolean));
  const found = [];
  const claim = (unitStart, unitEnd, entityType, reason) => {
    const start = toPoint[unitStart];
    const end = toPoint[unitEnd];
    const original = text.slice(unitStart, unitEnd);
    if (allowed.has(compact(original))) return;
    if (overlapsAny(taken, start, end) || found.some((hit) => hit.start < end && start < hit.end)) return;
    found.push({ start, end, original_text: original, entity_type: entityType, reason });
  };

  const seen = new Set();
  const literalSearchTerms = [];
  for (const item of items) {
    if (!isAppliedItem(item)) continue;
    const original = String(item.original_text || "");
    const key = compact(original);
    if (Array.from(original.trim()).length < 2 || !key || seen.has(key)) continue;
    seen.add(key);
    if (original.length <= 160) {
      literalSearchTerms.push({ original, entityType: item.entity_type });
    } else {
      for (let at = text.indexOf(original); at >= 0; at = text.indexOf(original, at + original.length)) {
        claim(at, at + original.length, item.entity_type, "same-text");
      }
    }
  }
  if (literalSearchTerms.length > 0) {
    // When there are many distinct entities, group exact literal matches into one combined
    // RegExp pass instead of scanning the full document N times (O(N * K) -> O(N)).
    const typeByExact = new Map();
    const fallbackTerms = [];
    for (const entry of literalSearchTerms) {
      if (!typeByExact.has(entry.original)) typeByExact.set(entry.original, entry.entityType);
      const rx = buildLiteralSearchRegExp(entry.original);
      if (rx && rx.source !== escapeRegExp(entry.original)) {
        fallbackTerms.push({ ...entry, rx });
      }
    }
    if (typeByExact.size > 0) {
      const sortedExact = [...typeByExact.keys()].sort((a, b) => b.length - a.length);
      const BATCH = 200;
      for (let i = 0; i < sortedExact.length; i += BATCH) {
        const chunk = sortedExact.slice(i, i + BATCH);
        const combined = new RegExp(chunk.map(escapeRegExp).join("|"), "g");
        let match;
        while ((match = combined.exec(text)) !== null) {
          const val = match[0];
          if (val.length > 0) {
            claim(match.index, match.index + val.length, typeByExact.get(val), "same-text");
          } else {
            combined.lastIndex += 1;
          }
        }
      }
    }
    for (const { rx, entityType } of fallbackTerms) {
      let match;
      while ((match = rx.exec(text)) !== null) {
        if (match[0].length > 0) {
          claim(match.index, match.index + match[0].length, entityType, "same-text");
        } else {
          rx.lastIndex += 1;
        }
      }
    }
  }

  const enabled = new Set(enabledTypes || []);
  for (const rule of FORMAT_RULES) {
    if (!enabled.has(rule.type)) continue;
    for (const match of text.matchAll(rule.pattern)) {
      if (rule.valid && !rule.valid(match[0])) continue;
      claim(match.index, match.index + match[0].length, rule.type, "format");
    }
  }
  return found.sort((left, right) => left.start - right.start);
}

/** One line per distinct text, most frequent first. */
export function describeUncovered(found, labelOf = (type) => type, limit = 6) {
  const byText = new Map();
  for (const hit of found) {
    const key = `${hit.reason}:${hit.entity_type}:${hit.original_text}`;
    const entry = byText.get(key) || { ...hit, count: 0 };
    entry.count += 1;
    byText.set(key, entry);
  }
  const lines = [...byText.values()]
    .sort((left, right) => right.count - left.count)
    .map((hit) =>
      hit.reason === "same-text"
        ? `「${hit.original_text}」还有 ${hit.count} 处没盖住`
        : `${labelOf(hit.entity_type)}「${hit.original_text}」${hit.count > 1 ? `出现 ${hit.count} 次，` : ""}没有脱敏`
    );
  return lines.length > limit ? [...lines.slice(0, limit), `另有 ${lines.length - limit} 项`] : lines;
}

/** Every unit-index boundary mapped to its code-point index, so positions convert in O(1). */
function unitToPointTable(text) {
  const table = new Int32Array(text.length + 1);
  let point = 0;
  for (let unit = 0; unit < text.length; unit += 1) {
    table[unit] = point;
    const code = text.charCodeAt(unit);
    if (code >= 0xd800 && code <= 0xdbff && unit + 1 < text.length) {
      table[unit + 1] = point;
      unit += 1;
    }
    point += 1;
  }
  table[text.length] = point;
  return table;
}

function sortedRanges(list) {
  const ranges = list
    .filter((item) => Number.isFinite(item?.start) && Number.isFinite(item?.end) && item.end > item.start)
    .map((item) => [item.start, item.end])
    .sort((left, right) => left[0] - right[0]);
  ranges.longest = ranges.reduce((longest, [start, end]) => Math.max(longest, end - start), 0);
  return ranges;
}

function overlapsAny(ranges, start, end) {
  let low = 0;
  let high = ranges.length;
  while (low < high) {
    const middle = (low + high) >> 1;
    if (ranges[middle][0] < end) low = middle + 1;
    else high = middle;
  }
  for (let index = low - 1; index >= 0 && ranges[index][0] + ranges.longest > start; index -= 1) {
    if (ranges[index][1] > start) return true;
  }
  return false;
}

function escapeRegExp(value) {
  return String(value).replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

function compact(value) {
  return String(value || "")
    .replace(/[\u00ad\u200b\u200c\u200e\u200f\u202a-\u202e\u2060-\u206f\ufeff]+/g, "")
    .normalize("NFKC")
    .replace(/\s+/g, "")
    .toLowerCase();
}

function luhn(digits) {
  let sum = 0;
  for (let index = 0; index < digits.length; index += 1) {
    let digit = Number(digits[digits.length - 1 - index]);
    if (index % 2 === 1) {
      digit *= 2;
      if (digit > 9) digit -= 9;
    }
    sum += digit;
  }
  return sum % 10 === 0;
}

function validIdCard(value) {
  const weights = [7, 9, 10, 5, 8, 4, 2, 1, 6, 3, 7, 9, 10, 5, 8, 4, 2];
  const checks = "10X98765432";
  let sum = 0;
  for (let index = 0; index < 17; index += 1) sum += Number(value[index]) * weights[index];
  return checks[sum % 11] === value[17].toUpperCase();
}
