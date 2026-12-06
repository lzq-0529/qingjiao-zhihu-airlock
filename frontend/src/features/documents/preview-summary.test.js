import test from "node:test";
import assert from "node:assert/strict";

import { buildPreviewSummary } from "./preview-summary.js";

test("preview statistics stay compact and translate internal region keys", () => {
  const summary = buildPreviewSummary(
    {
      total: 70,
      region_total: 48,
      ORGANIZATION: 47,
      MONEY: 9,
      DATE: 4,
      PHONE: 10,
    },
    (type) =>
      ({
        ORGANIZATION: "组织机构全称",
        MONEY: "金额",
        DATE: "日期",
        PHONE: "电话号码",
      })[type] || type
  );

  assert.equal(summary.compact, "共 118 处 · 5 类");
  assert.equal(summary.entries[0].label, "页面区域");
  assert.equal(summary.fullText.includes("region_total"), false);
  assert.equal(
    summary.fullText,
    "页面区域 48 · 组织机构全称 47 · 电话号码 10 · 金额 9 · 日期 4"
  );
});
