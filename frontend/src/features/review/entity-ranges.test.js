import test from "node:test";
import assert from "node:assert/strict";
import {
  appliedItems,
  clipRanges,
  compactQuery,
  pairAcrossHaystacks,
  pairAppliedAcrossHaystacks,
  pairAppliedOccurrences,
  pairQueryOccurrences,
} from "./entity-ranges.js";

const first = { id: "org-first", redacted_text: "【机构4】", original_text: "中信信托", start: 10 };
const second = { id: "org-second", redacted_text: "【机构4】", original_text: "中信信托", start: 80 };

test("same token keeps document order instead of reusing the first item", () => {
  const ranges = pairQueryOccurrences("见【机构4】与【机构4】", [first, second], (item) => item.redacted_text);
  assert.equal(ranges.length, 2);
  assert.equal(ranges[0].item.id, "org-first");
  assert.equal(ranges[1].item.id, "org-second");
});

test("later pages do not reuse the first occurrence item", () => {
  const pages = pairAcrossHaystacks(
    ["首页【机构4】", "内页【机构4】还有【机构4】"],
    [first, second, { id: "org-third", redacted_text: "【机构4】", original_text: "中信信托", start: 200 }],
    (item) => item.redacted_text
  );
  assert.equal(pages[0][0].item.id, "org-first");
  assert.deepEqual(
    pages[1].map((range) => range.item.id),
    ["org-second", "org-third"]
  );
});

test("clipRanges keeps the occurrence that belongs to the current slice", () => {
  const ranges = pairQueryOccurrences("【机构4】……【机构4】", [first, second], (item) => item.redacted_text);
  const secondSlice = clipRanges(ranges, 6, 12);
  assert.equal(secondSlice.length, 1);
  assert.equal(secondSlice[0].item.id, "org-second");
});

test("unchanged dates are not treated as applied replacements", () => {
  assert.deepEqual(
    appliedItems([
      { id: "keep", original_text: "2026年6月30日", redacted_text: "2026年6月30日" },
      { id: "org", original_text: "中信信托", redacted_text: "【机构18】" },
    ]).map((item) => item.id),
    ["org"]
  );
});

test("source highlights follow applied tokens, not leftover title text", () => {
  const items = [
    { id: "body-1", original_text: "中信信托", redacted_text: "【机构6】", start: 20 },
    { id: "body-2", original_text: "中信信托", redacted_text: "【机构9】", start: 80 },
  ];
  const original = "FABEBE营销话术-中信信托系列中信信托固定收益中信信托研发";
  const redacted = "FABEBE营销话术-中信信托系列【机构6】固定收益【机构9】研发";
  const source = pairAppliedOccurrences(original, redacted, items);
  const tokens = pairQueryOccurrences(redacted, appliedItems(items), (item) => item.redacted_text);
  assert.deepEqual(
    source.map((range) => `${range.item.id}:${original.slice(range.start, range.end)}`),
    ["body-1:中信信托", "body-2:中信信托"]
  );
  assert.equal(original.slice(source[0].start, source[0].end + 2), "中信信托固定");
  assert.equal(original.slice(source[1].start, source[1].end + 2), "中信信托研发");
  assert.deepEqual(
    tokens.map((range) => `${range.item.id}:${redacted.slice(range.start, range.end)}`),
    ["body-1:【机构6】", "body-2:【机构9】"]
  );
});

test("full company names stay paired with their own tokens", () => {
  const items = [
    { id: "full", original_text: "中信信托有限责任公司", redacted_text: "【机构14】", start: 0 },
    { id: "short", original_text: "中信信托", redacted_text: "【机构6】", start: 30 },
  ];
  const original = "中信信托有限责任公司担任管理人中信信托固定";
  const redacted = "【机构14】担任管理人【机构6】固定";
  const source = pairAppliedOccurrences(original, redacted, items);
  assert.deepEqual(
    source.map((range) => `${range.item.id}:${original.slice(range.start, range.end)}`),
    ["full:中信信托有限责任公司", "short:中信信托"]
  );
});

test("applied pairing across pages does not highlight leftover headers", () => {
  const items = [
    { id: "body-1", original_text: "中信信托", redacted_text: "【机构6】", start: 20 },
    { id: "body-2", original_text: "中信信托", redacted_text: "【机构9】", start: 80 },
  ];
  const pages = pairAppliedAcrossHaystacks(
    ["标题中信信托系列", "中信信托固定收益中信信托研发"],
    "标题中信信托系列【机构6】固定收益【机构9】研发",
    items,
    compactQuery
  );
  assert.equal(pages[0].length, 0);
  assert.deepEqual(
    pages[1].map((range) => range.item.id),
    ["body-1", "body-2"]
  );
});

test("zero-width characters in source text still match PDF haystacks that stripped them", () => {
  const items = [
    { id: "org-1", original_text: "天风天睿投资有限公司", redacted_text: "{{机构_0074}}", start: 10 },
    { id: "org-2", original_text: "天风天\u200b睿投资有限公司", redacted_text: "{{机构_0075}}", start: 30 },
  ];
  const pages = pairAppliedAcrossHaystacks(
    ["拟竞标天风天睿投资有限公司等之间合伙私募基金纠纷，对方当事人为天风天睿投资有限公司、天风证券"],
    "拟竞标{{机构_0074}}等之间合伙私募基金纠纷，对方当事人为{{机构_0075}}、天风证券",
    items,
    compactQuery
  );
  assert.deepEqual(
    pages[0].map((range) => range.item.id),
    ["org-1", "org-2"]
  );
});

test("repeating Word header/footer items highlight on every PDF preview page in both source and redacted views", () => {
  const headerItem = {
    id: "hdr-org",
    original_text: "海润天睿律师事务所",
    redacted_text: "{{机构_0001}}",
    start: 100,
    end: 109,
  };
  const sourcePages = [
    "第一页正文海润天睿律师事务所",
    "第二页正文海润天睿律师事务所",
    "第三页正文海润天睿律师事务所",
  ];
  const redactedText = "第一页正文\n第二页正文\n第三页正文\n{{机构_0001}}";
  const sourceMatches = pairAppliedAcrossHaystacks(sourcePages, redactedText, [headerItem], compactQuery);
  assert.equal(sourceMatches[0].length, 1);
  assert.equal(sourceMatches[1].length, 1);
  assert.equal(sourceMatches[2].length, 1);

  const redactedPages = [
    "第一页正文{{机构_0001}}",
    "第二页正文{{机构_0001}}",
    "第三页正文{{机构_0001}}",
  ];
  const redactedMatches = pairAcrossHaystacks(redactedPages, [headerItem], (item) => compactQuery(item.redacted_text));
  assert.equal(redactedMatches[0].length, 1);
  assert.equal(redactedMatches[1].length, 1);
  assert.equal(redactedMatches[2].length, 1);
});
