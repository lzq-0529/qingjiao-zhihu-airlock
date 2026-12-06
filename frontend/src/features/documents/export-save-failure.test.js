import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createWebSaveJournal } from "./web-save-journal.js";
import { createSerialRunner } from "./serial-save.js";

const source = readFileSync(new URL("../../pages/redact-workbench.jsx", import.meta.url), "utf8");
const slice = (start, end) => source.slice(source.indexOf(start), source.indexOf(end, source.indexOf(start)));
const handlers = [
  slice("  function persistWorkspace(", "  useEffect("),
  slice("  async function flushExportSaves(", "  async function previewExportNames("),
  slice("  function downloadRestoredPlan(", "  // Before anything leaves"),
  slice("  async function downloadRestoredDocx(", "  function changeExcelZoom("),
].join("\n");

function harness(write) {
  const downloads = [], logs = [], warnings = [];
  const doc = { id: "b", name: "B.docx", sourceVersion: "original", redactionMap: { review_revision: 1 } };
  let accountAction;
  const remote = new Map();
  const saveJournal = createWebSaveJournal({ userId: "test-user", cache: {
    async put() {}, async remove() {}, async pending() { return false; },
  }, async put(path, body) {
    if (path.endsWith("/pending-save")) { remote.set(body.token, body.workspace); return { ok: true }; }
    return write(path, { workspace: remote.get(body.pending_token) });
  } });
  const deps = {
    saveJournal,
    activeDoc: doc, persistRunner: createSerialRunner(), invalidateDocumentList() {}, persistableWorkspace: (d) => d,
    persistLatestRef: { current: {} }, persistTimersRef: { current: {} }, pendingUploadsRef: { current: {} },
    failedSaveIdsRef: { current: new Set() }, lastSaveErrorRef: { current: {} }, setSaveFailures() {},
    window: { clearTimeout() {}, setTimeout() {} }, putJson: write, toast: (entry) => warnings.push(entry),
    requireAccount: (_type, run) => { accountAction = run(); }, setProcessing() {}, addLog: (entry) => logs.push(entry),
    downloadEndpoint: (url) => downloads.push(url), downloadBase64: (file) => downloads.push(file),
    restoredDownload: { endpoint: "/restored/b", name: "B.docx" },
  };
  const api = new Function(...Object.keys(deps), handlers + ";return {persistWorkspace,flushExportSaves,downloadRestoredPlan};")(...Object.values(deps));
  return { ...api, doc, deps, downloads, warnings, logs, wait: () => accountAction };
}

test("failed Web autosave blocks redacted and all restored selections until B's retry succeeds", async () => {
  let fail = true;
  const h = harness(async (_path, { workspace }) => { if (fail) throw new Error("offline"); return workspace; });
  h.persistWorkspace(h.doc, { immediate: true });
  await h.deps.persistRunner.idle("b");
  assert.match(h.warnings[0].message, /B.docx.*offline/);
  await assert.rejects(h.flushExportSaves(["a", "b"]), /B.docx.*尚未保存/);
  await h.flushExportSaves(["a"]);
  for (const plan of [{ type: "current" }, { type: "single", row: { id: "b", download: { endpoint: "/restored/b" } } }, { type: "zip", ids: ["a", "b"] }]) {
    h.downloadRestoredPlan(plan);
    await assert.rejects(h.wait(), /尚未保存/);
  }
  assert.deepEqual(h.downloads, []);
  assert.equal(h.logs.filter((msg) => msg.includes("B.docx") && msg.includes("尚未保存")).length, 3);
  fail = false;
  h.warnings[0].onAction();
  await h.deps.persistRunner.idle("b");
  await h.flushExportSaves(["a", "b"]);
  h.downloadRestoredPlan({ type: "current" });
  await h.wait();
  assert.deepEqual(h.downloads, ["/restored/b"]);
});

test("a server with a newer review leaves the Web revision blocked until a deliberate conflict decision", async () => {
  let writes = 0;
  const h = harness(async (_path, { workspace }) => { writes++; return { ...workspace, redactionMap: { review_revision: 4 } }; });
  h.persistWorkspace(h.doc, { immediate: true });
  await h.deps.persistRunner.idle("b");
  assert.equal(h.warnings[0].actionLabel, "核对冲突");
  await assert.rejects(h.flushExportSaves(["b"]), /B.docx.*尚未保存/);
  assert.equal(writes, 1);
});
