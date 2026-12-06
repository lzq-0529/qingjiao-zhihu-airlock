import { pointCount, pointToUnit, unitToPoint } from "../../review/span-contract.js";

// Symbols OnlyOffice/Word may emit from list bullets, Wingdings/Symbol fonts
// (<w:sym>, Private Use Area), tabs, or soft line breaks that are omitted or
// normalized differently in extracted <w:t> text.
const IGNORABLE_WORD_CHAR_RE = /^[\s\u00ad\u200b-\u200f\u2022\u2023\u2028-\u202f\u2043\u204c\u204d\u2060-\u206f\u2219\u25a0-\u25ff\u2600-\u27bf\u2981\u2b1b-\u2b59\ue000-\uf8ff\ufeff]$/;

function normalizeWordChars(value) {
  let out = "";
  for (const cp of String(value || "")) {
    if (!IGNORABLE_WORD_CHAR_RE.test(cp)) out += cp;
  }
  return out;
}

function buildCompactWordIndex(shown) {
  const chars = [];
  const startUnits = [];
  const endUnits = [];
  let unit = 0;
  for (const cp of String(shown || "")) {
    const nextUnit = unit + cp.length;
    if (!IGNORABLE_WORD_CHAR_RE.test(cp)) {
      chars.push(cp);
      startUnits.push(unit);
      endUnits.push(nextUnit);
    }
    unit = nextUnit;
  }
  return { compact: chars.join(""), startUnits, endUnits };
}

function findWordCandidateSpans(shown, text) {
  const exact = [];
  for (let at = shown.indexOf(text); at !== -1; at = shown.indexOf(text, at + 1)) {
    exact.push({ start: at, end: at + text.length, matchedText: text });
  }
  if (exact.length) return exact;

  const needle = normalizeWordChars(text);
  if (!needle) return [];
  const { compact, startUnits, endUnits } = buildCompactWordIndex(shown);
  const needleLen = needle.length;
  const fuzzy = [];
  let unitPos = 0;
  let charIndex = 0;
  let lastUnitPos = 0;
  while (unitPos <= compact.length - needleLen) {
    const at = compact.indexOf(needle, unitPos);
    if (at < 0) break;
    charIndex += [...compact.slice(lastUnitPos, at)].length;
    lastUnitPos = at;
    const needlePoints = [...needle].length;
    const start = startUnits[charIndex];
    const end = endUnits[charIndex + needlePoints - 1];
    const matchedText = shown.slice(start, end);
    if (matchedText && [...matchedText].length <= 200) {
      fuzzy.push({ start, end, matchedText });
    }
    unitPos = at + 1;
  }
  return fuzzy;
}

// Word supplies text, not DOM offsets. Verify the complete projection before
// using its unchanged gaps to translate SDK selections into source positions.
function protectedSpans(source, shown, items, redacted) {
  const spans = [];
  let sourcePos = 0;
  let displayPos = 0;
  const length = pointCount(source);
  for (const item of [...items].sort((a, b) => a.start - b.start)) {
    if (!Number.isSafeInteger(item.start) || !Number.isSafeInteger(item.end) ||
        item.start < 0 || item.end <= item.start || item.end > length) return null;
    const start = pointToUnit(source, item.start);
    const end = pointToUnit(source, item.end);
    if (start < sourcePos || source.slice(start, end) !== item.original_text) return null;
    const gap = source.slice(sourcePos, start);
    const replacement = redacted ? item.redacted_text : item.original_text;
    if (!shown.startsWith(gap, displayPos)) return null;
    displayPos += gap.length;
    if (typeof replacement !== "string" || !shown.startsWith(replacement, displayPos)) return null;
    spans.push({ start: displayPos, end: displayPos + replacement.length, sourceEnd: end });
    displayPos += replacement.length;
    sourcePos = end;
  }
  return shown.slice(displayPos) === source.slice(sourcePos) ? spans : null;
}

export function locateWordSelection(source, shown, items, pick) {
  const raw = String(pick?.text || "").replace(/\r\n?|\v/g, "\n");
  const text = raw.trim();
  if (!text || [...text].length > 200) return null;
  const candidates = findWordCandidateSpans(shown, text);
  if (!candidates.length) return null;
  const spans = protectedSpans(source, shown, items, pick.mode === "redacted");
  if (!spans) return null;

  function adjacentExact(at, end, before, after) {
    return Boolean(before || after) && at >= before.length &&
      shown.startsWith(before, at - before.length) && shown.startsWith(after, end);
  }
  function adjacentNormalized(at, end, before, after) {
    const normBefore = normalizeWordChars(before);
    const normAfter = normalizeWordChars(after);
    if (!normBefore && !normAfter) return false;
    const windowBefore = normalizeWordChars(shown.slice(Math.max(0, at - Math.max(before.length * 2, 160)), at));
    const windowAfter = normalizeWordChars(shown.slice(end, Math.min(shown.length, end + Math.max(after.length * 2, 160))));
    return (!normBefore || windowBefore.endsWith(normBefore)) && (!normAfter || windowAfter.startsWith(normAfter));
  }
  // Table cell separators in the extracted text can differ from the SDK's
  // paragraph separators. Prefer full context, then same paragraph, then symbol-tolerant context.
  const leading = raw.slice(0, raw.length - raw.trimStart().length);
  const trailing = raw.slice(raw.trimEnd().length);
  const before = (pick.before || "") + leading;
  const after = trailing + (pick.after || "");
  const localBefore = (pick.beforeInParagraph || "") + leading;
  const localAfter = trailing + (pick.afterInParagraph || "");
  const hasMeaningfulContext = Boolean(
    normalizeWordChars(before) || normalizeWordChars(after) ||
    normalizeWordChars(localBefore) || normalizeWordChars(localAfter)
  );
  const ranges = [];
  let span = 0;
  let delta = 0;
  let previousEnd = 0;
  let overlaps = false;
  let blocked = false;
  let hits = 0;
  let bestLevel = 0;
  let contextHits = 0;
  let contextBlocked = false;
  let exact = null;
  let canonicalText = candidates[0].matchedText;
  for (const candidate of candidates) {
    const at = candidate.start;
    const end = candidate.end;
    hits++;
    if (at < previousEnd) overlaps = true;
    previousEnd = end;
    while (span < spans.length && spans[span].end <= at) {
      delta = spans[span].sourceEnd - spans[span].end;
      span++;
    }
    const eligible = span === spans.length || end <= spans[span].start;
    const range = eligible ? {
      start: unitToPoint(source, at + delta), end: unitToPoint(source, end + delta), originalText: candidate.matchedText,
    } : null;
    // The manual-fields API accepts up to 200 occurrences per operation. A
    // user can still mark a uniquely located occurrence beyond that boundary.
    if (range && ranges.length <= 200) ranges.push(range);
    if (!range) blocked = true;
    const level = adjacentExact(at, end, before, after) ? 4
      : adjacentExact(at, end, localBefore, localAfter) ? 3
        : adjacentNormalized(at, end, before, after) ? 2
          : adjacentNormalized(at, end, localBefore, localAfter) ? 1 : 0;
    if (level > bestLevel) {
      bestLevel = level;
      contextHits = 0;
      contextBlocked = false;
    }
    if (level && level === bestLevel) {
      contextHits++;
      if (!eligible) contextBlocked = true;
      exact = range;
      canonicalText = candidate.matchedText;
    }
  }
  // A cached review can predate support for a visible Word content control.
  // Even a unique hit in that older text may belong to a different paragraph.
  if (!contextHits && (hasMeaningfulContext || (!hasMeaningfulContext && (before || after || localBefore || localAfter) && hits > 1))) {
    return null;
  }
  if (!ranges.length || contextBlocked || (!contextHits && blocked)) return null;
  const range = hits === 1 ? ranges[0] : contextHits === 1 ? exact : null;
  if (range) canonicalText = range.originalText;
  if (overlaps || ranges.length > 200) return range ? { text: canonicalText, range, ranges: [range] } : null;
  return { text: canonicalText, range, ranges };
}
