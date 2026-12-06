// LRU cache for parsed PDF page geometries, character indexes, and rendered page Blob URLs.
// Switching between documents (or between 原件预览 and 脱敏预览) reuses the parsed pages
// and painted bitmaps in 0ms instead of re-running atob + pdf.js + canvas.toBlob.

export function pdfCacheKey(source) {
  if (!source || typeof source !== "string") return "";
  if (source.startsWith("/api/") || source.startsWith("http://") || source.startsWith("https://") || source.startsWith("blob:")) {
    return source;
  }
  const len = source.length;
  const step = Math.max(1, Math.floor(len / 67108864));
  let h1 = 2166136261;
  let h2 = 0x9e3779b9;
  for (let i = 0; i < len; i += step) {
    const code = source.charCodeAt(i);
    h1 ^= code;
    h1 = Math.imul(h1, 16777619);
    h2 ^= code + i;
    h2 = Math.imul(h2, 2246822519);
  }
  const head = source.slice(0, 32);
  const tail = source.slice(Math.max(0, len - 32));
  return `b64:${len}:${(h1 >>> 0).toString(16).padStart(8, "0")}${(h2 >>> 0).toString(16).padStart(8, "0")}:${head}:${tail}`;
}

const INVISIBLE_OR_SPACE_CHAR = /[\s\u00ad\u200b\u200c\u200e\u200f\u202a-\u202e\u2060-\u206f\ufeff]/;

export function enrichPageTextIndex(page) {
  if (!page) return page;
  const rawChars = page.chars || [];
  if (page._indexedCharsRef === rawChars && Array.isArray(page.usableChars) && typeof page.haystack === "string") {
    return page;
  }
  const usableChars = rawChars.filter((item) => !INVISIBLE_OR_SPACE_CHAR.test(item.ch));
  const haystack = usableChars.map((item) => item.ch).join("");
  return {
    ...page,
    usableChars,
    haystack,
    _indexedCharsRef: rawChars,
  };
}

export function createPdfPageCache(limit = 8, { revokeUrl } = {}) {
  const entries = new Map();
  const revoke =
    revokeUrl ||
    ((url) => {
      if (url && typeof URL !== "undefined" && typeof URL.revokeObjectURL === "function") {
        try {
          URL.revokeObjectURL(url);
        } catch {
          /* ignore */
        }
      }
    });

  function disposeEntry(entry) {
    if (!entry) return;
    if (entry.images) {
      for (const url of entry.images.values()) {
        revoke(url);
      }
      entry.images.clear();
    }
    if (entry.task && typeof entry.task.destroy === "function") {
      try {
        entry.task.destroy();
      } catch {
        /* ignore */
      }
      entry.task = null;
    }
  }

  function touch(key) {
    const entry = entries.get(key);
    if (!entry) return undefined;
    entries.delete(key);
    entries.set(key, entry);
    return entry;
  }

  function evictIfNeeded() {
    while (entries.size > limit) {
      const oldestKey = entries.keys().next().value;
      const oldest = entries.get(oldestKey);
      entries.delete(oldestKey);
      disposeEntry(oldest);
    }
  }

  function ensureEntry(key) {
    let entry = touch(key);
    if (!entry) {
      entry = { key, pages: null, task: null, complete: false, images: new Map() };
      entries.set(key, entry);
      evictIfNeeded();
    }
    return entry;
  }

  return {
    getPages(source) {
      const key = pdfCacheKey(source);
      if (!key) return null;
      const entry = touch(key);
      return entry?.complete && entry?.pages ? entry.pages : null;
    },
    setPages(source, pages, { task = null, complete = true } = {}) {
      const key = pdfCacheKey(source);
      if (!key || !Array.isArray(pages)) return null;
      const entry = ensureEntry(key);
      const indexed = pages.map(enrichPageTextIndex);
      entry.pages = indexed;
      entry.complete = Boolean(complete);
      if (task) entry.task = task;
      return indexed;
    },
    getImage(source, pageKey) {
      const key = pdfCacheKey(source);
      if (!key) return "";
      const entry = touch(key);
      return entry?.images.get(String(pageKey)) || "";
    },
    setImage(source, pageKey, url) {
      const key = pdfCacheKey(source);
      if (!key || !url) return;
      const entry = ensureEntry(key);
      const slot = String(pageKey);
      const prev = entry.images.get(slot);
      if (prev && prev !== url) revoke(prev);
      entry.images.set(slot, url);
    },
    delete(source) {
      const key = pdfCacheKey(source);
      if (!key) return;
      const entry = entries.get(key);
      if (!entry) return;
      entries.delete(key);
      disposeEntry(entry);
    },
    clear() {
      for (const entry of entries.values()) {
        disposeEntry(entry);
      }
      entries.clear();
    },
    get size() {
      return entries.size;
    },
  };
}

export const sharedPdfPageCache = createPdfPageCache(8);
