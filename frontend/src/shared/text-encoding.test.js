import test from "node:test";
import assert from "node:assert/strict";
import { decodeTextBytes } from "./text-encoding.js";

test("text restore decodes UTF-8 and strips its BOM", () => {
  const bytes = Uint8Array.from([0xef, 0xbb, 0xbf, ...new TextEncoder().encode("中文")]);
  assert.equal(decodeTextBytes(bytes), "中文");
});

test("text restore decodes little and big endian UTF-16", () => {
  assert.equal(decodeTextBytes(Uint8Array.from([0xff, 0xfe, 0x2d, 0x4e, 0x87, 0x65])), "中文");
  assert.equal(decodeTextBytes(Uint8Array.from([0xfe, 0xff, 0x4e, 0x2d, 0x65, 0x87])), "中文");
});

test("text restore falls back to GB18030", () => {
  assert.equal(decodeTextBytes(Uint8Array.from([0xd6, 0xd0, 0xce, 0xc4])), "中文");
});
