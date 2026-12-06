import test from "node:test";
import assert from "node:assert/strict";
import { sourceKind } from "./source-kind.js";

test("a hand-added value is shown as manual even if the model also found it", () => {
  assert.equal(sourceKind(["ernie-ner", "manual"]), "manual");
});

test("a blacklist value takes top priority", () => {
  assert.equal(sourceKind(["ernie-ner", "manual", "blacklist"]), "blacklist");
});

test("model sources are shown as model", () => {
  assert.equal(sourceKind(["modelscope-raner"]), "model");
  assert.equal(sourceKind(["regex", "custom-gliner"]), "model");
});

test("everything else counts as a rule", () => {
  assert.equal(sourceKind(["regex", "lexicon"]), "rule");
  assert.equal(sourceKind([]), "rule");
  assert.equal(sourceKind(undefined), "rule");
});
