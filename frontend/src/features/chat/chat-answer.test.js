import test from "node:test";
import assert from "node:assert/strict";
import { localRestoreNotice, resolveChatAnswer } from "./chat-answer.js";

test("ordinary answers do not expose the local restore switch", () => {
  const answer = resolveChatAnswer({ role: "assistant", content: "普通回答。" }, "restored");
  assert.equal(answer.canRestore, false);
  assert.equal(answer.mode, "original");
  assert.equal(answer.content, "普通回答。");
});

test("restorable answers default to the AI original and can switch locally", () => {
  const message = {
    role: "assistant",
    content: "负责人是{{人名_0001}}。",
    restoration: {
      content: "负责人是李四。",
      applied_count: 1,
      document_names: ["合同.txt"],
      unmatched_count: 0,
      local_only: true,
    },
  };
  assert.deepEqual(resolveChatAnswer(message).content, "负责人是{{人名_0001}}。");
  const restored = resolveChatAnswer(message, "restored");
  assert.equal(restored.canRestore, true);
  assert.equal(restored.content, "负责人是李四。");
  assert.equal(
    localRestoreNotice(restored.restoration),
    "已按「合同.txt」的本地映射恢复 1 处，此步骤未调用 AI。"
  );
});

test("streaming answers never switch before the complete placeholder arrives", () => {
  const answer = resolveChatAnswer({
    role: "assistant",
    content: "负责人是【人名",
    streaming: true,
    restoration: { content: "负责人是李四。", applied_count: 1 },
  }, "restored");
  assert.equal(answer.canRestore, false);
});

test("partially restored answers are never presented as complete", () => {
  const answer = resolveChatAnswer({
    role: "assistant",
    content: "{{人名_0001}}与{{机构_0001}}签约。",
    restoration: {
      content: "李四与{{机构_0001}}签约。",
      applied_count: 1,
      unmatched_count: 1,
    },
  }, "restored");
  assert.equal(answer.canRestore, false);
  assert.equal(answer.content, "{{人名_0001}}与{{机构_0001}}签约。");
});
