import test from "node:test";
import assert from "node:assert/strict";
import {
  bestRestoreParent,
  buildAppliedRestoreMap,
  defaultRestoreSource,
  describeIncompleteRestore,
  restorableMap,
  restoreDraftFields,
  isCompleteRestorePayload,
  isRestoredDoc,
  isScratchRestore,
  locateHighlightRanges,
  resolveRestoreSource,
  restoredDownloadFor,
  restoreMapForOpenDoc,
  restoreTextWithMap,
  reuseSessionRestorePdfs,
  showRestoredContent,
} from "./restore-preview.js";

const mapped = (id, tokens, extra = {}) => ({
  id,
  name: `${id}.pdf`,
  redactionMap: { items: tokens.map((token) => ({ redacted_text: token, original_text: "x" })), ...extra },
});

test("project restoration keeps identical tokens in their own project", () => {
  const token = "{{人名_0001}}";
  const own = { ...mapped("own", [token]), project_id: "case-a" };
  const foreign = { ...mapped("foreign", [token, "{{机构_0001}}"]), project_id: "case-b" };
  const ungrouped = mapped("ungrouped", [token]);
  assert.equal(defaultRestoreSource(own, [own, foreign, ungrouped], "foreign_脱敏.pdf").doc.id, "own");
  assert.equal(defaultRestoreSource({ isDraft: true, project_id: "empty" }, [own, foreign]), null);
  assert.equal(defaultRestoreSource(null, [own, foreign, ungrouped]).doc.id, "ungrouped");
  const applied = { items: [{ redacted_text: token }, { redacted_text: "{{机构_0001}}" }] };
  assert.equal(bestRestoreParent(applied, [own, foreign], "own"), "own");
  assert.equal(resolveRestoreSource({ kind: "restored", parent_id: "foreign", project_id: "case-a" }, [foreign]), null);
});

test("a mixed policy marked irreversible cannot be offered for full restoration", () => {
  const mixed = mapped("mixed", ["{{人名_0001}}"], { redaction_mode: "placeholder", restorable: false });
  assert.equal(restoreMapForOpenDoc(mixed), null);
  assert.equal(restorableMap(mixed), null);
  assert.equal(defaultRestoreSource(mixed, [mixed]), null);
});

test("restoring needs no chosen map: the open document, else the newest restorable one", () => {
  const older = mapped("older", ["{{人名_0001}}"]);
  const newer = mapped("newer", ["{{人名_0002}}"]);
  const blackBox = mapped("black", ["{{人名_0003}}"], { redaction_mode: "black_box" });
  const sampleDraft = { ...mapped("draft", ["{{人名_0009}}"]), isDraft: true };
  assert.equal(defaultRestoreSource(null, [older, newer, blackBox]).doc.id, "newer");
  assert.equal(defaultRestoreSource(older, [older, newer]).doc.id, "older");
  assert.equal(defaultRestoreSource(blackBox, [older, blackBox]).doc.id, "older");
  assert.equal(defaultRestoreSource(null, [blackBox]), null);
  assert.equal(defaultRestoreSource(sampleDraft, []), null);
  assert.equal(defaultRestoreSource(sampleDraft, [older]).doc.id, "older");
  assert.equal(restorableMap(blackBox), null);
  assert.ok(restorableMap(mapped("ocr", ["{{人名_0004}}"], { regions: [{ confirmed: true }] })));
  assert.equal(defaultRestoreSource(newer, [older, newer], "older_脱敏.pdf").doc.id, "older");
});

test("a restored file is filed under the document whose placeholders it used most", () => {
  const docs = [
    mapped("a", ["{{人名_0001}}", "{{机构_0001}}"]),
    mapped("b", ["{{人名_0002}}", "{{机构_0002}}", "{{地址_0002}}"]),
  ];
  const applied = { items: [{ redacted_text: "{{人名_0002}}" }, { redacted_text: "{{地址_0002}}" }, { redacted_text: "{{人名_0001}}" }] };
  assert.equal(bestRestoreParent(applied, docs, "a"), "b");
  assert.equal(bestRestoreParent({ items: [] }, docs, "a"), "a");
  assert.equal(bestRestoreParent({ items: [{ redacted_text: "{{人名_9999}}" }] }, docs, "a"), "a");
});

test("restore payload must be explicitly complete before UI accepts it", () => {
  assert.equal(isCompleteRestorePayload({ applied: true, complete: true, unmatched_count: 0 }), true);
  assert.equal(isCompleteRestorePayload({ applied: true, complete: false, unmatched_count: 0 }), false);
  assert.equal(isCompleteRestorePayload({ applied: true, complete: true, unmatched_count: 1 }), false);
  assert.equal(isCompleteRestorePayload({ applied: false, complete: true, unmatched_count: 0 }), false);
  assert.match(
    describeIncompleteRestore({ applied: false, complete: true, placeholder_count: 0, unmatched_count: 0 }, "合同.docx"),
    /「合同\.docx」中未检测到脱敏字段/
  );
  assert.match(
    describeIncompleteRestore({ applied: false, complete: false, placeholder_count: 3, unmatched_count: 2 }, "合同.docx"),
    /中有 2 处脱敏字段不在当前账号记录中/
  );
});

test("scratch restore preview remains visible while its document map is being selected", () => {
  assert.equal(showRestoredContent({ isRestorePreview: true, redactionMap: null }), true);
});

test("ordinary redact preview stays hidden until a map exists", () => {
  assert.equal(showRestoredContent({ isRestorePreview: false, redactionMap: null }), false);
  assert.equal(showRestoredContent({ isRestorePreview: false, redactionMap: { items: [] } }), true);
});

test("same-session excel restore reuses already rendered PDFs", () => {
  const reused = reuseSessionRestorePdfs(
    {
      docxName: "合同_脱敏.xlsx",
      docxBase64: "redacted-bytes",
      redactionMap: { source_file: "合同.xlsx" },
    },
    {
      name: "合同.xlsx",
      redactedName: "合同_脱敏.xlsx",
      redactedBase64: "redacted-bytes",
      previewPdf: "original-pdf",
      redactedPreviewPdf: "redacted-pdf",
    }
  );
  assert.deepEqual(reused, {
    previewPdf: "redacted-pdf",
    redactedPreviewPdf: "original-pdf",
  });
});

test("repeated restored names keep later occurrences on later items", () => {
  const text = "中信信托先出现，后面又是中信信托。";
  const items = [
    { id: "first", original_text: "中信信托", redacted_text: "【机构4】", start: 0, end: 4 },
    { id: "second", original_text: "中信信托", redacted_text: "【机构4】", start: 11, end: 15 },
  ];
  const ranges = locateHighlightRanges(text, items, "original_text");
  assert.deepEqual(
    ranges.map((range) => range.item.id),
    ["first", "second"]
  );
});

test("restore highlights follow original text, not redacted offsets", () => {
  const text = "联系人宋晓东，机构中铁十六局集团有限公司。";
  const items = [
    { id: "p1", original_text: "宋晓东", redacted_text: "【人名1】", start: 3, end: 8 },
    { id: "o1", original_text: "中铁十六局集团有限公司", redacted_text: "【机构2】", start: 11, end: 16 },
  ];
  const ranges = locateHighlightRanges(text, items, "original_text");
  assert.deepEqual(
    ranges.map((range) => text.slice(range.start, range.end)),
    ["宋晓东", "中铁十六局集团有限公司"]
  );
});

test("longer restored names win over shorter overlapping leftovers", () => {
  const text = "平安信托有限责任公司";
  const items = [
    { id: "short", original_text: "平安信托", redacted_text: "【机构1】", start: 0, end: 5 },
    { id: "long", original_text: "平安信托有限责任公司", redacted_text: "【机构2】", start: 6, end: 11 },
  ];
  const ranges = locateHighlightRanges(text, items, "original_text");
  assert.equal(ranges.length, 1);
  assert.equal(ranges[0].item.id, "long");
  assert.equal(text.slice(ranges[0].start, ranges[0].end), "平安信托有限责任公司");
});

test("restore uses only the open redacted document map", () => {
  const map = { items: [{ id: "1", original_text: "乙公司", redacted_text: "【机构1】" }] };
  assert.equal(restoreMapForOpenDoc(null), null);
  assert.equal(restoreMapForOpenDoc({ redactionMap: { items: [] } }), null);
  assert.equal(restoreMapForOpenDoc({ kind: "restored", redactionMap: map }), null);
  assert.equal(restoreMapForOpenDoc({ sourceFile: { type: "restore-preview" }, redactionMap: map }), null);
  assert.equal(restoreMapForOpenDoc({ name: "销售合同.docx", redactionMap: map }), map);
});

test("scratch restore docs stay editable until a mapping is applied", () => {
  assert.equal(isScratchRestore({ kind: "restored", sourceFile: { type: "restore-preview", scratch: true } }), true);
  assert.equal(isScratchRestore({ kind: "restored", sourceFile: { type: "restore-preview" } }), false);
});

test("restore downloads only belong to completed restore documents", () => {
  assert.equal(
    restoredDownloadFor({
      kind: "redacted",
      sourceFile: { restoredName: "错误.xlsx", restoredBase64: "stale-output" },
    }),
    null
  );
  assert.equal(
    restoredDownloadFor({
      kind: "restored",
      name: "结果.xlsx",
      sourceFile: {
        type: "restore-preview",
        originalBase64: "uploaded-redacted",
        restoredName: "结果.xlsx",
        restoredBase64: "restored-output",
      },
    }).base64,
    "restored-output"
  );
  assert.equal(
    restoredDownloadFor({
      kind: "restored",
      name: "结果.xlsx",
      sourceFile: {
        type: "restore-preview",
        originalBase64: "reloaded-restored-output",
        restoredName: "结果.xlsx",
      },
    }),
    null
  );
  assert.deepEqual(
    restoredDownloadFor({
      kind: "restored",
      name: "结果.xlsx",
      sourceFile: {
        type: "restore-preview",
        originalBase64: "canonical-restored-output",
        canonicalRestored: true,
        restoredName: "结果.xlsx",
      },
    }),
    { name: "结果.xlsx", base64: "canonical-restored-output" }
  );
  assert.deepEqual(
    restoredDownloadFor({
      id: "restored-123",
      kind: "restored",
      name: "历史还原稿.xlsx",
      sourceFile: { type: "restore-preview" },
    }),
    {
      name: "历史还原稿.xlsx",
      endpoint: "/api/documents/restored-123/file",
    }
  );
  assert.equal(
    restoredDownloadFor({
      kind: "restored",
      sourceFile: { type: "restore-preview", scratch: true, originalBase64: "draft" },
    }),
    null
  );
  const completedScratch = restoredDownloadFor({
    kind: "restored",
    name: "可编辑脱敏稿.txt",
    sourceText: "联系人：{{人名_0001}}",
    redactedText: "联系人：张三",
    sourceFile: { type: "restore-preview", scratch: true, name: "可编辑脱敏稿.txt" },
  });
  assert.equal(completedScratch?.name, "可编辑脱敏稿_还原.txt");
  assert.ok(completedScratch?.base64);
});

test("buildAppliedRestoreMap creates an occurrence entry and statistics for each matched placeholder", () => {
  const map = {
    items: [
      { id: "p1", original_text: "张三", redacted_text: "{{人名_0001}}", entity_type: "PERSON", start: 0, end: 2 },
    ],
  };
  const applied = buildAppliedRestoreMap("{{人名_0001}}您好，请{{人名_0001}}确认。", map);
  assert.equal(applied.items.length, 2);
  assert.deepEqual(
    applied.items.map((item) => item.id),
    ["p1", "p1_2"]
  );
  assert.deepEqual(applied.statistics, { total: 2, PERSON: 2 });
});

test("restored docs are recognized by kind or preview type", () => {
  assert.equal(isRestoredDoc({ kind: "restored" }), true);
  assert.equal(isRestoredDoc({ sourceFile: { type: "restore-preview" } }), true);
  assert.equal(isRestoredDoc({ kind: "redacted" }), false);
});

test("does not reuse PDFs from an unrelated open file", () => {
  assert.equal(
    reuseSessionRestorePdfs(
      { docxName: "其他_脱敏.xlsx", docxBase64: "other" },
      {
        name: "合同.xlsx",
        previewPdf: "original-pdf",
        redactedPreviewPdf: "redacted-pdf",
      }
    ),
    null
  );
});

test("restore source requires the open file or its parent", () => {
  const mapped = { id: "a", name: "合同.docx", redactionMap: { items: [{ id: "1", original_text: "李四", redacted_text: "【人名1】" }] } };
  const other = { id: "b", name: "纪要.docx", redactionMap: { items: [{ id: "2", original_text: "张三", redacted_text: "【人名2】" }] } };
  const restored = { id: "c", kind: "restored", parent_id: "a", name: "问答还原.txt" };
  assert.equal(resolveRestoreSource(mapped, [mapped, other]).doc.id, "a");
  assert.equal(resolveRestoreSource(restored, [mapped, restored]).doc.id, "a");
  assert.equal(resolveRestoreSource({ id: "draft" }, [other]), null);
  assert.equal(resolveRestoreSource({ id: "draft" }, []), null);
});

test("an Office restore keeps the uploaded draft so a reload can still show it on the left", () => {
  const state = { docxName: "报告_脱敏.docx", docxBase64: "RFJBRlQ=" };
  assert.deepEqual(restoreDraftFields(state, { file_base64: "UkVTVE9SRUQ=" }), {
    redactedName: "报告_脱敏.docx",
    redactedBase64: "RFJBRlQ=",
  });
  const workbook = { sheets: [{ name: "名单" }] };
  const restoredWorkbook = { sheets: [{ name: "名单", restored: true }] };
  assert.deepEqual(
    restoreDraftFields({ docxName: "表_脱敏.xlsx", docxBase64: "WA==" }, { workbook, restored_workbook: restoredWorkbook }, { excel: true }),
    { redactedName: "表_脱敏.xlsx", redactedBase64: "WA==", workbook, redactedWorkbook: restoredWorkbook },
  );
  assert.equal(restoreDraftFields(state, {}, { pdf: true }), null);
  assert.equal(restoreDraftFields({ docxName: "稿.txt", docxBase64: "eA==" }, {}, { text: true }), null);
  assert.equal(restoreDraftFields({ docxName: "稿.docx", docxBase64: "" }, {}), null);
});

test("restoreTextWithMap restores placeholders in document order and optimism falls back to parent file", () => {
  const map = {
    items: [
      { id: "1", original_text: "张三", redacted_text: "{{人名_0001}}", start: 3, end: 5 },
      { id: "2", original_text: "青椒实验室", redacted_text: "{{机构_0001}}", start: 9, end: 14 },
    ],
  };
  assert.equal(
    restoreTextWithMap("甲方：{{人名_0001}}，乙方：{{机构_0001}}。", map),
    "甲方：张三，乙方：青椒实验室。"
  );
  assert.deepEqual(
    restoredDownloadFor({
      id: "doc_temp",
      parent_id: "parent-456",
      kind: "restored",
      name: "合同_还原.pdf",
      sourceFile: { type: "restore-preview", restoredName: "合同_还原.pdf" },
    }),
    {
      name: "合同_还原.pdf",
      endpoint: "/api/documents/parent-456/file",
    }
  );
});

