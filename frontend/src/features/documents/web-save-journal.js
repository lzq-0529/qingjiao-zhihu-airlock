import { createBrowserSaveCache } from "./browser-save-cache.js";

// Unlike randomUUID, getRandomValues is also available on the supported HTTP intranet origin.
const newToken = () => Array.from(crypto.getRandomValues(new Uint8Array(16)), (byte) => byte.toString(16).padStart(2, "0")).join("");

const conflict = (message) => Object.assign(new Error(message), { status: 409 });

export function createWebSaveJournal({ userId, get, put, remove, cacheFor = createBrowserSaveCache, cache = cacheFor(userId) }) {
  const latest = new Map();
  const staged = new Map();
  const authorizedCaches = new Map([[userId, cache]]);
  const removeLocal = (entry) => (authorizedCaches.get(entry.owner) || cache).remove(entry);
  const cacheWrites = new Map();
  const ownLineage = newToken();
  const endpoint = (id) => `/api/documents/${encodeURIComponent(id)}/pending-save`;

  function backup(entry) {
    // The remote save queue can be blocked on a request. Persist newer input
    // independently, in edit order, coalescing intermediate snapshots.
    const previous = cacheWrites.get(entry.id);
    const task = (previous || Promise.resolve()).then(async () => {
      if (latest.get(entry.id) !== entry) return;
      try {
        await cache.put(entry);
        entry.local = true;
        if (entry.inherited && entry.inherited.lineage !== entry.lineage) await removeLocal(entry.inherited);
      } catch { /* a confirmed remote stage still provides durable recovery */ }
    });
    cacheWrites.set(entry.id, task);
    task.finally(() => { if (cacheWrites.get(entry.id) === task) cacheWrites.delete(entry.id); });
  }

  function edit(doc, workspace) {
    const old = latest.get(doc.id);
    if (old?.snapshot === doc) return old;
    const entry = { id: doc.id, lineage: ownLineage, token: newToken(), previous: staged.get(doc.id) || "",
      snapshot: doc, workspace, inherited: old?.inherited || (old?.local ? { id: old.id, lineage: old.lineage, token: old.token, owner: old.owner } : null) };
    latest.set(doc.id, entry);
    backup(entry);
    return entry;
  }

  return {
    edit,
    get localAvailable() { return cache.available !== false; },
    durable(id) {
      const entry = latest.get(id);
      return Boolean(entry && (entry.local || staged.get(id) === entry.token));
    },
    remote(id) { return Boolean(latest.get(id) && staged.get(id) === latest.get(id).token); },
    async load(onlyId) {
      const remote = await get("/api/documents/pending-saves");
      if (remote?.user_id !== userId) throw new Error("账号已切换，请刷新页面重新读取");
      if (!Array.isArray(remote?.items)) throw new Error("无法读取待保存的修订");
      // Signing into an existing account moves the guest's documents. Its local
      // ciphertext keeps its original key and is removed after successful staging.
      for (const guest of remote.merged_guest_ids || []) {
        if (!authorizedCaches.has(guest)) authorizedCaches.set(guest, cacheFor(guest));
      }
      const local = (await Promise.all([...authorizedCaches].map(async ([owner, store]) =>
        (await store.list()).map((row) => ({ ...row, owner }))))).flat();
      const drafts = new Map();
      for (const row of remote.items) {
        if (onlyId && row.document_id !== onlyId) continue;
        if (!row.token || row.document_id !== row.workspace?.id) throw new Error("服务器恢复记录不完整");
        staged.set(row.document_id, row.token);
        drafts.set(row.document_id, { id: row.document_id, token: row.token, workspace: row.workspace });
      }
      for (const entry of local) {
        if (onlyId && entry.id !== onlyId) continue;
        if (entry.workspace?.id !== entry.id) throw new Error("本机恢复记录不完整");
        const remoteToken = staged.get(entry.id) || "";
        const other = drafts.get(entry.id);
        // Multiple independent offline edits are kept separately. Choosing the
        // server version discards only the displayed draft; a reload shows the next.
        if (other?.local) {
          other.conflict = true;
          continue;
        }
        drafts.set(entry.id, { ...entry, local: true,
          conflict: Boolean(remoteToken && remoteToken !== entry.previous && remoteToken !== entry.token) });
      }
      return [...drafts.values()];
    },
    restore(entry, snapshot, disk) {
      const diskDigest = disk?.redactionMap?.source_digest;
      const pendingDigest = entry.workspace.redactionMap?.source_digest;
      latest.set(entry.id, { ...entry, snapshot, previous: entry.previous || "", inherited: entry.local ? entry : null });
      if (entry.conflict || (!disk && !entry.workspace.sourceFile?.scratch)
          || (diskDigest && pendingDigest && diskDigest !== pendingDigest)
          || Number(disk?.redactionMap?.review_revision || 0) > Number(entry.workspace.redactionMap?.review_revision || 0)) {
        return conflict("原件或复核版本已变化，请核对保存冲突。");
      }
      return null;
    },
    async save(doc, stageOnly) {
      const entry = latest.get(doc.id);
      if (!entry || entry.snapshot !== doc) return;
      if (staged.get(doc.id) !== entry.token) {
        const previous = staged.get(doc.id) || "";
        // A previous request in this tab may have finished after this edit was cached.
        if (entry.previous !== previous) {
          entry.previous = previous;
          backup(entry);
        }
        try {
          await put(endpoint(doc.id), { workspace: entry.workspace, token: entry.token, previous_token: previous, account_id: userId });
        } catch (error) {
          await cacheWrites.get(doc.id);
          throw error;
        }
        staged.set(doc.id, entry.token);
      }
      // Keep the browser copy during the network write, and remove it only after
      // staging succeeds. A newer snapshot may already occupy the same cache key.
      await cacheWrites.get(doc.id);
      if (entry.local) await removeLocal(entry);
      if (stageOnly) return;
      const saved = await put(`/api/documents/${encodeURIComponent(doc.id)}`, { pending_token: entry.token, account_id: userId });
      if (saved?.id !== doc.id) throw new Error("未能确认保存的文件，请重试");
      if ((saved.sourceVersion && entry.workspace.sourceVersion && saved.sourceVersion !== entry.workspace.sourceVersion)
          || Number(saved.redactionMap?.review_revision || 0) > Number(entry.workspace.redactionMap?.review_revision || 0)) {
        throw conflict("服务器上的原件或复核版本已更新，请核对后再保存。");
      }
      staged.delete(doc.id);
      if (latest.get(doc.id) === entry) latest.delete(doc.id);
      return saved;
    },
    async discard(id) {
      const entry = latest.get(id);
      if (!entry) return;
      await cacheWrites.get(id);
      // Never delete the other editor's staged decision on a losing CAS.
      if (entry.token === staged.get(id)) await remove(`${endpoint(id)}?token=${encodeURIComponent(entry.token)}`);
      if (entry.local) await removeLocal(entry);
      if (entry.inherited) await removeLocal(entry.inherited);
      latest.delete(id);
      staged.delete(id);
    },
    async forgetDeleted(id) {
      await cacheWrites.get(id);
      await Promise.all([...authorizedCaches.values()].map((store) => store.clearDocument(id)));
      latest.delete(id);
      staged.delete(id);
    },
    async pending(ids) {
      await Promise.all(ids.map((id) => cacheWrites.get(id)));
      return ids.some((id) => latest.has(id))
        || (await Promise.all([...authorizedCaches.values()].map((store) => store.pending(ids)))).some(Boolean);
    },
  };
}
