import test from "node:test";
import assert from "node:assert/strict";
import { invalidateDocumentList, loadDocumentList, resetDocumentLibrary } from "./document-library.js";

function stubFetch(items, calls) {
  global.fetch = async () => {
    calls.count += 1;
    return {
      ok: true,
      status: 200,
      headers: new Map(),
      text: async () => JSON.stringify({ items }),
    };
  };
}

test("a second page reuses the cached list instead of re-querying", async () => {
  resetDocumentLibrary();
  const calls = { count: 0 };
  stubFetch([{ id: "a", chat_safe: true }], calls);

  assert.deepEqual(await loadDocumentList(), [{ id: "a", chat_safe: true }]);
  await loadDocumentList();
  assert.equal(calls.count, 1);
});

test("concurrent callers share one request", async () => {
  resetDocumentLibrary();
  const calls = { count: 0 };
  stubFetch([{ id: "a" }], calls);

  await Promise.all([loadDocumentList(), loadDocumentList(), loadDocumentList()]);
  assert.equal(calls.count, 1);
});

test("a write invalidates the cache so the next read sees it", async () => {
  resetDocumentLibrary();
  const calls = { count: 0 };
  stubFetch([{ id: "a" }], calls);

  await loadDocumentList();
  invalidateDocumentList();
  await loadDocumentList();
  assert.equal(calls.count, 2);
});

test("force bypasses a warm cache", async () => {
  resetDocumentLibrary();
  const calls = { count: 0 };
  stubFetch([{ id: "a" }], calls);

  await loadDocumentList();
  await loadDocumentList({ force: true });
  assert.equal(calls.count, 2);
});
