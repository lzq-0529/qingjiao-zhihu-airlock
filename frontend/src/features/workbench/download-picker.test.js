import assert from "node:assert/strict";
import test from "node:test";
import {
  defaultRedactSelection,
  defaultRestoreSelection,
  downloadPlan,
  redactDownloadRows,
  restoreDownloadRows,
} from "./download-picker.js";

const map = { items: [] };

test("redacted rows are disabled until recognised, while busy, or when unsaved and not open", () => {
  const rows = redactDownloadRows(
    [
      { id: "a", name: "甲.docx", redactionMap: map },
      { id: "b", name: "乙.pdf" },
      { id: "c", name: "丙.txt", redactionMap: map },
      { id: "doc_local", name: "草稿.txt", redactionMap: map },
      { id: "draft", name: "示例文本.txt", redactionMap: map },
      { id: "d", name: "丁.txt", redactionMap: map, uploading: true },
    ],
    { activeId: "draft", isBusy: (doc) => doc.id === "c" }
  );
  assert.deepEqual(rows.map((row) => [row.id, row.reason]), [
    ["a", ""],
    ["b", "还没有识别"],
    ["c", "识别中"],
    ["doc_local", "未保存，请先打开它"],
    ["draft", ""],
    ["d", "上传中"],
  ]);
  assert.equal(rows.find((row) => row.id === "draft").persisted, false);
});

test("the open document is picked by default when it can be downloaded", () => {
  const rows = redactDownloadRows([{ id: "a", redactionMap: map }, { id: "b" }], { activeId: "a" });
  assert.deepEqual(defaultRedactSelection(rows, "a"), ["a"]);
  assert.deepEqual(defaultRedactSelection(rows, "b"), []);
});

test("restored rows need a finished restored file", () => {
  const rows = restoreDownloadRows(
    [
      { id: "r1", name: "还原甲.docx", parent_id: "a" },
      { id: "r2", name: "还原乙.docx", parent_id: "b" },
      { id: "r3", name: "草稿", parent_id: "a" },
    ],
    { downloadOf: (doc) => (doc.id === "r3" ? null : { name: doc.name }), parentNames: { a: "甲.docx" } }
  );
  assert.deepEqual(rows.map((row) => row.disabled), [false, false, true]);
  assert.equal(rows[0].from, "甲.docx");
});

test("restore picks the open restored document, or the copies restored from the open file", () => {
  const rows = restoreDownloadRows(
    [
      { id: "r1", parent_id: "a" },
      { id: "r2", parent_id: "a" },
      { id: "r3", parent_id: "b" },
    ],
    { downloadOf: () => ({}) }
  );
  assert.deepEqual(defaultRestoreSelection(rows, { id: "r3" }), ["r3"]);
  assert.deepEqual(defaultRestoreSelection(rows, { id: "a" }), ["r1", "r2"]);
  assert.deepEqual(defaultRestoreSelection(rows, { id: "zzz" }), []);
});

test("one open document uses its own export, one other is a file, several are a ZIP", () => {
  const rows = redactDownloadRows(
    [
      { id: "a", redactionMap: map },
      { id: "b", redactionMap: map },
      { id: "draft", name: "示例文本.txt", redactionMap: map },
    ],
    { activeId: "a" }
  );
  assert.equal(downloadPlan(rows, ["a"], "a").type, "current");
  assert.equal(downloadPlan(rows, ["b"], "a").type, "single");
  assert.deepEqual(downloadPlan(rows, ["a", "b"], "a"), { type: "zip", ids: ["a", "b"] });
  assert.equal(downloadPlan(rows, [], "a").type, "error");
});

test("unsaved documents cannot be zipped with others", () => {
  const rows = redactDownloadRows(
    [{ id: "a", redactionMap: map }, { id: "draft", name: "示例文本.txt", redactionMap: map }],
    { activeId: "draft" }
  );
  const plan = downloadPlan(rows, ["a", "draft"], "draft");
  assert.equal(plan.type, "error");
  assert.match(plan.message, /示例文本/);
  assert.equal(downloadPlan(rows, ["draft"], "draft").type, "current");
});

test("filterDownloadRows and paginateDownloadRows search and paginate consistently with the sidebar list", async () => {
  const { filterDownloadRows, paginateDownloadRows } = await import("./download-picker.js");
  const rows = Array.from({ length: 12 }, (_, idx) => ({
    id: `doc-${idx + 1}`,
    name: idx === 11 ? "特殊合同_尾页.pdf" : `合同_${idx + 1}.docx`,
    from: idx === 5 ? "原件参考.docx" : "",
  }));
  const all = filterDownloadRows(rows, "");
  assert.equal(all.length, 12);
  assert.equal(all[11].originalIndex, 12);
  const page1 = paginateDownloadRows(all, 1);
  assert.equal(page1.items.length, 10);
  assert.equal(page1.totalPages, 2);
  const page2 = paginateDownloadRows(all, 2);
  assert.equal(page2.items.length, 2);
  assert.equal(page2.items[1].row.name, "特殊合同_尾页.pdf");
  const matched = filterDownloadRows(rows, "尾页");
  assert.equal(matched.length, 1);
  assert.equal(matched[0].originalIndex, 12);
  const matchedFrom = filterDownloadRows(rows, "原件参考");
  assert.equal(matchedFrom.length, 1);
  assert.equal(matchedFrom[0].originalIndex, 6);
});
