// The four-step progress strip in the workbench header: 上传 → 识别 → 检查 → 导出.
//
// Each step is "done" when its own condition holds. The first step that is not done is the
// current one (shown as "busy" while that step is actually running); everything after it is
// pending. 检查 is done once the pre-export check has passed for the current results, which
// exporting also runs.

export const WORKFLOW_LABELS = ["上传", "识别", "检查", "导出"];

export function workflowSteps({
  hasSource = false,
  uploading = false,
  hasMap = false,
  recognizing = false,
  checked = false,
  exported = false,
  openCount = 0,
} = {}) {
  const d0 = Boolean((hasSource && !uploading) || hasMap || checked || exported);
  const d1 = Boolean(hasMap || checked || exported);
  const d2 = Boolean(d1 && (checked || exported));
  const d3 = Boolean(d2 && exported);
  const done = [d0, d1, d2, d3];
  const busy = [uploading && !d0, recognizing && !d1, false, false];
  const currentIndex = done.findIndex((flag) => !flag);
  return WORKFLOW_LABELS.map((label, index) => {
    let state = "pending";
    if (done[index]) state = "done";
    else if (index === currentIndex) state = busy[index] ? "busy" : "current";
    else if (busy[index]) state = "busy";
    // The check step carries the number of suggestions still waiting for a decision.
    const badge = index === 2 && state !== "done" && hasMap && openCount > 0 ? openCount : 0;
    return { label, state, badge };
  });
}
