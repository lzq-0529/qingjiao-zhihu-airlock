// "脱敏下载" / "还原下载": which documents can be picked, which are picked by default, and how
// the picked set is downloaded (one file directly, several as a ZIP).

const PERSISTED = (id) => Boolean(id) && id !== "draft" && !String(id).startsWith("doc_") && !String(id).startsWith("uploading_");

/**
 * Redacted documents. A document is downloadable once it has been recognised and is not busy.
 * Unsaved documents (the sample, local drafts) can only be exported while they are open.
 */
export function redactDownloadRows(docs, { activeId = "", isBusy = () => false, statusOf = () => null } = {}) {
  return docs.map((doc) => {
    const status = statusOf(doc);
    let reason = "";
    if (doc.uploading) reason = "上传中";
    else if (isBusy(doc)) reason = "识别中";
    else if (!doc.redactionMap) reason = "还没有识别";
    else if (!PERSISTED(doc.id) && doc.id !== activeId) reason = "未保存，请先打开它";
    return {
      id: doc.id,
      name: doc.name || "未命名文件",
      type: doc.sourceFile?.type || "",
      status,
      persisted: PERSISTED(doc.id),
      pendingSettings: Boolean(doc.processingOptionsDirty),
      reviewing: status?.kind === "review",
      disabled: Boolean(reason),
      reason,
    };
  });
}

/** Restored documents; `downloadOf(doc)` says whether a finished restored file exists. */
export function restoreDownloadRows(docs, { downloadOf = () => null, parentNames = {} } = {}) {
  return docs.map((doc) => {
    const download = downloadOf(doc);
    const reason = doc.uploading ? "上传中" : !download ? "还原还没完成" : "";
    return {
      id: doc.id,
      name: doc.name || "未命名文件",
      type: doc.sourceFile?.type || "",
      parentId: doc.parent_id || "",
      from: doc.parent_id ? parentNames[doc.parent_id] || "" : "",
      persisted: PERSISTED(doc.id),
      download,
      disabled: Boolean(reason),
      reason,
    };
  });
}

/** The open document, if it can be downloaded. */
export function defaultRedactSelection(rows, activeId) {
  return rows.some((row) => row.id === activeId && !row.disabled) ? [activeId] : [];
}

/**
 * The open restored document; when a redacted document is open, the restored copies made
 * from it.
 */
export function defaultRestoreSelection(rows, activeDoc) {
  const enabled = rows.filter((row) => !row.disabled);
  if (enabled.some((row) => row.id === activeDoc?.id)) return [activeDoc.id];
  return enabled.filter((row) => row.parentId && row.parentId === activeDoc?.id).map((row) => row.id);
}

/**
 * How to download the picked rows.
 *   { type: "current" }              the open document through its normal export
 *   { type: "single", row }          one other document as a file
 *   { type: "zip", ids }             several documents as one ZIP
 *   { type: "error", message }
 */
export const DEFAULT_DOWNLOAD_PAGE_SIZE = 10;

export function filterDownloadRows(rows, query = "") {
  const list = Array.isArray(rows) ? rows : [];
  const entries = list.map((row, index) => ({ row, originalIndex: index + 1 }));
  const q = String(query || "").trim().toLowerCase();
  if (!q) return entries;
  return entries.filter(({ row }) => {
    const haystack = [row?.name, row?.from]
      .filter(Boolean)
      .join(" ")
      .toLowerCase();
    return haystack.includes(q);
  });
}

export function paginateDownloadRows(entries, page = 1, pageSize = DEFAULT_DOWNLOAD_PAGE_SIZE) {
  const list = Array.isArray(entries) ? entries : [];
  const size = Math.max(1, Number(pageSize) || DEFAULT_DOWNLOAD_PAGE_SIZE);
  const total = list.length;
  const totalPages = Math.max(1, Math.ceil(total / size));
  const safePage = Math.min(Math.max(1, Number(page) || 1), totalPages);
  const start = (safePage - 1) * size;
  return {
    items: list.slice(start, start + size),
    page: safePage,
    pageSize: size,
    total,
    totalPages,
  };
}

export function downloadPlan(rows, selectedIds, activeId) {
  const picked = rows.filter((row) => selectedIds.includes(row.id) && !row.disabled);
  if (!picked.length) return { type: "error", message: "请至少选择一份稿件" };
  if (picked.length === 1) {
    return picked[0].id === activeId ? { type: "current", row: picked[0] } : { type: "single", row: picked[0] };
  }
  const unsaved = picked.filter((row) => !row.persisted);
  if (unsaved.length) {
    return { type: "error", message: `「${unsaved[0].name}」还没保存，不能和其他稿件一起打包，请单独下载` };
  }
  return { type: "zip", ids: picked.map((row) => row.id) };
}
