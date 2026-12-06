import test from "node:test";
import assert from "node:assert/strict";

import { redactedPreviewMatchesMap } from "./redacted-preview-consistency.js";
import { renderedItems } from "./redaction-mode.js";

const items = [
  {
    id: "PERSON_0001",
    entity_type: "PERSON",
    original_text: "张三",
    redacted_text: "{{人名_0001}}",
    start: 4,
    end: 6,
  },
  {
    id: "PHONE_0002",
    entity_type: "PHONE",
    original_text: "13800138000",
    redacted_text: "{{电话_0001}}",
    start: 10,
    end: 21,
  },
];

test("redacted preview requires every mapped token", () => {
  assert.equal(
    redactedPreviewMatchesMap(
      "联系人：{{人名_0001}}，电话：{{电话_0001}}",
      items
    ),
    true
  );
  assert.equal(
    redactedPreviewMatchesMap(
      "联系人：{{人名_0001}}，电话：13800138000",
      items
    ),
    false
  );
});

test("legacy map tokens do not match a braces preview", () => {
  const legacy = items.map((item, index) => ({
    ...item,
    redacted_text: `【旧占位符${index + 1}】`,
  }));
  assert.equal(
    redactedPreviewMatchesMap(
      "联系人：{{人名_0001}}，电话：{{电话_0001}}",
      legacy
    ),
    false
  );
});

test("masked previews match renderedItems at their exact character positions", () => {
  const asterisk = renderedItems(items, "asterisk");
  assert.equal(redactedPreviewMatchesMap("联系人：**，电话：***********", asterisk), true);
  assert.equal(redactedPreviewMatchesMap("联系人：{{人名_0001}}，电话：{{电话_0001}}", asterisk), false);
});
