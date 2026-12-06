// Only unsent work is kept here. Each account has its own non-extractable key.
// The server copy takes over as soon as it acknowledges a staged revision.
let opening;

export function createBrowserSaveCache(userId) {
  let available = true;
  const cryptoAvailable = Boolean(globalThis.crypto?.subtle);
  let encryptionKey;
  function database() {
    if (!userId) return Promise.reject(new Error("请登录后恢复修订"));
    if (!opening) opening = new Promise((resolve, reject) => {
      const request = indexedDB.open("szzz.pending-document-saves", 1);
      request.onupgradeneeded = () => {
        const db = request.result;
        db.createObjectStore("keys");
        const drafts = db.createObjectStore("drafts", { keyPath: ["userId", "id", "lineage"] });
        drafts.createIndex("account", "userId");
        drafts.createIndex("document", ["userId", "id"]);
      };
      request.onsuccess = () => {
        request.result.onversionchange = () => { request.result.close(); opening = undefined; };
        resolve(request.result);
      };
      request.onerror = () => reject(request.error);
      request.onblocked = () => reject(new Error("请关闭其他版本的工作台后重新读取"));
    }).catch((error) => { opening = undefined; throw error; });
    return opening;
  }

  async function transaction(store, mode, operation) {
    const db = await database();
    return new Promise((resolve, reject) => {
      const tx = db.transaction(store, mode);
      let result;
      tx.oncomplete = () => resolve(result);
      tx.onabort = () => reject(tx.error || new Error("浏览器无法保存修订"));
      operation(tx.objectStore(store), (value) => { result = value; });
    });
  }

  function key() {
    if (!encryptionKey) encryptionKey = (async () => {
      const existing = await transaction("keys", "readonly", (keys, done) => {
        const request = keys.get(userId);
        request.onsuccess = () => done(request.result);
      });
      if (existing) return existing;
      const candidate = await crypto.subtle.generateKey({ name: "AES-GCM", length: 256 }, false, ["encrypt", "decrypt"]);
      // Two tabs can create the account's first draft at the same time.
      return transaction("keys", "readwrite", (keys, done) => {
        const request = keys.get(userId);
        request.onsuccess = () => {
          if (!request.result) keys.put(candidate, userId);
          done(request.result || candidate);
        };
      });
    })().catch((error) => { encryptionKey = undefined; throw error; });
    return encryptionKey;
  }

  const cipher = (iv, id, lineage, token) => ({
    name: "AES-GCM", iv, additionalData: new TextEncoder().encode(JSON.stringify([userId, id, lineage, token])),
  });

  return {
    get available() { return available && cryptoAvailable; },
    async put(entry) {
      if (!cryptoAvailable) throw new Error("当前连接无法加密本机修订");
      const { id, lineage, token, previous, workspace } = entry;
      const iv = crypto.getRandomValues(new Uint8Array(12));
      const bytes = new TextEncoder().encode(JSON.stringify({ previous, workspace }));
      const data = await crypto.subtle.encrypt(cipher(iv, id, lineage, token), await key(), bytes);
      await transaction("drafts", "readwrite", (drafts) => drafts.put({ userId, id, lineage, token, iv, data }));
    },
    async list() {
      // Denied/unavailable storage (including privacy modes) still allows the
      // authenticated server journal. Decryption failures of *known* drafts
      // propagate so the workbench cannot silently show an older version.
      const rows = await transaction("drafts", "readonly", (drafts, done) => {
        const req = drafts.index("account").getAll(userId);
        req.onsuccess = () => done(req.result);
      }).catch((error) => {
        if (["SecurityError", "InvalidStateError", "NotAllowedError"].includes(error?.name) || typeof indexedDB === "undefined") {
          available = false;
          return [];
        }
        throw error;
      });
      if (rows.length && !cryptoAvailable) throw new Error("此浏览器有加密的待保存修订，请通过原安全连接重新打开");
      return Promise.all(rows.map(async ({ id, lineage, token, iv, data }) => {
        const plain = await crypto.subtle.decrypt(cipher(iv, id, lineage, token), await key(), data);
        return { id, lineage, token, ...JSON.parse(new TextDecoder().decode(plain)) };
      }));
    },
    async pending(ids) {
      if (!ids.length || !available) return false;
      return transaction("drafts", "readonly", (drafts, done) => {
        const index = drafts.index("document");
        for (const id of ids) {
          const req = index.count([userId, id]);
          req.onsuccess = () => { if (req.result) done(true); };
        }
      });
    },
    clearDocument(id) {
      if (!available) return;
      return transaction("drafts", "readwrite", (drafts) => {
        const keys = drafts.index("document").getAllKeys([userId, id]);
        keys.onsuccess = () => { for (const key of keys.result) drafts.delete(key); };
      });
    },
    remove({ id, lineage, token }) {
      return transaction("drafts", "readwrite", (drafts) => {
        const key = [userId, id, lineage];
        const req = drafts.get(key);
        req.onsuccess = () => { if (req.result?.token === token) drafts.delete(key); };
      });
    },
  };
}
