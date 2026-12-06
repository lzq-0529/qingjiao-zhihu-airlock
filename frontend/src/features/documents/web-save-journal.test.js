import assert from "node:assert/strict";
import test from "node:test";
import { createWebSaveJournal } from "./web-save-journal.js";

function fixture(cache) {
  const staged = new Map();
  const options = {
    userId: "owner", cache,
    get: async () => ({ user_id: "owner", items: [...staged.values()] }),
    async put(path, payload) {
      assert.equal(payload.account_id, "owner");
      if (payload.workspace) {
        assert.match(payload.token, /^[a-f0-9]{32}$/);
        staged.set(payload.workspace.id, { document_id: payload.workspace.id, token: payload.token, workspace: payload.workspace });
        return { ok: true };
      }
      const id = path.split("/").at(-1);
      const entry = staged.get(id);
      assert.equal(payload.pending_token, entry.token);
      staged.delete(id);
      return entry.workspace;
    },
  };
  return { staged, options };
}

test("absent IndexedDB still allows authenticated online saves and protects offline edits in memory", async () => {
  const { options } = fixture();
  const journal = createWebSaveJournal(options);
  assert.deepEqual(await journal.load(), []);
  assert.equal(journal.localAvailable, false);
  const doc = { id: "word", sourceText: "合成复核" };
  journal.edit(doc, doc);
  assert.deepEqual(await journal.save(doc), doc);
  const offline = createWebSaveJournal({ ...options, put: async () => { throw new Error("offline"); } });
  await offline.load();
  offline.edit(doc, doc);
  await assert.rejects(offline.save(doc), /offline/);
  assert.equal(offline.durable(doc.id), false);
  assert.equal(await offline.pending([doc.id]), true);
});

test("newer input survives reload even while the previous network save remains outstanding", async () => {
  const local = new Map();
  const cache = {
    put: async (row) => local.set(row.lineage, { id: row.id, lineage: row.lineage, token: row.token,
      previous: row.previous, workspace: row.workspace }),
    remove: async (row) => { if (local.get(row.lineage)?.token === row.token) local.delete(row.lineage); },
    list: async () => [...local.values()], pending: async () => Boolean(local.size),
  };
  const { options } = fixture(cache);
  let release;
  let started;
  const waiting = new Promise((resolve) => { started = resolve; });
  const journal = createWebSaveJournal({ ...options, async put(path, payload) {
    if (payload.previous_token === "") {
      started();
      await new Promise((resolve) => { release = resolve; });
    }
    return options.put(path, payload);
  } });
  const first = { id: "word", redactionMap: { review_revision: 1 } };
  journal.edit(first, first);
  const inFlight = journal.save(first);
  await waiting;
  for (let revision = 2; revision <= 1001; revision++) {
    const doc = { id: "word", redactionMap: { review_revision: revision } };
    journal.edit(doc, doc);
  }
  assert.ok(await journal.pending(["word"]));
  assert.equal([...local.values()][0].workspace.redactionMap.review_revision, 1001);
  release();
  await inFlight;
  assert.equal(local.size, 1);
  const next = createWebSaveJournal(options);
  const [row] = await next.load();
  assert.equal(next.restore(row, row.workspace, first), null);
  assert.equal((await next.save(row.workspace)).redactionMap.review_revision, 1001);
  assert.equal(local.size, 0);
});

test("a session account mismatch never restores a different user's server drafts", async () => {
  const cache = { list: async () => [] };
  const journal = createWebSaveJournal({ userId: "alice", cache, get: async () => ({ user_id: "bob", items: [] }) });
  await assert.rejects(journal.load(), /账号已切换/);
});

test("a merged guest's offline Word edits recover under the verified member and clear from the guest cache", async () => {
  const workspace = { id: "word", redactionMap: { review_revision: 8 } };
  const guest = [{ id: "word", lineage: "guest-tab", token: "01020304050607080910111213141516", previous: "", workspace }];
  const memberCache = { list: async () => [], pending: async () => false };
  const guestCache = {
    list: async () => guest, pending: async () => Boolean(guest.length),
    remove: async (entry) => { if (entry.token === guest[0]?.token) guest.pop(); },
  };
  const { options } = fixture(memberCache);
  const journal = createWebSaveJournal({ ...options,
    get: async () => ({ user_id: "owner", items: [], merged_guest_ids: ["absorbed-guest"] }),
    cacheFor: (id) => { assert.equal(id, "absorbed-guest"); return guestCache; },
  });
  const [entry] = await journal.load();
  assert.ok(await journal.pending(["word"]));
  assert.equal(journal.restore(entry, workspace, { id: "word" }), null);
  await journal.save(workspace);
  assert.equal(guest.length, 0);
  assert.equal(await journal.pending(["word"]), false);
});
