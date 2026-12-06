import test from "node:test";
import assert from "node:assert/strict";
import { nextDownloadName } from "./download-names.js";
import { downloadText } from "./files.js";
import { downloadEndpoint } from "../app/api.js";
import { namesRelated } from "../features/review/restore-preview.js";

function setGlobal(t, name, value) {
  const descriptor = Object.getOwnPropertyDescriptor(globalThis, name);
  Object.defineProperty(globalThis, name, { configurable: true, writable: true, value });
  t.after(() => {
    if (descriptor) Object.defineProperty(globalThis, name, descriptor);
    else delete globalThis[name];
  });
}

test("redacted versions keep a persistent counter for each full filename", async (t) => {
  const values = new Map();
  setGlobal(t, "localStorage", { getItem: (key) => values.get(key), setItem: (key, value) => values.set(key, value) });
  assert.equal(await nextDownloadName("示例文本_脱敏.txt"), "示例文本_脱敏_1.txt");
  assert.equal(await nextDownloadName("示例文本_脱敏.txt"), "示例文本_脱敏_2.txt");
  assert.equal(await nextDownloadName("示例文本_脱敏.docx"), "示例文本_脱敏_1.docx");
  const reloaded = await import(`./download-names.js?reload=${Date.now()}`);
  assert.equal(await reloaded.nextDownloadName("示例文本_脱敏.txt"), "示例文本_脱敏_3.txt");
  assert.equal(await reloaded.nextDownloadName("示例文本_脱敏.txt"), "示例文本_脱敏_4.txt");
});

test("all redaction modes and the batch ZIP use simple numbers", async () => {
  for (const name of ["mode_涂黑.pdf", "mode_星号脱敏.xlsx", "mode_redacted.docx", "mode_blacked_out.pdf", "mode_masked.xlsx", "脱敏文件.zip", "redacted.zip"]) {
    assert.equal(await nextDownloadName(name), name.replace(/(\.[^.]+)$/, "_1$1"));
  }
  for (const name of ["原稿_2026.txt", "映射表.json", "已编号_脱敏_2.txt", "source.zip"]) {
    assert.equal(await nextDownloadName(name), name);
  }
});

test("storage denial still allows sequential downloads in the open page", async (t) => {
  setGlobal(t, "localStorage", { getItem() { throw new Error("denied"); }, setItem() { throw new Error("denied"); } });
  assert.equal(await nextDownloadName("private_脱敏.txt"), "private_脱敏_1.txt");
  assert.equal(await nextDownloadName("private_脱敏.txt"), "private_脱敏_2.txt");
});

test("blob exports and server downloads share one naming sequence", async (t) => {
  const names = [];
  setGlobal(t, "window", { setTimeout: (fn) => fn() });
  setGlobal(t, "document", {
    createElement: () => ({ click() { names.push(this.download); }, remove() {} }),
    body: { appendChild() {} },
  });
  t.mock.method(globalThis, "fetch", async () => new Response("second", { headers: { "content-disposition": "attachment; filename*=UTF-8''" + encodeURIComponent("mixed_脱敏.txt") } }));
  await downloadText("mixed_脱敏.txt", "first");
  assert.equal(await downloadEndpoint("/api/documents/archive?include=redacted"), "mixed_脱敏_2.txt");
  assert.deepEqual(names, ["mixed_脱敏_1.txt", "mixed_脱敏_2.txt"]);
});

test("native saves receive the base name so disk collisions determine the version", async (t) => {
  const names = [];
  setGlobal(t, "window", { __szzzDesktopSaveBlob: async (name) => { names.push(name); return { cancelled: true }; } });
  assert.equal(await downloadText("native_脱敏.txt", "content"), false);
  assert.deepEqual(names, ["native_脱敏.txt"]);
});

test("versioned copies still match their original restoration job", () => {
  for (const name of ["合同_脱敏_1.txt", "合同_脱敏_12 (1).txt", "合同_redacted_2.docx", "合同_涂黑_2.pdf"]) {
    assert.equal(namesRelated("合同.txt", name), true, name);
  }
  assert.equal(namesRelated("合同_2026.txt", "合同.txt"), false);
});
