import { pointCount, pointToUnit } from "./span-contract.js";

const INVISIBLE_OR_SPACE = /[\s\u00ad\u200b\u200c\u200e\u200f\u202a-\u202e\u2060-\u206f\ufeff]+/g;

export function compactQuery(value) {
  return String(value || "").replace(INVISIBLE_OR_SPACE, "");
}

// Under 涂黑 / 星号 an item's redacted_text is its mask (see renderedItems).
const MASK_ONLY = /^[█*\s]+$/;

export function isMaskedItem(item) {
  const shown = String(item?.redacted_text || "");
  return MASK_ONLY.test(shown) && shown !== item?.original_text;
}

/** Masks keep the character count, so masked text sits exactly where the source text was. */
export function maskedRanges(text, items) {
  const source = String(text || "");
  const totalPoints = pointCount(source);
  return (items || [])
    .filter((item) => Number.isFinite(item.start) && Number.isFinite(item.end) && item.start < item.end && item.end <= totalPoints)
    .map((item) => ({ item, start: pointToUnit(source, item.start), end: pointToUnit(source, item.end) }))
    .sort((left, right) => left.start - right.start);
}

export function pairQueryOccurrences(text, items, queryOf) {
  const source = String(text || "");
  const taken = new Array(source.length).fill(false);
  const ranges = [];
  const groups = groupItemsByQuery(items, queryOf);
  for (const query of queriesByLength(groups)) {
    const queue = groups.get(query);
    let next = 0;
    let from = 0;
    while (next < queue.length && from <= source.length - query.length) {
      const start = source.indexOf(query, from);
      if (start < 0) break;
      const end = start + query.length;
      if (!spanTaken(taken, start, end)) {
        fillSpan(taken, start, end);
        ranges.push({ item: queue[next], start, end });
        next += 1;
      }
      from = start + 1;
    }
  }
  return ranges.sort((left, right) => left.start - right.start);
}

export function pairAcrossHaystacks(haystacks, items, queryOf) {
  const groups = groupItemsByQuery(items, queryOf);
  const cursors = new Map();
  const queries = queriesByLength(groups);
  const multiPage = (haystacks || []).length > 1;
  return (haystacks || []).map((haystack) => {
    const source = String(haystack || "");
    const taken = new Array(source.length).fill(false);
    const ranges = [];
    for (const query of queries) {
      const queue = groups.get(query);
      if (!queue?.length) continue;
      const allowRepeat = multiPage && GENERATED_TOKEN.test(query);
      let next = cursors.get(query) || 0;
      let from = 0;
      while ((next < queue.length || allowRepeat) && from <= source.length - query.length) {
        const start = source.indexOf(query, from);
        if (start < 0) break;
        const end = start + query.length;
        if (!spanTaken(taken, start, end)) {
          fillSpan(taken, start, end);
          ranges.push({ item: queue[Math.min(next, queue.length - 1)], start, end });
          next += 1;
        }
        from = start + 1;
      }
      cursors.set(query, next);
    }
    return ranges.sort((left, right) => left.start - right.start);
  });
}

export function clipRanges(ranges, start, end) {
  const list = ranges || [];
  const n = list.length;
  if (!n || end <= start) return [];
  // Fast binary-search window when `ranges` is sorted by `start` (true for all
  // activeRanges / paired ranges); falls back seamlessly if unsorted.
  let lo = 0;
  let hi = n;
  while (lo < hi) {
    const mid = (lo + hi) >> 1;
    if (list[mid].end <= start) lo = mid + 1;
    else hi = mid;
  }
  const clipped = [];
  // Step back slightly in case an earlier range has a longer `end` overlapping `start`.
  let idx = lo;
  while (idx > 0 && list[idx - 1].end > start) idx -= 1;
  for (; idx < n; idx += 1) {
    const range = list[idx];
    if (range.start >= end) break;
    if (range.end > start) {
      const s = Math.max(range.start, start) - start;
      const e = Math.min(range.end, end) - start;
      if (e > s) clipped.push({ ...range, start: s, end: e });
    }
  }
  return clipped;
}

export function isAppliedItem(item) {
  const original = compactQuery(item?.original_text);
  const token = compactQuery(item?.redacted_text);
  return Boolean(original && token && original !== token);
}

export function appliedItems(items) {
  return (items || []).filter(isAppliedItem);
}

export function pairAppliedOccurrences(sourceText, redactedText, items, normalize) {
  return pairAppliedAcrossHaystacks([sourceText], redactedText, items, normalize)[0] || [];
}

export function pairAppliedAcrossHaystacks(sourceHaystacks, redactedText, items, normalize = String) {
  const applied = appliedItems(items);
  const redacted = normalize(redactedText || "");
  const sources = (sourceHaystacks || []).map((haystack) => normalize(haystack || ""));
  const found = pairAcrossHaystacks([redacted], applied, (item) => normalize(item.redacted_text))[0] || [];
  const taken = sources.map((source) => new Array(source.length).fill(false));
  const pages = sources.map(() => []);

  for (const range of found) {
    const query = normalize(range.item.original_text);
    if (!query) continue;
    const neighbors = unchangedNeighbors(redacted, range.start, range.end);
    const leftovers = leftoverSites(redacted, query, found);
    const match = findAppliedOccurrence(sources, query, neighbors, leftovers, taken);
    if (!match) continue;
    fillSpan(taken[match.pageIndex], match.start, match.end);
    pages[match.pageIndex].push({ item: range.item, start: match.start, end: match.end });
  }

  // Repeating page headers/footers exist once in Word XML/redactedText but render on every PDF preview page.
  // When a redacted value has zero unredacted leftovers in redactedText, every remaining occurrence across pages is also redacted.
  if (sources.length > 1 && found.length > 0) {
    const byQuery = [...found].sort(
      (a, b) => normalize(b.item.original_text).length - normalize(a.item.original_text).length
    );
    const checkedQueries = new Set();
    for (const range of byQuery) {
      const query = normalize(range.item.original_text);
      if (!query || checkedQueries.has(query)) continue;
      checkedQueries.add(query);
      const leftovers = leftoverSites(redacted, query, found);
      if (leftovers.length > 0) continue;
      for (let pageIndex = 0; pageIndex < sources.length; pageIndex += 1) {
        const page = sources[pageIndex];
        let from = 0;
        while (from <= page.length - query.length) {
          const start = page.indexOf(query, from);
          if (start < 0) break;
          const end = start + query.length;
          if (!spanTaken(taken[pageIndex], start, end)) {
            fillSpan(taken[pageIndex], start, end);
            pages[pageIndex].push({ item: range.item, start, end });
          }
          from = start + 1;
        }
      }
    }
  }

      const extraUnredacted = applied.filter(
        (item) => !found.some((f) => f.item.id === item.id)
      );
      if (extraUnredacted.length > 0) {
        const extraPages = pairAcrossHaystacks(
          sources,
          extraUnredacted,
          (item) => normalize(item.original_text)
        );
        for (let pageIndex = 0; pageIndex < sources.length; pageIndex += 1) {
          for (const r of extraPages[pageIndex] || []) {
            if (!spanTaken(taken[pageIndex], r.start, r.end)) {
              fillSpan(taken[pageIndex], r.start, r.end);
              pages[pageIndex].push(r);
            }
          }
        }
      }

      return pages.map((ranges) => ranges.sort((left, right) => left.start - right.start));
}

function groupItemsByQuery(items, queryOf) {
  const groups = new Map();
  for (const item of items || []) {
    const query = String(queryOf(item) || "");
    if (!query) continue;
    const list = groups.get(query);
    if (list) list.push(item);
    else groups.set(query, [item]);
  }
  for (const list of groups.values()) {
    list.sort((left, right) => (left.start || 0) - (right.start || 0) || String(left.id || "").localeCompare(String(right.id || "")));
  }
  return groups;
}

function queriesByLength(groups) {
  return [...groups.keys()].sort((left, right) => right.length - left.length || left.localeCompare(right));
}

function spanTaken(taken, start, end) {
  for (let index = start; index < end; index += 1) {
    if (taken[index]) return true;
  }
  return false;
}

function fillSpan(taken, start, end) {
  for (let index = start; index < end; index += 1) taken[index] = true;
}

const GENERATED_TOKEN = /^(?:【[^【】]+\d+】|\{\{[^{}\r\n]+?\d+\}\})$/;

function unchangedNeighbors(text, start, end, window = 16) {
  let left = "";
  let index = start;
  while (index > 0 && left.length < window) {
    const tokenStart = tokenStartEndingAt(text, index);
    if (tokenStart >= 0) {
      index = tokenStart;
      continue;
    }
    index -= 1;
    left = text[index] + left;
  }
  let right = "";
  let cursor = end;
  while (cursor < text.length && right.length < window) {
    const token = tokenStartingAt(text, cursor);
    if (token) {
      cursor += token.length;
      continue;
    }
    right += text[cursor];
    cursor += 1;
  }
  return { left, right };
}

function tokenStartingAt(text, index) {
  const braces = text.startsWith("{{", index);
  if (!braces && text[index] !== "【") return "";
  const close = text.indexOf(braces ? "}}" : "】", index + 1);
  if (close < 0) return "";
  const token = text.slice(index, close + (braces ? 2 : 1));
  return GENERATED_TOKEN.test(token) ? token : "";
}

function tokenStartEndingAt(text, end) {
  if (end <= 0) return -1;
  const braces = text.slice(Math.max(0, end - 2), end) === "}}";
  if (!braces && text[end - 1] !== "】") return -1;
  const open = text.lastIndexOf(braces ? "{{" : "【", end - 1);
  if (open < 0) return -1;
  const token = text.slice(open, end);
  return GENERATED_TOKEN.test(token) ? open : -1;
}

function leftoverSites(redacted, query, tokenRanges) {
  const sites = [];
  if (!query) return sites;
  let from = 0;
  while (from <= redacted.length - query.length) {
    const start = redacted.indexOf(query, from);
    if (start < 0) break;
    const end = start + query.length;
    from = start + 1;
    if (tokenRanges.some((range) => start < range.end && end > range.start)) continue;
    sites.push({
      left: redacted.slice(Math.max(0, start - 12), start),
      right: redacted.slice(end, end + 12),
    });
  }
  return sites;
}

function findAppliedOccurrence(pages, query, neighbors, leftovers, taken) {
  const candidates = [];
  for (let pageIndex = 0; pageIndex < pages.length; pageIndex += 1) {
    const page = pages[pageIndex];
    let from = 0;
    while (from <= page.length - query.length) {
      const start = page.indexOf(query, from);
      if (start < 0) break;
      const end = start + query.length;
      from = start + 1;
      if (spanTaken(taken[pageIndex], start, end)) continue;
      const left = page.slice(Math.max(0, start - Math.max(neighbors.left.length, 12)), start);
      const right = page.slice(end, end + Math.max(neighbors.right.length, 12));
      const appliedScore = neighborScore(left, right, neighbors);
      const leftoverScore = leftovers.reduce(
        (best, site) => Math.max(best, neighborScore(left, right, site)),
        0
      );
      candidates.push({ pageIndex, start, end, appliedScore, leftoverScore });
    }
  }
  candidates.sort((left, right) => {
    const leftKeep = left.appliedScore - left.leftoverScore;
    const rightKeep = right.appliedScore - right.leftoverScore;
    return rightKeep - leftKeep || left.pageIndex - right.pageIndex || left.start - right.start;
  });
  const hasContext = neighbors.left.length >= 2 || neighbors.right.length >= 2;
  const match = candidates.find((candidate) => {
    if (candidate.leftoverScore > candidate.appliedScore && candidate.leftoverScore >= 2) return false;
    if (hasContext && candidate.appliedScore < 2 && candidate.leftoverScore >= 2) return false;
    return true;
  });
  return match || null;
}

function neighborScore(left, right, neighbors) {
  const leftHit = commonSuffixLength(left, neighbors.left);
  const rightHit = commonPrefixLength(right, neighbors.right);
  return (
    leftHit +
    rightHit +
    (neighbors.left && left.endsWith(neighbors.left) ? 8 : 0) +
    (neighbors.right && right.startsWith(neighbors.right) ? 8 : 0)
  );
}

function commonSuffixLength(left, right) {
  const a = String(left || "");
  const b = String(right || "");
  let count = 0;
  while (count < a.length && count < b.length && a[a.length - 1 - count] === b[b.length - 1 - count]) {
    count += 1;
  }
  return count;
}

function commonPrefixLength(left, right) {
  const a = String(left || "");
  const b = String(right || "");
  let count = 0;
  while (count < a.length && count < b.length && a[count] === b[count]) {
    count += 1;
  }
  return count;
}
