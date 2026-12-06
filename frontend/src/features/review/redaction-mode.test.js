import test from "node:test";
import assert from "node:assert/strict";

import {
  DEFAULT_REDACTION_MODE,
  REDACTION_MODE_OPTIONS,
  isRestorableMode,
  loadRedactionMode,
  maskSymbol,
  maskText,
  normalizeRedactionMode,
  redactionModeLabel,
  redactionModeOption,
  renderedItems,
  saveRedactionMode,
} from "./redaction-mode.js";

test("every file type shares one default: restorable placeholders", () => {
  assert.equal(DEFAULT_REDACTION_MODE, "placeholder");
  assert.equal(normalizeRedactionMode(), "placeholder");
  assert.equal(normalizeRedactionMode("unknown"), "placeholder");
  assert.deepEqual(REDACTION_MODE_OPTIONS.map((option) => option.value), ["placeholder", "black_box", "asterisk"]);
  assert.equal(REDACTION_MODE_OPTIONS.some((option) => /PDF/.test(option.label)), false);
});

test("files saved in the retired 转 Word mode open as placeholders", () => {
  assert.equal(normalizeRedactionMode("word_placeholder"), "placeholder");
  assert.equal(redactionModeLabel("word_placeholder"), redactionModeLabel("placeholder"));
});

test("only placeholders can be restored", () => {
  assert.equal(isRestorableMode("placeholder"), true);
  assert.equal(isRestorableMode("black_box"), false);
  assert.equal(isRestorableMode("asterisk"), false);
  assert.equal(redactionModeOption("placeholder").restorable, true);
  assert.equal(redactionModeOption("placeholder").statusLabel, "（可还原）");
  assert.equal(redactionModeOption("black_box").restorable, false);
  assert.equal(redactionModeOption("black_box").statusLabel, "（不可还原）");
  assert.equal(redactionModeOption("asterisk").restorable, false);
  assert.equal(redactionModeOption("asterisk").statusLabel, "（不可还原）");
});

test("masks keep whitespace and the character count, like the backend", () => {
  assert.equal(maskText("张 三", "black_box"), "█ █");
  assert.equal(maskText("😀李", "asterisk"), "**");
  assert.equal(maskText("张三", "placeholder"), "张三");
  assert.equal(maskSymbol("black_box"), "█");
  assert.equal(maskSymbol("asterisk"), "*");
  assert.equal(maskSymbol("placeholder"), "");
});

test("renderedItems swaps the shown text and leaves placeholders alone", () => {
  const items = [{ original_text: "张三", redacted_text: "{{人名_0001}}", start: 0, end: 2 }];
  assert.equal(renderedItems(items, "placeholder"), items);
  assert.deepEqual(renderedItems(items, "asterisk")[0], { ...items[0], redacted_text: "**" });
  assert.equal(items[0].redacted_text, "{{人名_0001}}");
});

test("the last choice is remembered", () => {
  const store = new Map();
  const storage = { getItem: (key) => store.get(key) ?? null, setItem: (key, value) => store.set(key, value) };
  assert.equal(loadRedactionMode(storage), "placeholder");
  saveRedactionMode("black_box", storage);
  assert.equal(loadRedactionMode(storage), "black_box");
  assert.equal(loadRedactionMode({ getItem: () => { throw new Error("blocked"); } }), "placeholder");
});
