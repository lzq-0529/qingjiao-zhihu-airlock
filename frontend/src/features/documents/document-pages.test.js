import test from "node:test";
import assert from "node:assert/strict";
import { paginateDocumentBlocks } from "./document-pages.js";

test("short word text stays on one page", () => {
  const pages = paginateDocumentBlocks([{ kind: "p", text: "甲方：乙公司。" }]);
  assert.equal(pages.length, 1);
  assert.equal(pages[0].length, 1);
});

test("long word text splits into browsable pages", () => {
  const blocks = Array.from({ length: 8 }, (_, index) => ({
    kind: "p",
    text: "甲".repeat(400),
    start: index * 400,
    end: (index + 1) * 400,
  }));
  const pages = paginateDocumentBlocks(blocks, 2200);
  assert.ok(pages.length > 1);
  assert.equal(pages.flat().length, 8);
});

test("redacted blocks keep the same page boundaries as source blocks", () => {
  const sourceBlocks = Array.from({ length: 12 }, (_, index) => ({
    kind: "p",
    text: `第${index + 1}段：` + "甲乙双方约定".repeat(80),
  }));
  const redactedBlocks = Array.from({ length: 12 }, (_, index) => ({
    kind: "p",
    text: `第${index + 1}段：` + "{{组织机构全称_0001}}{{组织机构全称_0002}}".repeat(80),
  }));
  const sourcePages = paginateDocumentBlocks(sourceBlocks, 2200);
  const redactedPages = paginateDocumentBlocks(redactedBlocks, 2200, sourceBlocks);
  assert.equal(redactedPages.length, sourcePages.length);
  assert.deepEqual(
    redactedPages.map((p) => p.length),
    sourcePages.map((p) => p.length)
  );
});

