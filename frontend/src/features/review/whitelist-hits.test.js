import assert from "node:assert/strict";
import test from "node:test";
import {
  blacklistHits,
  compactWhitelistText,
  findLiteralOccurrenceRanges,
  foldWhitelistText,
  matchesDictionaryValue,
  whitelistHits,
} from "./whitelist-hits.js";

test("folding matches the backend: full-width, spacing and case do not matter", () => {
  assert.equal(foldWhitelistText("  ＡＢＣ  公司 \n 甲 "), "abc 公司 甲");
});

test("matchesDictionaryValue handles line wraps, full/half-width brackets, zero-width chars, and preserves ASCII word boundaries", () => {
  assert.equal(
    matchesDictionaryValue("北京大成\n（昆明）律师事务所", "北京大成(昆明)律师事务所"),
    true
  );
  assert.equal(
    matchesDictionaryValue("天风天\u200b睿投资有限公司", "天风天睿投资有限公司"),
    true
  );
  assert.equal(
    matchesDictionaryValue("Alice   Smith", "alice smith"),
    true
  );
  assert.equal(
    matchesDictionaryValue("a b", "ab"),
    false
  );
  assert.equal(
    compactWhitelistText("北京大成\n（昆明）律师事务所"),
    "北京大成(昆明)律师事务所"
  );
});

test("findLiteralOccurrenceRanges locates wrapped and bracket-variant occurrences in sourceText", () => {
  const text = "甲方：北京大成\n（昆明）律师事务所，乙方：北京大成(昆明)律师事务所。";
  const ranges = findLiteralOccurrenceRanges(text, "北京大成（昆明）律师事务所");
  assert.equal(ranges.length, 2);
  assert.equal(ranges[0].text, "北京大成\n（昆明）律师事务所");
  assert.equal(ranges[1].text, "北京大成(昆明)律师事务所");
});

test("blacklistHits and whitelistHits track partial redaction when only 1 of multiple occurrences is redacted", () => {
  const text = "北京大成（昆明）律师事务所与北京大成\n(昆明)律师事务所签署协议。";
  const mapItems = [
    { id: "1", original_text: "北京大成（昆明）律师事务所", confirmed: true, start: 0, end: 13 },
  ];
  const bl = blacklistHits(
    text,
    [{ id: "b1", value: "北京大成（昆明）律师事务所", entity_type: "ORGANIZATION" }],
    mapItems
  );
  assert.equal(bl.length, 1);
  assert.equal(bl[0].count, 2);
  assert.equal(bl[0].redactedCount, 1);
  assert.equal(bl[0].isRedacted, true);
  assert.equal(bl[0].partiallyRedacted, true);
  assert.equal(bl[0].isNormal, false);
});

test("only entries that occur in the document are listed, most frequent first", () => {
  const text = "大成律师事务所与 DENTONS 合作。大成负责诉讼，dentons 负责仲裁。";
  const hits = whitelistHits(text, [
    { id: "a", value: "Dentons" },
    { id: "b", value: "大成" },
    { id: "c", value: "金杜" },
  ]);
  assert.deepEqual(
    hits.map((hit) => [hit.entry.id, hit.count]),
    [["b", 2], ["a", 2]]
  );
});

test("disabled and empty entries are ignored", () => {
  const hits = whitelistHits("张三和李四", [
    { id: "a", value: "张三", enabled: false },
    { id: "b", value: "" },
    { id: "c", value: "李四" },
  ]);
  assert.deepEqual(hits.map((hit) => hit.entry.id), ["c"]);
});

test("whitelistHits and blacklistHits track current-file redaction status and normal vs overridden states", () => {
  const text = "出管局与中华人民共和国签署合同，项目代号海鸥九号，备用代号北辰。";
  const mapItems = [
    { id: "1", original_text: "出管局", confirmed: true },
    { id: "2", original_text: "海鸥九号", confirmed: true },
  ];
  const wl = whitelistHits(
    text,
    [
      { id: "w1", value: "中华人民共和国", entity_type: "ORGANIZATION" },
      { id: "w2", value: "出管局", entity_type: "ORGANIZATION" },
    ],
    mapItems
  );
  const wNormal = wl.find((h) => h.entry.id === "w1");
  const wOverridden = wl.find((h) => h.entry.id === "w2");
  // Whitelist normal state: unredacted (isRedacted=false, isNormal=true)
  assert.equal(wNormal.isRedacted, false);
  assert.equal(wNormal.isNormal, true);
  // Whitelist overridden in this file: redacted (isRedacted=true, isNormal=false)
  assert.equal(wOverridden.isRedacted, true);
  assert.equal(wOverridden.isNormal, false);

  const bl = blacklistHits(
    text,
    [
      { id: "b1", value: "海鸥九号", entity_type: "PROJECT_NAME" },
      { id: "b2", value: "北辰", entity_type: "PROJECT_NAME" },
    ],
    mapItems
  );
  const bNormal = bl.find((h) => h.entry.id === "b1");
  const bOverridden = bl.find((h) => h.entry.id === "b2");
  // Blacklist normal state: redacted (isRedacted=true, isNormal=true)
  assert.equal(bNormal.isRedacted, true);
  assert.equal(bNormal.isNormal, true);
  // Blacklist overridden in this file: unredacted (isRedacted=false, isNormal=false)
  assert.equal(bOverridden.isRedacted, false);
  assert.equal(bOverridden.isNormal, false);
});
