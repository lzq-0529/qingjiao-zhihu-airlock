export function fileQueueStatus(doc, recognizingIds, docJobs = null) {
  if (doc?.uploading) return { kind: "upload", label: "上传中" };
  const jobStatus = doc?.id ? docJobs?.[doc.id]?.status : "";
  if (jobStatus === "paused") return { kind: "paused", label: "已暂停" };
  if (recognizingIds?.has(doc?.id)) return { kind: "redact", label: "脱敏中" };
  if (doc?.sourceFile?.scratch && isRestoredLike(doc)) {
    if (doc.redactedText && doc.redactedText !== doc.sourceText) return { kind: "done", label: "已还原" };
    return { kind: "wait", label: "试还原" };
  }
  if (isRestoredLike(doc)) return { kind: "done", label: "已还原" };
  // Recognised fields take effect without a confirmation step; page regions such as seals are
  // suggestions until the user applies them.
  const openRegions = (doc?.redactionMap?.regions || []).filter((region) => !region?.confirmed).length;
  if (doc?.redactionMap && openRegions) return { kind: "review", label: `${openRegions} 条建议` };
  if (doc?.redactionMap) return { kind: "done", label: "已脱敏" };
  if (doc?.recognitionError) return { kind: "error", label: "脱敏失败", title: `脱敏失败：${doc.recognitionError}` };
  return { kind: "wait", label: "未脱敏" };
}

export function summarizeQueue(docs, recognizingIds, docJobs = null) {
  let uploading = 0;
  let recognizing = 0;
  let paused = 0;
  let review = 0;
  let done = 0;
  let failed = 0;
  let pending = 0;
  for (const doc of docs || []) {
    const status = fileQueueStatus(doc, recognizingIds, docJobs);
    if (status.kind === "upload") uploading += 1;
    else if (status.kind === "paused") paused += 1;
    else if (status.kind === "redact") recognizing += 1;
    else if (status.kind === "review") review += 1;
    else if (status.kind === "done") done += 1;
    else if (status.kind === "error") failed += 1;
    else pending += 1;
  }
  return { uploading, recognizing, paused, review, done, failed, pending };
}

export function isChatOnlyUpload(doc) {
  return doc?.origin === "chat" && !doc?.redactionMap;
}

function isRestoredLike(doc) {
  return doc?.sourceFile?.type === "restore-preview" || doc?.kind === "restored";
}
