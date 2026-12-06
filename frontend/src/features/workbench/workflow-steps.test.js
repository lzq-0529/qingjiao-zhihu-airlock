import assert from "node:assert/strict";
import test from "node:test";
import { workflowSteps } from "./workflow-steps.js";

const states = (input) => workflowSteps(input).map((step) => step.state);

test("an empty workbench has nothing done and upload as the current step", () => {
  assert.deepEqual(states({}), ["current", "pending", "pending", "pending"]);
});

test("uploading shows the upload step as busy", () => {
  assert.deepEqual(states({ hasSource: true, uploading: true }), ["busy", "pending", "pending", "pending"]);
});

test("recognition in progress marks step two busy", () => {
  assert.deepEqual(states({ hasSource: true, recognizing: true }), ["done", "busy", "pending", "pending"]);
});

test("after recognition the check step is current", () => {
  assert.deepEqual(states({ hasSource: true, hasMap: true }), ["done", "done", "current", "pending"]);
});

test("a passed check moves on to export", () => {
  assert.deepEqual(
    states({ hasSource: true, hasMap: true, checked: true }),
    ["done", "done", "done", "current"]
  );
});

test("exporting runs the check, so both steps are done", () => {
  assert.deepEqual(
    states({ hasSource: true, hasMap: true, exported: true }),
    ["done", "done", "done", "done"]
  );
});

test("re-recognising a file that already has a map is not shown as busy", () => {
  assert.deepEqual(
    states({ hasSource: true, hasMap: true, recognizing: true }),
    ["done", "done", "current", "pending"]
  );
});

test("labels stay in workflow order", () => {
  assert.deepEqual(workflowSteps({}).map((step) => step.label), ["上传", "识别", "检查", "导出"]);
});

test("the check step shows how many suggestions are still open", () => {
  const steps = workflowSteps({ hasSource: true, hasMap: true, openCount: 2 });
  assert.deepEqual(steps.map((step) => step.badge), [0, 0, 2, 0]);
});

test("no badge before recognition or once the check has passed", () => {
  assert.equal(workflowSteps({ hasSource: true, openCount: 2 })[2].badge, 0);
  assert.equal(workflowSteps({ hasSource: true, hasMap: true, checked: true, openCount: 2 })[2].badge, 0);
});
