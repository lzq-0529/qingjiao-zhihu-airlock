import test from "node:test";
import assert from "node:assert/strict";
import { defaultOutputPolicy, processingOptionsFor, validateProcessingOptions, outputPolicyWarning, outputDefaultsFor, readOutputDefaults, scenarioSelection } from "./processing-options.js";
import { redactBySpans } from "../review/span-contract.js";
import { renderedItems } from "../review/redaction-mode.js";

test("a mixed policy renders blanks, visible tails and placeholders without shifting later source spans", () => {
  const text = "😀张三 13800138000 李四";
  const items = [
    { original_text: "张三", redacted_text: "{{人名_0001}}", rendered_text: "", output_mode: "blank", start: 1, end: 3 },
    { original_text: "13800138000", redacted_text: "{{电话_0001}}", rendered_text: "138****8000", output_mode: "partial", start: 4, end: 15 },
    { original_text: "李四", redacted_text: "{{人名_0002}}", start: 16, end: 18 },
  ];
  const expected = "😀 138****8000 {{人名_0002}}";
  assert.equal(redactBySpans(text, items), expected);
  assert.equal(redactBySpans(text, renderedItems(items, "placeholder")), expected);
  assert.equal(items[0].redacted_text, "{{人名_0001}}");
});

test("different original values may share irreversible output while tokens stay unique", () => {
  const items = [
    { original_text: "张三", redacted_text: "{{人名_0001}}", rendered_text: "**", start: 0, end: 2 },
    { original_text: "李四", redacted_text: "{{人名_0002}}", rendered_text: "**", start: 3, end: 5 },
  ];
  assert.equal(redactBySpans("张三 李四", renderedItems(items, "placeholder")), "** **");
});

test("a policy mode change sends only that mode's server-accepted parameters", () => {
  assert.deepEqual(defaultOutputPolicy("blank"), { mode: "blank" });
  assert.deepEqual(defaultOutputPolicy("money"), { mode: "money", multiply: "1.00", add: "0.00" });
});

test("editing options never mutates another document's nested settings", () => {
  const doc = { sourceFile: { processingOptions: { column_rules: [{ header: { pattern: "手机号" }, sheets: ["客户"] }], output_policy: { types: {} } } } };
  const copy = processingOptionsFor(doc);
  copy.column_rules[0].header.pattern = "姓名"; copy.column_rules[0].sheets.push("工资");
  assert.equal(doc.sourceFile.processingOptions.column_rules[0].header.pattern, "手机号");
  assert.deepEqual(doc.sourceFile.processingOptions.column_rules[0].sheets, ["客户"]);
});

test("invalid row bounds and nonfinite transformations are rejected before submission", () => {
  const settings = processingOptionsFor({});
  settings.column_rules.push({ action: "redact", entity_type: "PHONE", header: { pattern: "电话" }, header_row: 2, start_row: 2 });
  assert.throws(() => validateProcessingOptions(settings), /起始行/);
  settings.column_rules = [];
  settings.output_policy.types.MONEY = { mode: "money", multiply: "Infinity", add: "0" };
  assert.throws(() => validateProcessingOptions(settings), /金额/);
  assert.equal(outputPolicyWarning(settings), true);
});

test("my output defaults inherit into new documents while existing document policies stay isolated", () => {
  const defaults = { types: { PHONE: { mode: "partial", keep_start: 3, keep_end: 4, mask: "*" } }, redaction_mode: "placeholder" };
  const fresh = processingOptionsFor({}, defaults);
  fresh.output_policy.types.PHONE.keep_start = 0;
  assert.equal(defaults.types.PHONE.keep_start, 3);
  const existing = processingOptionsFor({ sourceFile: { processingOptions: { output_policy: { types: {} } } } }, defaults);
  assert.deepEqual(existing.output_policy.types, {});
  const recognized = processingOptionsFor({ redactionMap: { output_policy: { types: { PERSON: { mode: "blank" } } } } }, defaults);
  assert.deepEqual(recognized.output_policy.types, { PERSON: { mode: "blank" } });
});

test("saving my defaults excludes filename choices, column rules and document-specific recognition scenes", () => {
  const settings = processingOptionsFor({});
  settings.scenario = "contract";
  settings.entity_types = ["PERSON"];
  settings.output_policy = { types: { PHONE: { mode: "full", mask: "*" } }, redact_names: true };
  settings.column_rules = [{ action: "skip", header: { pattern: "备注" }, header_row: 1 }];
  const saved = outputDefaultsFor(settings, "asterisk");
  assert.deepEqual(saved, { types: { PHONE: { mode: "full", mask: "*" } }, redaction_mode: "asterisk" });
  saved.types.PHONE.mask = "#";
  assert.equal(settings.output_policy.types.PHONE.mask, "*");
});

test("stored output defaults fail closed on invalid parameters and unavailable storage", () => {
  const storage = { getItem: () => JSON.stringify({ types: { PHONE: { mode: "date_shift", days: 2 } }, redaction_mode: "placeholder" }) };
  assert.equal(readOutputDefaults(storage, "user-1"), null);
  assert.equal(readOutputDefaults({ getItem() { throw new Error("storage disabled"); } }, "user-1"), null);
  assert.equal(readOutputDefaults({ getItem: () => "[]" }, "user-1"), null);
  assert.deepEqual(readOutputDefaults({ getItem: () => '{"types":{"PHONE":{"mode":"blank"}},"redaction_mode":"black_box"}' }, "user-1"),
    { types: { PHONE: { mode: "blank" } }, redaction_mode: "black_box" });
});

test("a scenario selects its exact built-in fields and custom keeps a separate selection", () => {
  const original = processingOptionsFor({});
  const contract = scenarioSelection(original, "contract", ["EMAIL"]);
  assert.ok(contract.entity_types.includes("PERSON"));
  assert.ok(contract.entity_types.includes("SOCIAL_CREDIT_CODE"));
  assert.equal(original.scenario, "custom");
  contract.entity_types.length = 0;
  assert.ok(scenarioSelection(original, "contract", []).entity_types.length > 0);
  const selected = ["PHONE", "EMAIL"];
  const custom = scenarioSelection(original, "custom", selected);
  custom.entity_types.push("PERSON");
  assert.deepEqual(selected, ["PHONE", "EMAIL"]);
  assert.throws(() => scenarioSelection(original, "unknown", []), /场景/);
});

test("item-level output overrides take precedence over type-level rules and compute instant replacements", async () => {
  const { applyOutputPolicyToItems, formatOutputRuleSummary } = await import("./processing-options.js");
  const items = [
    { id: "PHONE_0001", original_text: "13800138000", redacted_text: "{{电话_0001}}", entity_type: "PHONE", start: 0, end: 11 },
    { id: "PHONE_0002", original_text: "13900139000", redacted_text: "{{电话_0002}}", entity_type: "PHONE", start: 12, end: 23 },
  ];
  const policy = {
    types: { PHONE: { mode: "full", mask: "*" } },
    items: { "{{电话_0001}}": { mode: "partial", keep_start: 3, keep_end: 4, mask: "*" } },
    redact_names: false,
  };
  const updated = applyOutputPolicyToItems(items, policy);
  assert.equal(updated[0].rendered_text, "138****8000");
  assert.equal(updated[1].rendered_text, "***********");
  assert.equal(formatOutputRuleSummary(policy.items["{{电话_0001}}"]), "首3尾4");
});

test("per-document redaction selections stay isolated and fall back to defaults without leaking across files", async () => {
  const { resolveDocumentSelection, withDocumentSelectionOptions } = await import("./processing-options.js");
  const fallbacks = {
    entityTypes: ["PERSON", "PHONE"],
    extraRuleIds: ["rule-a"],
    sealRegionEnabled: true,
    signatureRegionEnabled: false,
    qrcodeRegionEnabled: true,
    logoRegionEnabled: false,
  };
  const docA = {
    sourceFile: {
      processingOptions: withDocumentSelectionOptions(processingOptionsFor({}), {
        entityTypes: ["PERSON", "PHONE", "EMAIL", "BANK_ACCOUNT"],
        extraRuleIds: ["rule-a", "rule-b"],
        sealRegionEnabled: true,
        signatureRegionEnabled: true,
        qrcodeRegionEnabled: true,
        logoRegionEnabled: true,
      }),
    },
  };
  const docB = { sourceFile: { name: "other.docx" } };
  const selA = resolveDocumentSelection(docA, fallbacks);
  const selB = resolveDocumentSelection(docB, fallbacks);
  assert.deepEqual(selA.entityTypes, ["PERSON", "PHONE", "EMAIL", "BANK_ACCOUNT"]);
  assert.equal(selA.signatureRegionEnabled, true);
  assert.deepEqual(selB.entityTypes, ["PERSON", "PHONE"]);
  assert.deepEqual(selB.extraRuleIds, ["rule-a"]);
  assert.equal(selB.signatureRegionEnabled, false);
  assert.equal(selB.logoRegionEnabled, false);
});
