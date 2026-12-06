import { useLayoutEffect, useMemo, useRef, useState } from "react";
import { Check, ChevronDown, ChevronRight, Copy, FileText, FolderOpen, Plus, Search, X } from "lucide-react";
import { FileStatusBadge, fileQueueStatus } from "../documents/file-queue";
import { FileTypeIcon } from "../../shared/file-type-icon";
import "./sidebar-file-list.css";
import {
  fileAddressHint,
  filterSidebarDocs,
  groupSidebarEntries,
  sidebarFolder,
  sidebarSearchDirectory,
  sortSidebarDocsNewestFirst,
} from "./sidebar-file-list-model";

export { fileAddressHint };

export function PreviewSummary({ summary }) {
  return (
    <span className="preview-summary" title={summary.fullText}>
      {summary.compact}
    </span>
  );
}

export function SidebarFileList({
  title,
  emptyText,
  docs,
  activeId,
  onSelect,
  onRemove,
  recognizingIds,
  docJobs = null,
  summary,
  parentNames,
  onAdd,
  addLabel,
  storageRoot = "",
  defaultCollapsed = false,
  compactEmpty = false,
  minSearchDocs = 1,
}) {
  const [collapsed, setCollapsed] = useState(Boolean(defaultCollapsed));
  const [searchQuery, setSearchQuery] = useState("");
  const [closedFolders, setClosedFolders] = useState({});
  const [copiedFolderKey, setCopiedFolderKey] = useState("");
  const copyTimerRef = useRef(null);
  const fileListRef = useRef(null);
  const activeFileRef = useRef(null);
  const searchInputRef = useRef(null);
  const browseScrollTopRef = useRef(0);
  const prevActiveIdRef = useRef(activeId);
  const pendingRevealRef = useRef(false);
  const searchTerm = searchQuery.trim();
  const isFiltering = Boolean(searchTerm);
  const orderedDocs = useMemo(() => sortSidebarDocsNewestFirst(docs), [docs]);
  const hasDocs = orderedDocs.length > 0;
  const isCompactEmpty = compactEmpty && !hasDocs && !searchQuery;

  const entries = useMemo(
    () => filterSidebarDocs(orderedDocs, searchTerm, parentNames),
    [orderedDocs, searchTerm, parentNames],
  );
  const folderGroups = useMemo(
    () => isFiltering ? [] : groupSidebarEntries(entries),
    [entries, isFiltering],
  );

  async function copyFolderPath(folderKey, pathText) {
    const value = String(pathText || "").trim();
    if (!value) return;
    try {
      if (navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(value);
      } else {
        const area = document.createElement("textarea");
        area.value = value;
        area.style.position = "fixed";
        area.style.opacity = "0";
        document.body.appendChild(area);
        area.select();
        document.execCommand("copy");
        area.remove();
      }
      setCopiedFolderKey(folderKey);
      window.clearTimeout(copyTimerRef.current);
      copyTimerRef.current = window.setTimeout(() => setCopiedFolderKey(""), 1600);
    } catch {
      // Ignore clipboard failures in restricted contexts.
    }
  }

  useLayoutEffect(() => {
    if (prevActiveIdRef.current !== activeId) {
      prevActiveIdRef.current = activeId;
      pendingRevealRef.current = !isFiltering;
    }
    if (isFiltering) pendingRevealRef.current = false;
    if (collapsed || !pendingRevealRef.current) return;

    const selected = docs.find((doc) => doc.id === activeId);
    const folderKey = selected && sidebarFolder(selected).key;
    if (folderKey && closedFolders[folderKey]) {
      setClosedFolders((current) => ({ ...current, [folderKey]: false }));
      return;
    }

    pendingRevealRef.current = false;
    const list = fileListRef.current;
    const activeFile = activeFileRef.current;
    if (!list || !activeFile) return;

    const top = list.getBoundingClientRect().top + list.clientTop;
    const bottom = top + list.clientHeight;
    const activeBounds = activeFile.getBoundingClientRect();
    if (activeBounds.top < top) {
      list.scrollTop += activeBounds.top - top;
    } else if (activeBounds.bottom > bottom) {
      list.scrollTop += Math.min(activeBounds.top - top, activeBounds.bottom - bottom);
    }
  }, [activeId, closedFolders, collapsed, docs, isFiltering]);

  useLayoutEffect(() => {
    if (fileListRef.current) {
      fileListRef.current.scrollTop = searchTerm ? 0 : browseScrollTopRef.current;
    }
  }, [searchTerm]);

  function updateSearchQuery(query) {
    if (!isFiltering && query.trim()) {
      browseScrollTopRef.current = fileListRef.current?.scrollTop ?? 0;
    }
    setSearchQuery(query);
  }

  function clearSearch() {
    searchInputRef.current?.focus({ preventScroll: true });
    updateSearchQuery("");
  }

  function renderFile({ doc, originalIndex }) {
    const status = fileQueueStatus(doc, recognizingIds, docJobs);
    const hint = fileAddressHint(doc, parentNames, storageRoot);
    const isActive = doc.id === activeId;
    return (
      <div
        key={doc.id}
        ref={isActive ? activeFileRef : undefined}
        className={`${doc.id === activeId ? "file-item active" : "file-item"}${doc.uploading ? " is-busy" : ""}`}
      >
        <button
          type="button"
          className="file-item-main"
          aria-current={isActive || undefined}
          title={hint}
          onClick={() => onSelect(doc.id)}
          disabled={doc.uploading}
        >
          <span className="file-item-row">
            <em className="file-index">{originalIndex}</em>
            <FileTypeIcon name={doc.name} type={doc.sourceFile?.type} size={16} />
            <span className="file-item-name">{doc.name}</span>
            <FileStatusBadge status={status} compact />
          </span>
          {isFiltering && (
            <span className="file-search-directory">{sidebarSearchDirectory(doc) || "未记录来源目录"}</span>
          )}
        </button>
        <button
          type="button"
          className="file-item-remove"
          aria-label={`移出工作台 ${doc.name}`}
          title="移出工作台，保留原文件"
          onClick={(event) => onRemove(event, doc)}
        >
          <X size={13} />
        </button>
      </div>
    );
  }

  return (
    <section className={`side-section file-summary${collapsed ? " is-collapsed" : ""}${isCompactEmpty ? " is-compact-empty" : ""}`}>
      <div className="section-kicker">
        <span className="section-kicker-title">
          <button
            type="button"
            className="section-collapse-toggle"
            aria-expanded={!collapsed}
            title={collapsed ? "展开文件列表" : "收起文件列表"}
            onClick={() => setCollapsed((prev) => !prev)}
          >
            {collapsed ? <ChevronRight size={14} /> : <ChevronDown size={14} />}
            <span>{title}</span>
          </button>
          {onAdd && (
            <button type="button" className="section-add" title={addLabel || "添加文字"} onClick={onAdd}>
              <Plus size={13} />
            </button>
          )}
        </span>
        {summary ? (
          <small className="section-queue" onClick={() => setCollapsed((prev) => !prev)} style={{ cursor: "pointer" }}>
            {summary.uploading > 0 && <span>上传 {summary.uploading}</span>}
            {summary.recognizing > 0 && <span className="is-redact">{`脱敏中 ${summary.recognizing}`}</span>}
            {summary.paused > 0 && <span className="is-paused">暂停 {summary.paused}</span>}
            {summary.review > 0 && <span>有建议 {summary.review}</span>}
            {summary.done > 0 && <span className="is-done">已脱敏 {summary.done}</span>}
            {summary.pending > 0 && <span>待处理 {summary.pending}</span>}
            {!summary.uploading && !summary.recognizing && !summary.paused && !summary.review && !summary.done && !summary.pending && <span>0</span>}
          </small>
        ) : (
          <small onClick={() => setCollapsed((prev) => !prev)} style={{ cursor: "pointer" }}>
            {docs.length}
          </small>
        )}
      </div>

      {!collapsed && (
        <>
          {((hasDocs && orderedDocs.length >= minSearchDocs) || searchQuery) && (
            <div className="file-list-search-row">
              <div className="file-list-search">
                <Search size={13} className="file-list-search-icon" aria-hidden="true" />
                <input
                  type="text"
                  className="file-list-search-input"
                  ref={searchInputRef}
                  value={searchQuery}
                  onChange={(event) => updateSearchQuery(event.target.value)}
                  placeholder="搜索文件名或目录…"
                  aria-label="搜索文件名或目录"
                  spellCheck={false}
                  autoComplete="off"
                />
                {searchQuery && (
                  <button
                    type="button"
                    className="file-list-search-clear"
                    aria-label="清空搜索"
                    title="清空搜索"
                    onClick={clearSearch}
                  >
                    <X size={12} />
                  </button>
                )}
              </div>
              {isFiltering && <span className="file-list-match-count" role="status">匹配 {entries.length} / {docs.length}</span>}
            </div>
          )}

          <div className="file-list" ref={fileListRef} aria-label={`${title}列表`} role="region">
            {isFiltering ? (
              entries.length > 0 ? entries.map(renderFile) : (
                <div className="file-chip muted file-search-empty">
                  <span>未找到匹配的文件</span>
                </div>
              )
            ) : hasDocs ? (
              folderGroups.map((folder) => {
                if (folder.standalone) {
                  return <div className="source-folder-group is-standalone" key={folder.key}>{folder.items.map(renderFile)}</div>;
                }
                const copyTarget = folder.fullPath || folder.path || folder.label;
                const copied = copiedFolderKey === folder.key;
                return (
                  <div className="source-folder-group" key={folder.key}>
                    <div className="source-folder-header">
                      <button
                        type="button"
                        className="source-folder-toggle"
                        title={copyTarget}
                        aria-expanded={!closedFolders[folder.key]}
                        onClick={() => setClosedFolders((current) => ({ ...current, [folder.key]: !current[folder.key] }))}
                      >
                        {closedFolders[folder.key] ? <ChevronRight size={12} /> : <ChevronDown size={12} />}
                        <FolderOpen size={14} />
                        <span className="source-folder-name">{folder.label}</span>
                        <span className="source-folder-count">{folder.items.length} 份</span>
                      </button>
                      <button
                        type="button"
                        className={`source-folder-copy${copied ? " is-copied" : ""}`}
                        title={copied ? "已复制路径" : `复制路径：${copyTarget}`}
                        aria-label={copied ? "已复制路径" : `复制路径 ${folder.label}`}
                        onClick={(event) => {
                          event.stopPropagation();
                          void copyFolderPath(folder.key, copyTarget);
                        }}
                      >
                        {copied ? <Check size={12} /> : <Copy size={12} />}
                      </button>
                    </div>
                    {!closedFolders[folder.key] && folder.items.map(renderFile)}
                  </div>
                );
              })
            ) : !isCompactEmpty && (
              <div className="file-chip muted">
                <FileText size={17} />
                <span>{emptyText}</span>
              </div>
            )}
          </div>
        </>
      )}
    </section>
  );
}
