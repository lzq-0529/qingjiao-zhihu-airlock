import React, { useEffect, useMemo, useRef, useState } from "react";
import { ChevronLeft, ChevronRight, Download, Search, X } from "lucide-react";
import { Modal } from "../../shared/ui";
import { FileTypeIcon } from "../../shared/file-type-icon";
import {
  DEFAULT_DOWNLOAD_PAGE_SIZE,
  downloadPlan,
  filterDownloadRows,
  paginateDownloadRows,
} from "./download-picker.js";

/**
 * List of redacted or restored documents with checkboxes. The open document starts checked;
 * one pick downloads that file, several are zipped.
 */
export function DownloadPickerDialog({ title, hint, rows, initialSelection, activeId, emptyText, onDownload, onClose, allowFileNameChoice = false, initialRedactNames = false, onPreviewNames = null }) {
  const [selected, setSelected] = useState(() => new Set(initialSelection));
  const [searchQuery, setSearchQuery] = useState("");
  const [page, setPage] = useState(1);
  const [redactNames, setRedactNames] = useState(initialRedactNames);
  const [exportNames, setExportNames] = useState(null);
  const [resolvedNamesKey, setResolvedNamesKey] = useState("");
  const [namesBusy, setNamesBusy] = useState(false);
  const [namesError, setNamesError] = useState("");
  const [namesAttempt, setNamesAttempt] = useState(0);
  const [error, setError] = useState("");
  const [downloading, setDownloading] = useState(false);
  const confirmRef = useRef(null);
  const previewNamesRef = useRef(onPreviewNames);
  previewNamesRef.current = onPreviewNames;
  const hasPreviewNames = typeof onPreviewNames === "function";

  const isFiltering = searchQuery.trim().length > 0;
  const filteredEntries = useMemo(() => filterDownloadRows(rows, searchQuery), [rows, searchQuery]);
  const { items: pageEntries, page: safePage, totalPages } = useMemo(
    () => paginateDownloadRows(filteredEntries, page, DEFAULT_DOWNLOAD_PAGE_SIZE),
    [filteredEntries, page]
  );
  const enabled = useMemo(() => rows.filter((row) => !row.disabled), [rows]);
  const visibleEnabled = useMemo(
    () => (isFiltering ? filteredEntries.map((entry) => entry.row).filter((row) => !row.disabled) : enabled),
    [isFiltering, filteredEntries, enabled]
  );
  const allPicked = visibleEnabled.length > 0 && visibleEnabled.every((row) => selected.has(row.id));
  const count = enabled.filter((row) => selected.has(row.id)).length;
  const previewKey = enabled.filter((row) => selected.has(row.id)).map((row) => row.id).join(",");
  const namesRequestKey = `${previewKey}|${redactNames ? "1" : "0"}`;

  const inlinePreviewName = useMemo(() => {
    if (namesBusy) return "正在确认…";
    const items = exportNames?.items || [];
    if (!items.length) return "";
    const first = count > 1 ? items[0].redacted_member || items[0].redacted : items[0].redacted;
    if (!first) return "";
    return items.length > 1 ? `${first} 等 ${items.length} 份` : first;
  }, [namesBusy, exportNames, count]);

  function invalidateNames() {
    if (!allowFileNameChoice) return;
    setExportNames(null); setResolvedNamesKey(""); setNamesBusy(true);
  }
  // Autosave may rerender the parent with a new callback while this request is pending.
  useEffect(() => {
    if (!allowFileNameChoice || !hasPreviewNames || !previewKey) { setExportNames(null); setResolvedNamesKey(""); setNamesBusy(false); return undefined; }
    let stale = false;
    setNamesBusy(true); setNamesError(""); setExportNames(null); setResolvedNamesKey("");
    Promise.resolve().then(() => previewNamesRef.current(previewKey.split(","), redactNames)).then((names) => {
      if (!stale) { setExportNames(names); setResolvedNamesKey(namesRequestKey); }
    }).catch((err) => { if (!stale) setNamesError(err.message || "无法确认导出文件名，请重试"); })
      .finally(() => { if (!stale) setNamesBusy(false); });
    return () => { stale = true; };
  }, [allowFileNameChoice, hasPreviewNames, previewKey, redactNames, namesAttempt]);

  function toggle(id) {
    setError("");
    invalidateNames();
    setSelected((current) => {
      const next = new Set(current);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  function toggleAll() {
    setError("");
    invalidateNames();
    if (!isFiltering) {
      setSelected(allPicked ? new Set() : new Set(enabled.map((row) => row.id)));
      return;
    }
    setSelected((current) => {
      const next = new Set(current);
      if (allPicked) {
        visibleEnabled.forEach((row) => next.delete(row.id));
      } else {
        visibleEnabled.forEach((row) => next.add(row.id));
      }
      return next;
    });
  }

  async function confirm() {
    if (downloading) return;
    const plan = downloadPlan(rows, [...selected], activeId);
    if (plan.type === "error") {
      setError(plan.message);
      return;
    }
    if (allowFileNameChoice && (namesBusy || namesError || !exportNames || resolvedNamesKey !== namesRequestKey)) return;
    setDownloading(true);
    setError("");
    try {
      if (await onDownload(allowFileNameChoice ? { ...plan, redactNames, exportNames } : plan) !== false) onClose();
    } catch (err) {
      setError(err.message || "下载失败，请重新下载");
      if (allowFileNameChoice) {
        invalidateNames();
        setNamesAttempt((value) => value + 1);
      }
    } finally {
      setDownloading(false);
    }
  }

  return (
    <Modal label={title} width={520} onClose={onClose} initialFocus={confirmRef}>
      <div className="ui-dialog-body download-picker">
        <div className="ui-dialog-head">
          <span className="ui-dialog-icon" aria-hidden="true">
            <Download size={18} />
          </span>
          <div>
            <strong>{title}</strong>
            <p className="ui-dialog-message">{hint}</p>
          </div>
          <button type="button" className="ui-dialog-close" aria-label="关闭" onClick={onClose}>
            <X size={16} />
          </button>
        </div>

        {rows.length === 0 ? (
          <div className="download-picker-empty">{emptyText}</div>
        ) : (
          <>
            <div className="file-list-search download-picker-search">
              <Search size={13} className="file-list-search-icon" aria-hidden="true" />
              <input
                type="text"
                className="file-list-search-input"
                value={searchQuery}
                onChange={(event) => {
                  setSearchQuery(event.target.value);
                  setPage(1);
                }}
                placeholder="搜索文件名…"
                aria-label="搜索可下载文件"
                spellCheck={false}
                autoComplete="off"
              />
              {isFiltering && (
                <button
                  type="button"
                  className="file-list-search-clear"
                  aria-label="清空搜索"
                  title="清空搜索"
                  onClick={() => {
                    setSearchQuery("");
                    setPage(1);
                  }}
                >
                  <X size={12} />
                </button>
              )}
            </div>
            <label className="download-picker-all">
              <input type="checkbox" checked={allPicked} disabled={!visibleEnabled.length} onChange={toggleAll} />
              <span>全选可下载的稿件</span>
              <small>
                {isFiltering
                  ? `匹配 ${filteredEntries.length} / ${rows.length} 份`
                  : `${enabled.length} / ${rows.length} 份可下载`}
              </small>
            </label>
            {filteredEntries.length === 0 ? (
              <div className="file-chip muted file-search-empty">
                <span>未找到匹配的文件</span>
                <button
                  type="button"
                  className="file-search-reset"
                  onClick={() => {
                    setSearchQuery("");
                    setPage(1);
                  }}
                >
                  清空搜索
                </button>
              </div>
            ) : (
              <>
                <ul className="download-picker-list">
                  {pageEntries.map(({ row, originalIndex }) => (
                    <li key={row.id} className={row.disabled ? "is-disabled" : selected.has(row.id) ? "is-picked" : ""}>
                      <label>
                        <input
                          type="checkbox"
                          checked={!row.disabled && selected.has(row.id)}
                          disabled={row.disabled}
                          onChange={() => toggle(row.id)}
                        />
                        <em className="file-index">{originalIndex}</em>
                        <FileTypeIcon name={row.name} type={row.type} size={16} />
                        <span className="download-picker-name" title={row.name}>
                          {row.name}
                          {row.from && <small>来自「{row.from}」</small>}
                        </span>
                        {row.id === activeId && <em className="download-picker-tag">当前</em>}
                        {row.disabled ? (
                          <em className="download-picker-reason">{row.reason}</em>
                        ) : row.reviewing ? (
                          <em className="download-picker-review">有建议</em>
                        ) : null}
                      </label>
                    </li>
                  ))}
                </ul>
                <div className="file-pagination" role="navigation" aria-label="下载文件列表分页">
                  <span className="file-pagination-info">
                    {isFiltering
                      ? `匹配 ${filteredEntries.length} / ${rows.length}`
                      : `共 ${rows.length} 份 · 第 ${safePage}/${totalPages} 页`}
                  </span>
                  <div className="file-pagination-controls">
                    <button
                      type="button"
                      className="file-page-btn"
                      disabled={safePage <= 1}
                      onClick={() => setPage((p) => Math.max(1, p - 1))}
                      aria-label="上一页"
                      title="上一页"
                    >
                      <ChevronLeft size={13} />
                    </button>
                    <span className="file-page-num">
                      {safePage} / {totalPages}
                    </span>
                    <button
                      type="button"
                      className="file-page-btn"
                      disabled={safePage >= totalPages}
                      onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
                      aria-label="下一页"
                      title="下一页"
                    >
                      <ChevronRight size={13} />
                    </button>
                  </div>
                </div>
              </>
            )}
          </>
        )}

        {allowFileNameChoice && rows.length > 0 && <section className="export-filename-options" aria-label="导出文件名">
          <label className="export-filename-toggle">
            <input type="checkbox" checked={redactNames} onChange={(event) => { invalidateNames(); setRedactNames(event.target.checked); }} />
            <span className="export-filename-title">同时脱敏文件名</span>
            {inlinePreviewName && <span className="export-filename-inline" title={inlinePreviewName}>（{inlinePreviewName}）</span>}
          </label>
          {enabled.some((row) => selected.has(row.id) && row.pendingSettings) && <p className="processing-warning">部分文件的设置尚未重新脱敏，将导出当前预览的结果。</p>}
          {namesError && <p className="download-picker-error" role="alert">{namesError} <button type="button" onClick={() => { invalidateNames(); setNamesAttempt((value) => value + 1); }}>重试</button></p>}
        </section>}

        {error && <p className="download-picker-error" role="alert">{error}</p>}

        <div className="ui-dialog-actions">
          <button type="button" onClick={onClose}>
            取消
          </button>
          <button type="button" ref={confirmRef} className="ui-btn-primary" disabled={downloading || !count || (allowFileNameChoice && (namesBusy || Boolean(namesError) || !exportNames || resolvedNamesKey !== namesRequestKey))} onClick={confirm}>
            {downloading ? "正在下载…" : error ? "重新下载" : count > 1 ? `打包下载 ${count} 份` : "下载"}
          </button>
        </div>
      </div>
    </Modal>
  );
}
