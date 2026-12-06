import test from "node:test";
import assert from "node:assert/strict";
import { locateWordSelection } from "./word-selection.js";

test("Word returns source code-point offsets for unmasked text in the original and all redaction modes", () => {
  const original = "👩‍💻甲方\n张某\n\t按照考试标准完成第一遍。\n";
  for (const mode of ["source", "redacted"]) {
    for (const replacement of ["{{姓名_0001}}", "**", "██"]) {
      const fields = [{ original_text: "张某", redacted_text: replacement, start: 6, end: 8 }];
      const shown = mode === "source" ? original : original.replace("张某", replacement);
      const pick = { text: "按照考试标准完成第一遍。\r\n", mode };
      const result = locateWordSelection(original, shown, fields, pick);
      assert.deepEqual(result.range, { originalText: pick.text.trim(), start: 10, end: 22 });
      assert.deepEqual(result.ranges, [result.range]);
    }
  }
});

test("Word does not pick part of a placeholder, redirect to its literal twin or use stale artifact offsets", () => {
  const source = "张三\n姓名";
  const shown = "{{姓名}}\n姓名";
  const fields = [{ original_text: "张三", redacted_text: "{{姓名}}", start: 0, end: 2 }];
  const resolve = (text, context = {}, value = shown) =>
    locateWordSelection(source, value, fields, { text, mode: "redacted", ...context });
  assert.equal(resolve("姓名"), null);
  assert.equal(resolve("姓名", { before: "{{" }), null);
  assert.equal(resolve("}}\n姓名"), null);
  assert.equal(resolve("姓名", { before: "\n" }).range.start, 3);
  assert.equal(resolve("姓名", { before: "\n" }, "旧文件\n姓名"), null);
  assert.equal(resolve(""), null);
});

test("Word only offers a single occurrence when neighboring text identifies it", () => {
  const source = "甲段同名。\n乙段同名。";
  const all = locateWordSelection(source, source, [], { text: "同名" });
  assert.equal(all.range, null);
  assert.deepEqual(all.ranges.map(r => r.start), [2, 8]);
  assert.equal(locateWordSelection(source, source, [], { text: "同名", before: "乙段" }).range.start, 8);
});

test("repeated Word selections respect the manual-field batch limit and preserve the precise last occurrence", () => {
  const source = "姓名 ".repeat(200) + "最后姓名";
  const ambiguous = locateWordSelection(source, source, [], { text: "姓名" });
  assert.equal(ambiguous, null);
  const last = locateWordSelection(source, source, [], { text: "姓名", before: "最后" });
  assert.deepEqual(last.ranges, [{ start: 602, end: 604, originalText: "姓名" }]);
});

test("overlapping literal matches can only be marked when the exact one is identified", () => {
  const source = "甲甲甲";
  assert.equal(locateWordSelection(source, source, [], { text: "甲甲" }), null);
  const pick = locateWordSelection(source, source, [], { text: "甲甲", before: "甲" });
  assert.deepEqual(pick.ranges, [{ start: 1, end: 3, originalText: "甲甲" }]);
});

test("Word table delimiters do not suppress unambiguous local paragraph context", () => {
  const source = "任务\n\t左甲，右甲。\n";
  const pick = { text: "甲", before: "任务\n左甲，右", after: "。", beforeInParagraph: "左甲，右", afterInParagraph: "。" };
  assert.equal(locateWordSelection(source, source, [], pick).range.start, [...source].lastIndexOf("甲"));
});

test("old review text cannot redirect a pick in a previously unindexed control", () => {
  const source = "正文乙方张三。";
  const pick = { text: "张三", beforeInParagraph: "控件甲方", afterInParagraph: "。" };
  assert.equal(locateWordSelection(source, source, [], pick), null);
});

test("a whole paragraph missing from an old map cannot redirect to another story", () => {
  const old = "旧位置\n张三\n旧段落";
  const pick = { text: "张三", before: "控件上文\n", after: "\n控件下文", beforeInParagraph: "", afterInParagraph: "" };
  assert.equal(locateWordSelection(old, old, [], pick), null);
});

test("invalid saved coordinates cannot be clamped onto a legitimate field", () => {
  const source = "新正文";
  for (const [start, end] of [[-1, 1], [2, 30], [1.5, 2], [2, 2]]) {
    const field = { start, end, original_text: source.slice(start < 0 ? 0 : start, end), redacted_text: "字段" };
    assert.equal(locateWordSelection(source, source, [field], { text: "正文" }), null);
    assert.equal(locateWordSelection(source, source, [field], { text: "新" }), null);
  }
});

test("Word selections with special bullets, Wingdings PUA symbols, tabs, or soft breaks still locate source text", () => {
  const source =
    "RS：50题（如果时间少，就1小时）\n" +
    "将句子从短到长排列；\n" +
    "从最短的句子开始，听一遍之后直接复述，争取说出一部分词（至少4-5词）说顺。\n" +
    "看原文盘点没有读出的词（包括放弃的词），再听音频。\n";
  // Case 1: OnlyOffice selection includes soft line break and bullet symbols in neighboring context
  const pick1 = {
    text: "从最短的句子开始，听一遍之后直接复述，\v争取说出一部分词（至少4-5词）说顺。",
    before: "➢\t将句子从短到长排列；\n➢\t",
    after: "\n➢\t看原文盘点没有读出的词",
    beforeInParagraph: "➢\t",
    afterInParagraph: "",
  };
  const r1 = locateWordSelection(source, source, [], pick1);
  assert.ok(r1, "bulleted paragraph with soft break should resolve");
  assert.equal(r1.text, "从最短的句子开始，听一遍之后直接复述，争取说出一部分词（至少4-5词）说顺。");
  assert.equal(source.slice(r1.range.start, r1.range.end), r1.text);

  // Case 2: Selection itself includes Wingdings PUA bullet (\uf0d8) and tab
  const pick2 = {
    text: "\uf0d8\t从最短的句子开始，听一遍之后直接复述，",
    before: "将句子从短到长排列；\n",
    after: "争取说出一部分词",
  };
  const r2 = locateWordSelection(source, source, [], pick2);
  assert.ok(r2, "PUA Wingdings bullet in selection should resolve");
  assert.equal(r2.text, "从最短的句子开始，听一遍之后直接复述，");
  assert.equal(source.slice(r2.range.start, r2.range.end), r2.text);
});
