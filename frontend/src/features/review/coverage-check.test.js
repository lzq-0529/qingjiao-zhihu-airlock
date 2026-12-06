import assert from "node:assert/strict";
import test from "node:test";
import { describeUncovered, findUncovered } from "./coverage-check.js";

const item = (text, original, type, token, from = 0) => {
  const unit = text.indexOf(original, from);
  const start = Array.from(text.slice(0, unit)).length;
  return { start, end: start + Array.from(original).length, original_text: original, entity_type: type, redacted_text: token };
};

test("another occurrence of redacted text is reported with the item's type", () => {
  const text = "张三签字。张三电话见附件。";
  const found = findUncovered(text, { items: [item(text, "张三", "PERSON", "{{人名_0001}}")] });
  assert.deepEqual(found, [{ start: 5, end: 7, original_text: "张三", entity_type: "PERSON", reason: "same-text" }]);
});

test("occurrences the user removed are not reported again", () => {
  const text = "苹果公司和苹果";
  const items = [item(text, "苹果", "ORGANIZATION", "{{机构_0001}}")];
  const exclusions = [item(text, "苹果", "ORGANIZATION", "{{机构_0001}}", 3)];
  assert.deepEqual(findUncovered(text, { items, exclusions }), []);
});

test("enabled number formats nothing covers are reported; disabled types are not", () => {
  const text = "电话 13987654321，邮箱 a@b.cn";
  const found = findUncovered(text, { enabledTypes: ["PHONE"] });
  assert.deepEqual(found.map((hit) => [hit.entity_type, hit.original_text]), [["PHONE", "13987654321"]]);
});

test("ID cards need a valid check digit and bank cards a valid Luhn sum", () => {
  const text = "身份证 110105199003078887，错号 110105199003078888，卡号 6225880112345674，订单 6225880112345678";
  const found = findUncovered(text, { enabledTypes: ["ID_CARD", "BANK_ACCOUNT"] });
  assert.deepEqual(found.map((hit) => hit.original_text).sort(), ["110105199003078887", "6225880112345674"].sort());
});

test("whitelisted values are skipped", () => {
  const text = "客服电话 13800138000";
  assert.deepEqual(findUncovered(text, { enabledTypes: ["PHONE"], whitelist: ["13800138000"] }), []);
});

test("positions are code points even after characters outside the BMP", () => {
  const text = "😀李四，李四";
  const found = findUncovered(text, { items: [item(text, "李四", "PERSON", "{{人名_0002}}")] });
  assert.deepEqual(found.map((hit) => [hit.start, hit.end]), [[4, 6]]);
});

test("a long item still counts as covering text deep inside it", () => {
  const long = "甲".repeat(3000);
  const text = `${long}13987654321`;
  const items = [{ start: 0, end: 3011, original_text: text, entity_type: "LOCATION", redacted_text: "{{地址_0001}}" }];
  assert.deepEqual(findUncovered(text, { items, enabledTypes: ["PHONE"] }), []);
});

test("descriptions group repeated text", () => {
  const lines = describeUncovered(
    [
      { original_text: "张三", entity_type: "PERSON", reason: "same-text" },
      { original_text: "张三", entity_type: "PERSON", reason: "same-text" },
      { original_text: "13987654321", entity_type: "PHONE", reason: "format" },
    ],
    (type) => ({ PHONE: "电话" })[type] || type
  );
  assert.deepEqual(lines, ["「张三」还有 2 处没盖住", "电话「13987654321」没有脱敏"]);
});
