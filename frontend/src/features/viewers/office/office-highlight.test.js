import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import {
  OFFICE_HIGHLIGHT_VERSION,
  officeHighlightsMissing,
  redactedOfficeBytes,
  sourceOfficeBytes,
  usesInlineExcelHighlights,
  usesInlineExcelPreview,
  usesInlineWordHighlights,
} from "./office-highlight.js";

const oldDocument = {
  type: "docx",
  originalBase64: "original",
  previewBase64: "preview",
  redactedBase64: "redacted",
};

test("an old Office document with a map flags missing highlights while keeping layout bytes ready", () => {
  assert.equal(officeHighlightsMissing(oldDocument), true);
  assert.equal(sourceOfficeBytes(oldDocument, true), "preview");
  assert.equal(redactedOfficeBytes(oldDocument, true), "redacted");
});

test("generated highlight copies are selected on both sides", () => {
  const current = {
    ...oldDocument,
    highlightOriginalBase64: "highlight-original",
    highlightRedactedBase64: "highlight-redacted",
    highlightVersion: OFFICE_HIGHLIGHT_VERSION,
  };
  assert.equal(officeHighlightsMissing(current), false);
  assert.equal(sourceOfficeBytes(current, true), "highlight-original");
  assert.equal(redactedOfficeBytes(current, true), "highlight-redacted");
  assert.equal(sourceOfficeBytes(current, false), "preview");
  assert.equal(redactedOfficeBytes(current, false), "redacted");
});

test("a restore preview shows the uploaded redacted draft left and the restored file right", () => {
  // Restore previews store the restored file as originalBase64 and the draft as redactedBase64.
  const restore = {
    type: "restore-preview",
    originalBase64: "restored",
    restoredBase64: "restored",
    redactedBase64: "redacted-draft",
  };
  assert.equal(sourceOfficeBytes(restore, false), "redacted-draft");
  assert.equal(redactedOfficeBytes(restore, false), "restored");
  assert.equal(redactedOfficeBytes({ ...restore, restoredBase64: undefined }, false), "restored");
});

test("Office artifact refresh keeps the last rendered preview visible", () => {
  assert.equal(
    redactedOfficeBytes(
      {
        ...oldDocument,
        previewPending: true,
      },
      false
    ),
    "redacted"
  );
});

test("unversioned legacy highlights are regenerated for the current palette", () => {
  assert.equal(officeHighlightsMissing({
    ...oldDocument,
    highlightOriginalBase64: "legacy-original",
    highlightRedactedBase64: "legacy-redacted",
  }), true);
});

test("Excel originals and highlights use the white browser grid when workbook data is available", () => {
  const sourceFile = {
    type: "xlsx",
    name: "额度表.xlsx",
    workbook: { sheets: [{ name: "Sheet1", rows: [] }] },
  };
  assert.equal(usesInlineExcelPreview(sourceFile), true);
  assert.equal(usesInlineExcelHighlights(sourceFile, true), true);
  assert.equal(usesInlineExcelHighlights(sourceFile, false), false);
  assert.equal(usesInlineExcelPreview({ ...sourceFile, workbook: null }), false);
  assert.equal(usesInlineExcelHighlights({ ...sourceFile, workbook: null }, true), false);
});

test("Word documents use the Office layout preview rather than the plain-text page view", () => {
  const sourceFile = { type: "docx", name: "合同.docx" };
  assert.equal(usesInlineWordHighlights(sourceFile, true, "甲方：张三"), false);
  assert.equal(usesInlineWordHighlights(sourceFile, false, "甲方：张三"), false);
});

test("common field types use distinct pastel backgrounds", () => {
  const css = readFileSync(new URL("../../../styles.css", import.meta.url), "utf8");
  const expected = {
    seal: "#fee2e2",
    person: "#fff3bf",
    organization: "#ddebff",
    phone: "#d1fae5",
    email: "#ffddd2",
    id_card: "#ffe0ec",
    bank_account: "#dcf7f7",
    social_credit_code: "#ffedd5",
    lawyer_license_number: "#fce7f3",
    policy_document_number: "#eadff7",
    organization_abbr: "#e0e7ff",
    project_name: "#d5f3fc",
    location: "#ccfbf1",
    date: "#ede9fe",
    time: "#dff9f2",
    money: "#fef08a",
    case_number: "#f3e8ff",
    stock_code: "#dbeafe",
    policy_document: "#fef3c7",
    job_title: "#fae8ff",
    file_name: "#ecfccb",
    legal_regulation: "#fde6d8",
    other_number: "#e0f2fe",
    license_plate: "#dcfce7",
    postal_code: "#f5ebe0",
    ip: "#e5e7ff",
    mac: "#e1f0fb",
    url: "#f0e6ff",
  };
  for (const [type, color] of Object.entries(expected)) {
    assert.match(css, new RegExp(`\\.token-${type}[\\s,][^{]*\\{[^}]*--token-bg:\\s*${color}`, "s"));
  }
  assert.equal(new Set(Object.values(expected)).size, Object.keys(expected).length);
});
