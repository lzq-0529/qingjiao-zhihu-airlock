import { maskText, normalizeRedactionMode } from './redaction-mode.js';
// Backend positions count Unicode code points; browser selections count UTF-16.
const SPAN_INDEX_CACHE = new Map();
const MAX_CACHE_ENTRIES = 12;

function getSpanIndex(raw) {
  const text = String(raw || '');
  const cached = SPAN_INDEX_CACHE.get(text);
  if (cached) return cached;
  const len = text.length;
  let hasSurrogates = false;
  for (let i = 0; i < len; i += 1) {
    const code = text.charCodeAt(i);
    if (code >= 0xd800 && code <= 0xdbff && i + 1 < len) {
      hasSurrogates = true;
      break;
    }
  }
  let entry;
  if (!hasSurrogates) {
    entry = { text, hasSurrogates: false, pointCount: len, unitToPointTable: null, pointToUnitTable: null };
  } else {
    const unitToPointTable = new Int32Array(len + 1);
    const pointToUnitTable = new Int32Array(len + 1);
    let point = 0;
    for (let unit = 0; unit < len; unit += 1) {
      unitToPointTable[unit] = point;
      pointToUnitTable[point] = unit;
      const code = text.charCodeAt(unit);
      if (code >= 0xd800 && code <= 0xdbff && unit + 1 < len) {
        unitToPointTable[++unit] = point;
      }
      point += 1;
    }
    unitToPointTable[len] = point;
    pointToUnitTable[point] = len;
    entry = {
      text,
      hasSurrogates: true,
      pointCount: point,
      unitToPointTable,
      pointToUnitTable: pointToUnitTable.subarray(0, point + 1),
    };
  }
  if (SPAN_INDEX_CACHE.size >= MAX_CACHE_ENTRIES) {
    const oldest = SPAN_INDEX_CACHE.keys().next().value;
    SPAN_INDEX_CACHE.delete(oldest);
  }
  SPAN_INDEX_CACHE.set(text, entry);
  return entry;
}

export function pointCount(text) {
  return getSpanIndex(text).pointCount;
}

export function pointToUnit(text, index) {
  const idx = getSpanIndex(text);
  const clamped = Math.min(Math.max(0, Number(index) || 0), idx.pointCount);
  return idx.hasSurrogates ? idx.pointToUnitTable[clamped] : clamped;
}

export function unitToPoint(text, index) {
  const idx = getSpanIndex(text);
  const clamped = Math.min(Math.max(0, Number(index) || 0), idx.text.length);
  return idx.hasSurrogates ? idx.unitToPointTable[clamped] : clamped;
}

export function pointSlice(text, start, end) {
  const idx = getSpanIndex(text);
  const s = Math.min(Math.max(0, Number(start) || 0), idx.pointCount);
  const e = Math.min(Math.max(0, Number(end) || 0), idx.pointCount);
  if (e <= s) return '';
  if (!idx.hasSurrogates) return idx.text.slice(s, e);
  return idx.text.slice(idx.pointToUnitTable[s], idx.pointToUnitTable[e]);
}

/** unitToPoint for many indexes of one text: one pass, then O(1) per lookup. */
export function unitToPointIndex(text) {
  const idx = getSpanIndex(text);
  if (!idx.hasSurrogates) {
    const len = idx.text.length;
    return (unit) => Math.min(Math.max(0, Number(unit) || 0), len);
  }
  const table = idx.unitToPointTable;
  const len = idx.text.length;
  return (unit) => table[Math.min(Math.max(0, Number(unit) || 0), len)];
}
// The map is validated as placeholders under every mode; `mode` only decides what is written.
export function redactBySpans(text, items, mode = 'placeholder') {
 const chars = Array.from(text);
 const masked = normalizeRedactionMode(mode) !== 'placeholder';
 let cursor = 0;
 const parts = [];
 const tokens = new Map();
 for (const item of [...items].sort((a,b)=>a.start-b.start)) {
  if (item.start < cursor || item.end <= item.start || item.end > chars.length || chars.slice(item.start,item.end).join('') !== item.original_text)
    throw new Error('字段位置与原文不一致，请重新选择或识别。');
  const token = item.output_token ?? item.redacted_text;
  if (!String(token || '').trim()) throw new Error('替换值不能为空，请使用“不脱敏”。');
  // A mask (renderedItems) is not a placeholder and need not be unique.
  const previous = /^[█*\s]+$/.test(token) ? undefined : tokens.get(token);
  if (previous && previous.replace(/\s/g,'') !== item.original_text.replace(/\s/g,'')) throw new Error('不同原文不能使用相同替换值，否则无法唯一还原。');
  tokens.set(token,item.original_text);
  const replacement = typeof item.rendered_text === 'string' ? item.rendered_text : masked ? maskText(item.original_text, mode) : item.redacted_text;
  parts.push(chars.slice(cursor,item.start).join(''), replacement); cursor=item.end;
 }
 return parts.join('') + chars.slice(cursor).join('');
}
export function mergeReviewItems(source, detected, previous = {}) {
 const valid = item => item && Number.isFinite(item.start) && Number.isFinite(item.end) && item.end > item.start && pointSlice(source,item.start,item.end) === item.original_text;
 const overlaps = (a,b)=>a.start < b.end && b.start < a.end;
 const lockedTypes = new Set(Array.isArray(previous.locked_types) ? previous.locked_types : []);
 const exclusions = (previous.exclusions || []).filter(valid);
 const items = [];
 const protectedCandidates = [...(previous.items || [])]
  .filter(x => (x.confirmed || x.source === 'manual' || (x.entity_type && lockedTypes.has(x.entity_type))) && valid(x))
  .sort((a,b) => (a.start - b.start) || ((b.end - b.start) - (a.end - a.start)));
 const tokenToNormOrig = new Map();
 const normOrig = s => String(s || '').replace(/\s+/g, '');
 for (const ex of exclusions) {
  if (ex.redacted_text && ex.original_text) {
   tokenToNormOrig.set(ex.redacted_text, normOrig(ex.original_text));
  }
 }
 for (const x of protectedCandidates) {
  if (!items.some(y => overlaps(x,y)) && !exclusions.some(y => overlaps(x,y))) {
   items.push(x);
   if (x.redacted_text) {
    tokenToNormOrig.set(x.redacted_text, normOrig(x.original_text));
   }
  }
 }
 const detectedCandidates = [...(detected || [])]
  .filter(x => valid(x) && (!lockedTypes.has(x.entity_type) || x.source === 'blacklist'))
  .sort((a,b) => (a.start - b.start) || ((b.end - b.start) - (a.end - a.start)));
 let renumSeq = items.length + exclusions.length + 1;
 for (const rawX of detectedCandidates) {
  if (!items.some(y => overlaps(rawX,y)) && !exclusions.some(y => overlaps(rawX,y))) {
   let x = rawX;
   const xNorm = normOrig(x.original_text);
   if (x.redacted_text && tokenToNormOrig.has(x.redacted_text) && tokenToNormOrig.get(x.redacted_text) !== xNorm) {
    const prefix = String(x.redacted_text).replace(/_?\d+(\}\}|】)$/, '');
    const suffix = String(x.redacted_text).endsWith('】') ? '】' : '}}';
    let candidateToken = '';
    do {
     candidateToken = `${prefix}_${String(renumSeq).padStart(4, '0')}${suffix}`;
     renumSeq += 1;
    } while (tokenToNormOrig.has(candidateToken));
    x = { ...x, redacted_text: candidateToken };
   }
   if (x.redacted_text) {
    tokenToNormOrig.set(x.redacted_text, xNorm);
   }
   items.push(x);
  }
 }
 return {items: items.sort((a,b)=>a.start-b.start), exclusions};
}

export function replacementLayoutKey(items = []) {
 return JSON.stringify(
  [...items]
   .sort((left, right) => left.start - right.start || left.end - right.end)
   .map(item => [
    item.start,
    item.end,
    item.original_text,
    item.redacted_text,
   ])
 );
}
