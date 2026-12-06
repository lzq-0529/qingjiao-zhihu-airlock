function fallbackHash(text) {
  let hash = 2166136261;
  for (let index = 0; index < text.length; index += 1) {
    hash ^= text.charCodeAt(index);
    hash = Math.imul(hash, 16777619);
  }
  return `${(hash >>> 0).toString(16).padStart(8, "0")}:${text.length}`;
}

export function syncOfficeCacheKey(fileName, base64) {
  const text = String(base64 || "");
  if (!text) return "";
  const len = text.length;
  const step = Math.max(1, Math.floor(len / 67108864));
  let h1 = 2166136261;
  let h2 = 0x9e3779b9;
  for (let i = 0; i < len; i += step) {
    const code = text.charCodeAt(i);
    h1 ^= code;
    h1 = Math.imul(h1, 16777619);
    h2 ^= code + i;
    h2 = Math.imul(h2, 2246822519);
  }
  return `${fileName || ""}:${(h1 >>> 0).toString(16).padStart(8, "0")}${(h2 >>> 0).toString(16).padStart(8, "0")}:${len}:${text.slice(0, 24)}:${text.slice(Math.max(0, len - 24))}`;
}

// Cache the complete content, not the ZIP header (shared by most Office files).
// HTTP LAN pages are not a secure context, so crypto.subtle may be missing.
export async function officeCacheKey(fileName, base64) {
  const subtle = globalThis.crypto?.subtle;
  if (subtle?.digest) {
    const digest = await subtle.digest("SHA-256", new TextEncoder().encode(base64));
    return `${fileName}:${Array.from(new Uint8Array(digest), (byte) => byte.toString(16).padStart(2, "0")).join("")}`;
  }
  return `${fileName}:${fallbackHash(base64)}`;
}

export function boundedCache(limit = 6) {
  const values = new Map();
  return {
    get(key) {
      if (!values.has(key)) return undefined;
      const value = values.get(key);
      values.delete(key); values.set(key, value);
      return value;
    },
    set(key, value) {
      values.delete(key); values.set(key, value);
      while (values.size > limit) values.delete(values.keys().next().value);
    },
    delete(key) { values.delete(key); },
    get size() { return values.size; },
  };
}

export function withTimeout(promise, milliseconds, message) {
  let timer;
  return Promise.race([promise, new Promise((_, reject) => {
    timer = setTimeout(() => reject(new Error(message)), milliseconds);
  })]).finally(() => clearTimeout(timer));
}
