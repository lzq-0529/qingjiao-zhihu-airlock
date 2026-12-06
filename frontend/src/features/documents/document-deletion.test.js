import test from "node:test";
import assert from "node:assert/strict";
import { runOptimisticDocumentDelete } from "./document-deletion.js";

test("delete dialog closes before a slow server request finishes", async () => {
  let resolveRequest;
  const request = new Promise((resolve) => {
    resolveRequest = resolve;
  });
  let dialogOpen = true;
  let removed = false;

  const operation = runOptimisticDocumentDelete({
    removeImmediately() {
      dialogOpen = false;
      removed = true;
    },
    requestDelete() {
      return request;
    },
    restoreOnFailure() {
      removed = false;
    },
  });

  assert.equal(dialogOpen, false);
  assert.equal(removed, true);
  resolveRequest({ ok: true });
  await operation;
  assert.equal(removed, true);
});

test("optimistic delete restores the document when the request fails", async () => {
  let removed = false;
  let failure;

  await assert.rejects(
    runOptimisticDocumentDelete({
      removeImmediately() {
        removed = true;
      },
      requestDelete() {
        return Promise.reject(new Error("删除失败"));
      },
      restoreOnFailure(error) {
        removed = false;
        failure = error.message;
      },
    }),
    /删除失败/
  );

  assert.equal(removed, false);
  assert.equal(failure, "删除失败");
});
