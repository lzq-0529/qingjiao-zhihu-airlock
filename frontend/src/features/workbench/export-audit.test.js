import test from "node:test";
import assert from "node:assert/strict";
import { exportAuditMessage } from "./export-audit.js";

test("a clean export produces no message", () => {
  assert.equal(exportAuditMessage({ residual: [] }), "");
  assert.equal(exportAuditMessage(undefined), "");
});

test("residual values are summed per value and hidden parts are called out", () => {
  const message = exportAuditMessage({
    residual: [
      { part: "ppt/slides/slide2.xml", text: "张三", count: 1, body: true },
      { part: "ppt/comments/comment1.xml", text: "张三", count: 2, body: false },
      { part: "ppt/slides/slide3.xml", text: "13800138000", count: 1, body: true },
    ],
  });
  assert.match(message, /仍有 4 处/);
  assert.match(message, /「张三」×3、「13800138000」/);
  assert.match(message, /其中 2 处在批注/);
});
