import assert from "node:assert/strict";
import test from "node:test";
import {
  DEFAULT_LIST_PAGE_SIZE,
  applyBulkEntries,
  countListStats,
  diagnoseDraftRows,
  disableConflictingEntries,
  expandDraftRowsToEntries,
  filterRedactionList,
  mergeSavedEntries,
  paginateRedactionList,
  togglePageSelection,
} from "./redaction-list-model.js";

const SAMPLE_ITEMS = Array.from({ length: 23 }, (_, idx) => ({
  id: `item-${idx + 1}`,
  value: idx % 2 === 0 ? `海鸥计划_${idx + 1}` : `公开法规_${idx + 1}`,
  entity_type: idx % 3 === 0 ? "PROJECT_NAME" : "PERSON",
  field_name: idx % 3 === 0 ? "项目名称" : "人名",
  enabled: idx % 4 !== 0,
  note: idx === 2 ? "重点保密代号" : "",
}));

test("countListStats counts total, enabled, and disabled entries accurately", () => {
  const stats = countListStats(SAMPLE_ITEMS);
  assert.equal(stats.total, 23);
  assert.equal(stats.disabled, 6);
  assert.equal(stats.enabled, 17);
});

test("filterRedactionList supports keyword search, status filter, and entityType filter", () => {
  assert.equal(filterRedactionList(SAMPLE_ITEMS).length, 23);
  assert.equal(filterRedactionList(SAMPLE_ITEMS, { status: "enabled" }).length, 17);
  assert.equal(filterRedactionList(SAMPLE_ITEMS, { status: "disabled" }).length, 6);
  assert.equal(filterRedactionList(SAMPLE_ITEMS, { entityType: "PROJECT_NAME" }).length, 8);
  assert.equal(filterRedactionList(SAMPLE_ITEMS, { entityType: ["PROJECT_NAME"] }).length, 8);
  assert.equal(filterRedactionList(SAMPLE_ITEMS, { entityType: ["PROJECT_NAME", "PERSON"] }).length, 23);
  assert.equal(filterRedactionList(SAMPLE_ITEMS, { entityType: [] }).length, 23);
  assert.equal(filterRedactionList(SAMPLE_ITEMS, { query: "重点保密" }).length, 1);
  assert.equal(
    filterRedactionList(SAMPLE_ITEMS, { query: "海鸥计划", status: "enabled", entityType: "PROJECT_NAME" }).length,
    2,
  );
});

test("paginateRedactionList slices pages and clamps out-of-range page numbers", () => {
  assert.equal(DEFAULT_LIST_PAGE_SIZE, 10);
  const p1 = paginateRedactionList(SAMPLE_ITEMS, 1, 10);
  assert.equal(p1.currentPage, 1);
  assert.equal(p1.pageCount, 3);
  assert.equal(p1.items.length, 10);

  const p3 = paginateRedactionList(SAMPLE_ITEMS, 99, 10);
  assert.equal(p3.currentPage, 3);
  assert.equal(p3.items.length, 3);
});

test("togglePageSelection selects all items on current page, then unselects them on second toggle", () => {
  const pageItems = SAMPLE_ITEMS.slice(0, 5);
  const first = togglePageSelection(new Set(["other-id"]), pageItems);
  assert.equal(first.size, 6);
  assert.equal(first.has("other-id"), true);
  assert.equal(first.has("item-1"), true);

  const second = togglePageSelection(first, pageItems);
  assert.equal(second.size, 1);
  assert.equal(second.has("other-id"), true);
  assert.equal(second.has("item-1"), false);
});

test("expandDraftRowsToEntries expands multi-row and comma-separated values with per-row entity_type and note", () => {
  const rows = [
    { id: "r1", value: "张三，李四", entityType: "PERSON", note: "核心证人" },
    { id: "r2", value: "海鸥九号", entityType: "PROJECT_NAME", note: "保密项目" },
    { id: "r3", value: "  ", entityType: "ORGANIZATION", note: "空行忽略" },
  ];
  const entries = expandDraftRowsToEntries(rows, "PERSON");
  assert.deepEqual(entries, [
    { value: "张三", entity_type: "PERSON", note: "核心证人" },
    { value: "李四", entity_type: "PERSON", note: "核心证人" },
    { value: "海鸥九号", entity_type: "PROJECT_NAME", note: "保密项目" },
  ]);
});

test("mergeSavedEntries, disableConflictingEntries, and applyBulkEntries update state in memory without extra fetches", () => {
  const initial = [
    { id: "1", value: "旧词A", enabled: true },
    { id: "2", value: "旧词B", enabled: true },
  ];
  const merged = mergeSavedEntries(initial, [{ id: "3", value: "新词C", enabled: true }]);
  assert.deepEqual(merged.map((x) => x.id), ["3", "1", "2"]);

  const conflictUpdated = disableConflictingEntries(merged, [{ id: "b1", value: "旧词A" }]);
  assert.equal(conflictUpdated.find((x) => x.id === "1").enabled, false);
  assert.equal(conflictUpdated.find((x) => x.id === "2").enabled, true);

  const afterDisable = applyBulkEntries(conflictUpdated, ["2"], "disable");
  assert.equal(afterDisable.find((x) => x.id === "2").enabled, false);

  const afterDelete = applyBulkEntries(afterDisable, ["1", "3"], "delete");
  assert.deepEqual(afterDelete.map((x) => x.id), ["2"]);
});

test("diagnoseDraftRows checks per-row value + entity_type conflicts, cross-type warnings, and batch duplicates", () => {
  const blacklist = [
    { id: "bl-1", value: "刘子旗", entity_type: "PERSON", enabled: true },
    { id: "bl-2", value: "侯未未", entity_type: "PERSON", enabled: true },
  ];
  const whitelist = [
    { id: "wl-1", value: "已有公开词", entity_type: "ORGANIZATION", enabled: true },
  ];
  const labels = {
    PERSON: "人名",
    ORGANIZATION: "组织机构名称",
    ORGANIZATION_ABBR: "组织机构简称",
  };
  const rows = [
    // Row 1: same value + same entity_type as blacklist -> hard conflict (blocking)
    { id: "r1", value: "刘子旗", entityType: "PERSON", note: "" },
    // Row 2: same value + different entity_type as blacklist -> cross-type warning (blocking until confirmed)
    { id: "r2", value: "侯未未", entityType: "ORGANIZATION_ABBR", note: "", allowCrossType: false },
    // Row 3: same value + different entity_type, confirmed coexistence -> ok (non-blocking)
    { id: "r3", value: "刘子旗", entityType: "ORGANIZATION_ABBR", note: "", allowCrossType: true },
    // Row 4: duplicate of Row 1 in the same batch -> batch-duplicate (blocking)
    { id: "r4", value: "刘子旗", entityType: "PERSON", note: "" },
    // Row 5: already in current whitelist with same type -> info (non-blocking)
    { id: "r5", value: "已有公开词", entityType: "ORGANIZATION", note: "" },
  ];
  const diag = diagnoseDraftRows(rows, {
    currentList: whitelist,
    oppositeList: blacklist,
    defaultEntityType: "ORGANIZATION",
    oppositeDefaultType: "PERSON",
    getTypeLabel: (t) => labels[t] || t,
  });

  assert.equal(diag[0].issues[0].kind, "opposite-same-type");
  assert.equal(diag[0].hasBlocking, true);

  assert.equal(diag[1].issues[0].kind, "opposite-diff-type");
  assert.equal(diag[1].issues[0].oppositeTypeLabel, "人名");
  assert.equal(diag[1].hasBlocking, true);

  assert.equal(diag[2].issues[0].kind, "opposite-diff-type-confirmed");
  assert.equal(diag[2].hasBlocking, false);

  assert.equal(diag[3].issues[0].kind, "batch-duplicate");
  assert.equal(diag[3].issues[0].prevRowIndex, 1);
  assert.equal(diag[3].hasBlocking, true);

  assert.equal(diag[4].issues[0].kind, "same-list-same-type");
  assert.equal(diag[4].hasBlocking, false);
});

