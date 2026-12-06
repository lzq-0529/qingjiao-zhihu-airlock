import assert from "node:assert/strict";
import test from "node:test";
import {
  fileAddressHint,
  filterSidebarDocs,
  groupSidebarEntries,
  sidebarFolder,
  sidebarSearchDirectory,
  sortSidebarDocsNewestFirst,
} from "./sidebar-file-list-model.js";

const SAMPLE_DOCS = Array.from({ length: 19 }, (_, idx) => ({
  id: `doc-${idx + 1}`,
  name: idx % 2 === 0 ? `股权转让协议_${idx + 1}.docx` : `财务尽调报告_${idx + 1}.pdf`,
  parent_id: idx === 3 ? "parent-99" : null,
  sourceFile: {
    name: `source_${idx + 1}`,
    restoredName: idx === 5 ? "特殊还原稿_A.docx" : "",
  },
}));

test("filterSidebarDocs filters by file name, restoredName, or parent document name while preserving original 1-based index", () => {
  const all = filterSidebarDocs(SAMPLE_DOCS, "");
  assert.equal(all.length, 19);
  assert.equal(all[0].originalIndex, 1);
  assert.equal(all[18].originalIndex, 19);

  const byKeyword = filterSidebarDocs(SAMPLE_DOCS, "尽调报告");
  assert.equal(byKeyword.length, 9);
  assert.equal(byKeyword[0].doc.id, "doc-2");
  assert.equal(byKeyword[0].originalIndex, 2);

  const byRestored = filterSidebarDocs(SAMPLE_DOCS, "特殊还原稿_a");
  assert.equal(byRestored.length, 1);
  assert.equal(byRestored[0].doc.id, "doc-6");
  assert.equal(byRestored[0].originalIndex, 6);

  const byParent = filterSidebarDocs(SAMPLE_DOCS, "母本合同", { "parent-99": "核心母本合同.docx" });
  assert.equal(byParent.length, 1);
  assert.equal(byParent[0].doc.id, "doc-4");
  assert.equal(byParent[0].originalIndex, 4);
});

test("browser folders and individual uploads retain all 47 files and their original indices", () => {
  const folders = [
    { directory: "课件/阅读", count: 8 },
    { directory: "课件/写作", count: 24 },
    { directory: "", count: 15 },
  ];
  const docs = folders.flatMap(({ directory, count }) => Array.from({ length: count }, (_, index) => {
    const name = `文件_${index + 1}.docx`;
    return {
      name,
      sourceFile: directory ? { relativePath: `${directory}/${name}` } : { name },
    };
  }));
  const groups = groupSidebarEntries(filterSidebarDocs(docs));
  const folderGroups = groups.filter((group) => !group.standalone);
  const standaloneGroups = groups.filter((group) => group.standalone);
  assert.deepEqual(folderGroups.map((group) => group.label), ["课件/阅读", "课件/写作"]);
  assert.deepEqual(folderGroups.map((group) => group.items.length), [8, 24]);
  assert.equal(standaloneGroups.length, 15);
  assert.equal(standaloneGroups.at(-1).items[0].originalIndex, 47);
});

test("search results identify same-named files by their recorded directories", () => {
  const native = { name: "法律.docx", sourceFile: { localSource: { directory: "D:\\PTE\\homework" } } };
  const relative = { name: "法律.docx", sourceFile: { relativePath: "PTE/学习/法律.docx" } };
  const unknown = { name: "法律.docx" };
  const all = [native, relative, unknown];
  const matches = filterSidebarDocs(all, "法律");
  assert.deepEqual(matches.map(({ doc }) => sidebarSearchDirectory(doc)), ["D:\\PTE\\homework", "PTE/学习", ""]);
  assert.deepEqual(filterSidebarDocs(all, "homework").map(({ doc }) => doc), [native]);
});

test("fileAddressHint never invents a source path from the app storage root", () => {
  const hint = fileAddressHint(
    { id: "real-id-1", name: "测试_还原.docx", parent_id: "p1", sourceFile: { restoredName: "测试_还原.docx" } },
    { p1: "原合同.docx" },
    "~/Desktop/uploads",
  );
  assert.equal(hint, "测试_还原.docx · 来自 原合同.docx");
});

test("native folder identity distinguishes same-named roots and keeps nested directories", () => {
  const doc = (id, root, relative) => ({ id, name: relative.split("/").pop(), sourceFile: { localSource: { root_path: root, root_label: "合同", directory: `${root}/客户`, relative_path: relative } } });
  const first = doc("a", "/Users/a/合同", "客户/a.docx");
  const second = doc("b", "/Users/b/合同", "客户/b.docx");
  const third = doc("c", "/Users/a/合同", "客户/c.docx");
  const groups = groupSidebarEntries(filterSidebarDocs([first, second, third]));
  assert.equal(groups.length, 2);
  assert.equal(groups[0].label, "合同 / 客户");
  assert.deepEqual(groups[0].items.map(({ doc }) => doc.id), ["a", "c"]);
  assert.equal(filterSidebarDocs([first], "客户").length, 1);
});

test("browser relative folders are labeled without pretending to be local absolute paths", () => {
  const doc = { name: "a.txt", sourceFile: { relativePath: "uploads/nested/a.txt" } };
  assert.deepEqual(sidebarFolder(doc), {
    key: "relative:uploads/nested",
    label: "uploads/nested",
    path: "",
    fullPath: "uploads/nested",
    local: false,
    standalone: false,
  });
  assert.equal(fileAddressHint(doc), "a.txt\nuploads/nested/a.txt");
  assert.equal(sidebarFolder({ name: "old.txt" }).key, "other");
  assert.equal(sidebarFolder({ name: "old.txt" }).standalone, true);
});

test("converted preview names never replace the actual original source address", () => {
  const doc = { name: "legacy.doc", sourceFile: { name: "legacy.docx", localSource: { root_path: "/qa/contracts", directory: "/qa/contracts/nested", relative_path: "nested/legacy.doc" } } };
  assert.equal(fileAddressHint(doc), "legacy.doc\n/qa/contracts/nested/legacy.doc");
});

test("single native files stay standalone, folder paths include subdirs for copying, and docs sort newest upload first", () => {
  const folderDoc = {
    id: "f1",
    name: "阅读速记.xlsx",
    created_at: "2026-11-24T10:00:00Z",
    sourceFile: {
      localSource: {
        root_path: "D:\\PTE",
        root_label: "PTE",
        relative_path: "学习/阅读/阅读速记.xlsx",
        is_folder: true,
      },
    },
  };
  const singleDoc = {
    id: "s1",
    name: "进度.xlsx",
    created_at: "2026-11-25T12:00:00Z",
    sourceFile: {
      localSource: {
        root_path: "D:\\PTE",
        root_label: "PTE",
        directory: "D:\\PTE",
        relative_path: "进度.xlsx",
        is_folder: false,
      },
    },
  };
  const ordered = sortSidebarDocsNewestFirst([folderDoc, singleDoc]);
  assert.deepEqual(ordered.map((d) => d.id), ["s1", "f1"]);

  const groups = groupSidebarEntries(filterSidebarDocs(ordered));
  assert.equal(groups.length, 2);
  assert.equal(groups[0].standalone, true);
  assert.equal(groups[0].items[0].doc.id, "s1");
  assert.equal(groups[1].standalone, false);
  assert.equal(groups[1].label, "PTE / 学习/阅读");
  assert.equal(groups[1].fullPath, "D:\\PTE\\学习\\阅读");
});
