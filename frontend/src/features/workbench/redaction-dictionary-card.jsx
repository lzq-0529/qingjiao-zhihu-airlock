import React, { useEffect, useMemo, useRef, useState } from "react";
import { useLocation } from "react-router-dom";
import {
  ArrowLeftRight,
  Check,
  ChevronLeft,
  ChevronRight,
  ListPlus,
  Pencil,
  Plus,
  Search,
  ShieldAlert,
  ShieldCheck,
  Trash2,
  X,
} from "lucide-react";
import { useConfirm } from "../../shared/ui";
import { entityLabel } from "../review/item-groups";
import { recommendManualTypes } from "../review/manual-selection";
import { matchesDictionaryValue } from "../review/whitelist-hits";
import { TypeMenu } from "../review/type-menu";
import {
  DEFAULT_LIST_PAGE_SIZE,
  countListStats,
  diagnoseDraftRows,
  expandDraftRowsToEntries,
  filterRedactionList,
  paginateRedactionList,
  splitDraftRowValues,
  togglePageSelection,
} from "./redaction-list-model";

let _draftRowSeq = 1;
function markImeStart(event) {
  if (event?.currentTarget) {
    event.currentTarget._imeComposing = true;
  }
}

function markImeEnd(event) {
  if (event?.currentTarget) {
    event.currentTarget._imeComposing = false;
    event.currentTarget._imeEndAt = Date.now();
  }
}

function isImeComposing(event) {
  if (!event) return false;
  const native = event.nativeEvent || event;
  if (
    event.isComposing
    || native.isComposing
    || event.keyCode === 229
    || native.keyCode === 229
    || event.which === 229
    || native.which === 229
  ) {
    return true;
  }
  const target = event.currentTarget || event.target;
  if (target?._imeComposing) return true;
  if (target?._imeEndAt && Date.now() - target._imeEndAt < 120) {
    return true;
  }
  return false;
}

function makeDraftRow(entityType = "ORGANIZATION", value = "", note = "", extra = {}) {
  _draftRowSeq += 1;
  return {
    id: `draft-row-${_draftRowSeq}`,
    value,
    entityType,
    note,
    typeTouched: Boolean(extra.typeTouched),
    allowCrossType: Boolean(extra.allowCrossType),
  };
}

export function RedactionDictionaryCard({
  initialTab = "whitelist",
  isDesktop = false,
  whitelist = [],
  whitelistLoading = false,
  whitelistBusy = false,
  onAddWhitelist,
  onBulkWhitelist,
  onUpdateWhitelist,
  onConvertToBlacklist,
  blacklist = [],
  blacklistLoading = false,
  blacklistBusy = false,
  onAddBlacklist,
  onBulkBlacklist,
  onUpdateBlacklist,
  onConvertToWhitelist,
  typeOptions = [],
  customTypes = [],
  onCreateCustomType,
}) {
  const askConfirm = useConfirm();
  const location = useLocation();
  const addInputRef = useRef(null);
  const [activeTab, setActiveTab] = useState(() => {
    if (typeof window !== "undefined") {
      const dict = new URLSearchParams(window.location.search || "").get("dict");
      if (dict === "blacklist" || dict === "whitelist") return dict;
    }
    return initialTab === "blacklist" ? "blacklist" : "whitelist";
  });
  const [addOpen, setAddOpen] = useState(false);

  useEffect(() => {
    const dict = new URLSearchParams(location.search || "").get("dict");
    if (dict === "blacklist" || dict === "whitelist") {
      setActiveTab(dict);
    }
  }, [location.search]);

  // Multi-row batch add state (independent for whitelist and blacklist)
  const [wlDraftRows, setWlDraftRows] = useState(() => [makeDraftRow("ORGANIZATION")]);
  const [blDraftRows, setBlDraftRows] = useState(() => [makeDraftRow("PERSON")]);

  // Search, filter, selection, pagination state (symmetric for both tabs)
  const [whitelistQuery, setWhitelistQuery] = useState("");
  const [whitelistStatus, setWhitelistStatus] = useState("all");
  const [whitelistTypeFilter, setWhitelistTypeFilter] = useState(() => []);
  const [whitelistSelected, setWhitelistSelected] = useState(() => new Set());
  const [whitelistPage, setWhitelistPage] = useState(1);

  const [blacklistQuery, setBlacklistQuery] = useState("");
  const [blacklistStatus, setBlacklistStatus] = useState("all");
  const [blacklistTypeFilter, setBlacklistTypeFilter] = useState(() => []);
  const [blacklistSelected, setBlacklistSelected] = useState(() => new Set());
  const [blacklistPage, setBlacklistPage] = useState(1);

  // Inline edit state
  const [editingId, setEditingId] = useState("");
  const [editValue, setEditValue] = useState("");
  const [editNote, setEditNote] = useState("");
  const [editType, setEditType] = useState("PERSON");

  useEffect(() => {
    if (initialTab === "blacklist" || initialTab === "whitelist") {
      setActiveTab(initialTab);
    }
  }, [initialTab]);

  useEffect(() => {
    if (addOpen) {
      setTimeout(() => addInputRef.current?.focus(), 30);
    }
  }, [addOpen, activeTab]);

  // Clean up stale selections when data reloads
  useEffect(() => {
    const valid = new Set(whitelist.map((item) => item.id));
    setWhitelistSelected((prev) => {
      const next = new Set([...prev].filter((id) => valid.has(id)));
      return next.size === prev.size ? prev : next;
    });
  }, [whitelist]);

  useEffect(() => {
    const valid = new Set(blacklist.map((item) => item.id));
    setBlacklistSelected((prev) => {
      const next = new Set([...prev].filter((id) => valid.has(id)));
      return next.size === prev.size ? prev : next;
    });
  }, [blacklist]);

  const wlStats = useMemo(() => countListStats(whitelist), [whitelist]);
  const blStats = useMemo(() => countListStats(blacklist), [blacklist]);

  const normalizedWhitelist = useMemo(
    () =>
      whitelist.map((item) => ({
        ...item,
        entity_type: item.entity_type || "ORGANIZATION",
      })),
    [whitelist],
  );

  const normalizedBlacklist = useMemo(
    () =>
      blacklist.map((item) => ({
        ...item,
        entity_type: item.entity_type || "PERSON",
      })),
    [blacklist],
  );

  const visibleWhitelist = useMemo(
    () =>
      filterRedactionList(normalizedWhitelist, {
        query: whitelistQuery,
        status: whitelistStatus,
        entityType: whitelistTypeFilter,
        getTypeLabel: entityLabel,
      }),
    [normalizedWhitelist, whitelistQuery, whitelistStatus, whitelistTypeFilter],
  );

  const wlPaged = useMemo(
    () => paginateRedactionList(visibleWhitelist, whitelistPage, DEFAULT_LIST_PAGE_SIZE),
    [visibleWhitelist, whitelistPage],
  );

  useEffect(() => {
    if (whitelistPage !== wlPaged.currentPage) {
      setWhitelistPage(wlPaged.currentPage);
    }
  }, [whitelistPage, wlPaged.currentPage]);

  const visibleBlacklist = useMemo(
    () =>
      filterRedactionList(normalizedBlacklist, {
        query: blacklistQuery,
        status: blacklistStatus,
        entityType: blacklistTypeFilter,
        getTypeLabel: entityLabel,
      }),
    [normalizedBlacklist, blacklistQuery, blacklistStatus, blacklistTypeFilter],
  );

  const blPaged = useMemo(
    () => paginateRedactionList(visibleBlacklist, blacklistPage, DEFAULT_LIST_PAGE_SIZE),
    [visibleBlacklist, blacklistPage],
  );

  useEffect(() => {
    if (blacklistPage !== blPaged.currentPage) {
      setBlacklistPage(blPaged.currentPage);
    }
  }, [blacklistPage, blPaged.currentPage]);

  const isBlacklist = activeTab === "blacklist";
  const defaultEntityType = isBlacklist ? "PERSON" : "ORGANIZATION";
  const oppositeDefaultType = isBlacklist ? "ORGANIZATION" : "PERSON";
  const draftRows = isBlacklist ? blDraftRows : wlDraftRows;
  const setDraftRows = isBlacklist ? setBlDraftRows : setWlDraftRows;
  const busy = isBlacklist ? blacklistBusy : whitelistBusy;
  const loading = isBlacklist ? blacklistLoading : whitelistLoading;
  const allItems = isBlacklist ? normalizedBlacklist : normalizedWhitelist;
  const oppositeItems = isBlacklist ? normalizedWhitelist : normalizedBlacklist;
  const stats = isBlacklist ? blStats : wlStats;
  const visibleItems = isBlacklist ? visibleBlacklist : visibleWhitelist;
  const paged = isBlacklist ? blPaged : wlPaged;
  const pageItems = paged.items;
  const currentPage = paged.currentPage;
  const pageCount = paged.pageCount;
  const selected = isBlacklist ? blacklistSelected : whitelistSelected;
  const setSelected = isBlacklist ? setBlacklistSelected : setWhitelistSelected;
  const query = isBlacklist ? blacklistQuery : whitelistQuery;
  const setQuery = isBlacklist ? setBlacklistQuery : setWhitelistQuery;
  const statusFilter = isBlacklist ? blacklistStatus : whitelistStatus;
  const setStatusFilter = isBlacklist ? setBlacklistStatus : setWhitelistStatus;
  const typeFilter = isBlacklist ? blacklistTypeFilter : whitelistTypeFilter;
  const setTypeFilter = isBlacklist ? setBlacklistTypeFilter : setWhitelistTypeFilter;
  const setPage = isBlacklist ? setBlacklistPage : setWhitelistPage;

  const typeLabelMap = useMemo(() => new Map(typeOptions), [typeOptions]);
  const resolveTypeLabel = (code) => typeLabelMap.get(code) || entityLabel(code) || code;

  const preparedEntries = useMemo(
    () => expandDraftRowsToEntries(draftRows, defaultEntityType),
    [draftRows, defaultEntityType],
  );

  const rowDiagnostics = useMemo(
    () =>
      diagnoseDraftRows(draftRows, {
        currentList: allItems,
        oppositeList: oppositeItems,
        defaultEntityType,
        oppositeDefaultType,
        getTypeLabel: resolveTypeLabel,
      }),
    [draftRows, allItems, oppositeItems, defaultEntityType, oppositeDefaultType, typeLabelMap],
  );

  const hasBlockingRowIssue = useMemo(
    () => rowDiagnostics.some((diag) => diag.hasBlocking),
    [rowDiagnostics],
  );

  const editOppositeSameType = useMemo(() => {
    if (!editingId || !editValue.trim()) return null;
    return (
      oppositeItems.find(
        (opp) =>
          opp &&
          matchesDictionaryValue(editValue, opp.value) &&
          (opp.entity_type || oppositeDefaultType) === editType,
      ) || null
    );
  }, [editingId, editValue, editType, oppositeItems, oppositeDefaultType]);

  const editOppositeDiffType = useMemo(() => {
    if (!editingId || !editValue.trim() || editOppositeSameType) return null;
    return (
      oppositeItems.find(
        (opp) =>
          opp &&
          matchesDictionaryValue(editValue, opp.value) &&
          (opp.entity_type || oppositeDefaultType) !== editType,
      ) || null
    );
  }, [editingId, editValue, editType, editOppositeSameType, oppositeItems, oppositeDefaultType]);

  const editSameDuplicate = useMemo(() => {
    if (!editingId || !editValue.trim()) return null;
    return (
      allItems.find(
        (cur) =>
          cur &&
          cur.id !== editingId &&
          matchesDictionaryValue(editValue, cur.value) &&
          (cur.entity_type || defaultEntityType) === editType,
      ) || null
    );
  }, [editingId, editValue, editType, allItems, defaultEntityType]);

  const filterOptionCounts = useMemo(() => {
    const counts = new Map();
    for (const item of allItems) {
      if (!item?.entity_type) continue;
      counts.set(item.entity_type, (counts.get(item.entity_type) || 0) + 1);
    }
    return counts;
  }, [allItems]);

  const filterTypeOptions = useMemo(() => {
    const withHits = [];
    const rest = [];
    for (const opt of typeOptions) {
      if ((filterOptionCounts.get(opt[0]) || 0) > 0) {
        withHits.push(opt);
      } else {
        rest.push(opt);
      }
    }
    return [["all", "全部字段"], ...withHits, ...rest];
  }, [typeOptions, filterOptionCounts]);

  const hasTypeFilter = Array.isArray(typeFilter)
    ? typeFilter.length > 0
    : Boolean(typeFilter && typeFilter !== "all");

  const isFiltering =
    Boolean(query.trim())
    || statusFilter !== "all"
    || hasTypeFilter;

  const allPageSelected =
    pageItems.length > 0 && pageItems.every((item) => selected.has(item.id));

  function inferTypeForText(textValue, fallbackType = defaultEntityType) {
    const rec = recommendManualTypes(textValue, {
      blacklistEntries: blacklist,
      whitelistEntries: whitelist,
      customTypes,
      fallback: fallbackType,
    });
    return rec.primary && typeLabelMap.has(rec.primary) ? rec.primary : fallbackType;
  }

  function recommendTypesForText(textValue, fallbackType = defaultEntityType) {
    return recommendManualTypes(textValue, {
      blacklistEntries: blacklist,
      whitelistEntries: whitelist,
      customTypes,
      fallback: fallbackType,
    }).recommended;
  }

  function updateDraftRow(rowId, patch) {
    setDraftRows((rows) =>
      rows.map((row) => (row.id === rowId ? { ...row, ...patch } : row)),
    );
  }

  function handleDraftRowValueChange(row, nextValue) {
    setDraftRows((rows) =>
      rows.map((item) => {
        if (item.id !== row.id) return item;
        const nextPatch = { value: nextValue, allowCrossType: false };
        if (!item.typeTouched && nextValue.trim()) {
          nextPatch.entityType = inferTypeForText(nextValue, defaultEntityType);
        }
        return { ...item, ...nextPatch };
      }),
    );
  }

  function addDraftRow() {
    setDraftRows((rows) => {
      const lastType = rows[rows.length - 1]?.entityType || defaultEntityType;
      return [...rows, makeDraftRow(lastType)];
    });
  }

  function removeDraftRow(rowId) {
    setDraftRows((rows) => {
      if (rows.length <= 1) {
        return [makeDraftRow(defaultEntityType)];
      }
      return rows.filter((row) => row.id !== rowId);
    });
  }

  function handlePasteIntoRow(event, row) {
    const text = event.clipboardData?.getData("text") || "";
    const lines = text
      .split(/\r?\n/)
      .map((line) => line.trim())
      .filter(Boolean);
    if (lines.length <= 1) return;
    event.preventDefault();
    setDraftRows((rows) => {
      const idx = rows.findIndex((item) => item.id === row.id);
      if (idx < 0) return rows;
      const baseType = row.entityType || defaultEntityType;
      const baseNote = row.note || "";
      const expanded = lines.map((line, lineIdx) => {
        if (lineIdx === 0) {
          const mergedVal = row.value ? `${row.value}, ${line}` : line;
          const inferred = row.typeTouched ? baseType : inferTypeForText(mergedVal, baseType);
          return { ...row, value: mergedVal, entityType: inferred, allowCrossType: false };
        }
        return makeDraftRow(inferTypeForText(line, baseType), line, baseNote);
      });
      return [...rows.slice(0, idx), ...expanded, ...rows.slice(idx + 1)];
    });
  }

  function toggleOne(id) {
    setSelected((current) => {
      const next = new Set(current);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  function toggleAllOnPage() {
    setSelected((current) => togglePageSelection(current, pageItems));
  }

  function startEdit(item) {
    setEditingId(item.id);
    setEditValue(item.value || "");
    setEditNote(item.note || "");
    setEditType(item.entity_type || defaultEntityType);
  }

  function cancelEdit() {
    setEditingId("");
    setEditValue("");
    setEditNote("");
  }

  async function saveEdit(item) {
    if (!editValue.trim() || editOppositeSameType || editSameDuplicate) return;
    if (isBlacklist) {
      const ok = await onUpdateBlacklist?.(item.id, {
        value: editValue.trim(),
        entity_type: editType,
        note: editNote.trim(),
      });
      if (ok !== false) cancelEdit();
    } else {
      const ok = await onUpdateWhitelist?.(item.id, {
        value: editValue.trim(),
        entity_type: editType,
        note: editNote.trim(),
      });
      if (ok !== false) cancelEdit();
    }
  }

  async function handleSubmitAdd(event) {
    if (event) event.preventDefault();
    if (!preparedEntries.length || hasBlockingRowIssue || busy) return;
    if (isBlacklist) {
      const ok = await onAddBlacklist?.({
        entries: preparedEntries,
        input: preparedEntries.map((item) => item.value).join("\n"),
        entityType: preparedEntries[0].entity_type,
        note: preparedEntries[0].note,
      });
      if (ok !== false) {
        setBlDraftRows([makeDraftRow("PERSON")]);
        setAddOpen(false);
      }
    } else {
      const ok = await onAddWhitelist?.({
        entries: preparedEntries,
        input: preparedEntries.map((item) => item.value).join("\n"),
        entityType: preparedEntries[0].entity_type,
        note: preparedEntries[0].note,
      });
      if (ok !== false) {
        setWlDraftRows([makeDraftRow("ORGANIZATION")]);
        setAddOpen(false);
      }
    }
  }

  async function handleConvertSingleDraftRow(row, targetEntityType) {
    const terms = splitDraftRowValues(row?.value);
    if (!terms.length || busy) return;
    const resolvedType = targetEntityType || row.entityType || defaultEntityType;
    const entriesToConvert = terms.map((val) => ({
      value: val,
      entity_type: resolvedType,
      note: String(row.note || "").trim(),
    }));
    let ok = false;
    if (isBlacklist) {
      ok = (await onConvertToBlacklist?.(entriesToConvert)) !== false;
    } else {
      ok = (await onConvertToWhitelist?.(entriesToConvert)) !== false;
    }
    if (!ok) return;
    setDraftRows((rows) => {
      const remaining = rows.filter((item) => item.id !== row.id);
      if (!remaining.length) {
        setAddOpen(false);
        return [makeDraftRow(defaultEntityType)];
      }
      return remaining;
    });
  }

  function handleBulk(action, ids = [...selected]) {
    if (isBlacklist) {
      return onBulkBlacklist?.(action, ids);
    }
    return onBulkWhitelist?.(action, ids);
  }

  async function handleConvert(targetItems) {
    const list = (Array.isArray(targetItems) ? targetItems : []).filter(Boolean);
    if (!list.length || busy) return;
    if (isBlacklist) {
      await onConvertToWhitelist?.(list);
    } else {
      await onConvertToBlacklist?.(list);
    }
  }

  return (
    <section
      id={isBlacklist ? "settings-blacklist" : "settings-whitelist"}
      className={`personal-settings-card personal-whitelist-card is-open ${isBlacklist ? "mode-blacklist" : "mode-whitelist"}`}
    >
      <span id={isBlacklist ? "settings-whitelist" : "settings-blacklist"} style={{ display: "none" }} />
      <div className="personal-settings-card-head">
        <div className={`personal-settings-card-icon ${isBlacklist ? "is-blacklist" : "is-whitelist"}`}>
          {isBlacklist ? <ShieldAlert size={18} /> : <ShieldCheck size={18} />}
        </div>
        <div>
          <div className="personal-dict-head-top">
            <div className="personal-dict-tabs" role="tablist" aria-label="黑白名单切换">
              <button
                type="button"
                role="tab"
                aria-selected={!isBlacklist}
                className={`personal-dict-tab is-wl${!isBlacklist ? " active" : ""}`}
                onClick={() => {
                  setActiveTab("whitelist");
                  cancelEdit();
                }}
              >
                <ShieldCheck size={14} />
                <span>脱敏白名单</span>
                <em>{`${wlStats.enabled}/${wlStats.total}`}</em>
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={isBlacklist}
                className={`personal-dict-tab is-bl${isBlacklist ? " active" : ""}`}
                onClick={() => {
                  setActiveTab("blacklist");
                  cancelEdit();
                }}
              >
                <ShieldAlert size={14} />
                <span>脱敏黑名单</span>
                <em>{`${blStats.enabled}/${blStats.total}`}</em>
              </button>
            </div>
          </div>
          <p style={{ marginTop: 4 }}>
            {isBlacklist
              ? isDesktop
                ? "启用的内容在本机下全局强制脱敏，不受是否勾选该字段类型影响。"
                : "启用的内容在当前账号下全局强制脱敏，不受是否勾选该字段类型影响。"
              : isDesktop
                ? "启用的内容在本机识别时自动跳过，避免常驻公开词被误脱敏。"
                : "启用的内容在当前账号识别时自动跳过，不影响其他用户。"}
          </p>
        </div>
        <div className="personal-dict-head-actions">
          <button
            type="button"
            className={`personal-dict-add-trigger ${isBlacklist ? "is-blacklist-btn" : "is-whitelist-btn"}${addOpen ? " is-active" : ""}`}
            aria-expanded={addOpen}
            onClick={() => setAddOpen((prev) => !prev)}
          >
            <Plus size={14} />
            <span>{isBlacklist ? "添加黑名单" : "添加白名单"}</span>
          </button>
        </div>
      </div>

      <div className="personal-whitelist-body">
        {addOpen && (
          <form
            className={`personal-dict-add-drawer ${isBlacklist ? "is-blacklist-drawer" : "is-whitelist-drawer"}`}
            onSubmit={handleSubmitAdd}
          >
            <div className="personal-dict-add-drawer-head">
              <div className="personal-dict-add-drawer-title">
                <span className={`personal-dict-mode-pill ${isBlacklist ? "is-bl" : "is-wl"}`}>
                  {isBlacklist ? "黑名单 · 强制脱敏" : "白名单 · 免脱敏"}
                </span>
                <strong>{isBlacklist ? "批量添加脱敏黑名单" : "批量添加脱敏白名单"}</strong>
              </div>
              <button
                type="button"
                className="personal-dict-add-close"
                aria-label="收起添加面板"
                title="收起添加面板"
                onClick={() => setAddOpen(false)}
              >
                <X size={14} />
              </button>
            </div>

            <div className="personal-batch-cols-head" aria-hidden="true">
              <span className="col-idx">#</span>
              <span>{isBlacklist ? "黑名单内容" : "白名单内容"}</span>
              <span>字段类型</span>
              <span>备注（可选）</span>
              {draftRows.length > 1 && <span className="col-del" />}
            </div>

            <div className="personal-batch-rows">
              {draftRows.map((row, idx) => {
                const diag = rowDiagnostics[idx] || { issues: [] };
                return (
                  <div key={row.id} className="personal-batch-row-group">
                    <div
                      className={`personal-batch-row${draftRows.length > 1 ? " has-remove" : ""}`}
                    >
                      <em className="personal-batch-idx">{idx + 1}</em>
                      <input
                        ref={idx === 0 ? addInputRef : undefined}
                        value={row.value}
                        aria-label={isBlacklist ? "黑名单内容" : "白名单内容"}
                        onChange={(event) => handleDraftRowValueChange(row, event.target.value)}
                        onCompositionStart={markImeStart}
                        onCompositionEnd={markImeEnd}
                        onKeyDown={(event) => {
                          if (event.key === "Enter" && isImeComposing(event)) {
                            event.preventDefault();
                            event.stopPropagation();
                          }
                        }}
                        onPaste={(event) => handlePasteIntoRow(event, row)}
                        placeholder={
                          isBlacklist
                            ? "例如：海鸥九号；多条用逗号分隔"
                            : "例如：中华人民共和国；多条用逗号分隔"
                        }
                      />
                      <div className="personal-blacklist-type-field">
                        <TypeMenu
                          compact
                          value={row.entityType}
                          options={typeOptions}
                          recommendedTypes={recommendTypesForText(row.value, row.entityType)}
                          onCreateCustomType={onCreateCustomType}
                          onChange={(nextType) =>
                            updateDraftRow(row.id, {
                              entityType: nextType,
                              typeTouched: true,
                              allowCrossType: false,
                            })
                          }
                          label="字段类型"
                        />
                      </div>
                      <input
                        value={row.note}
                        aria-label="备注（可选）"
                        onChange={(event) => updateDraftRow(row.id, { note: event.target.value })}
                        onCompositionStart={markImeStart}
                        onCompositionEnd={markImeEnd}
                        onKeyDown={(event) => {
                          if (event.key === "Enter" && isImeComposing(event)) {
                            event.preventDefault();
                            event.stopPropagation();
                          }
                        }}
                        maxLength={255}
                        placeholder={
                          isBlacklist
                            ? "原因或适用范围，如：保密代号"
                            : "跳过原因或范围，如：公开主体"
                        }
                      />
                      {draftRows.length > 1 && (
                        <button
                          type="button"
                          className="personal-batch-row-remove"
                          title="删除此行"
                          aria-label="删除此行"
                          onClick={() => removeDraftRow(row.id)}
                        >
                          <X size={13} />
                        </button>
                      )}
                    </div>

                    {diag.issues.length > 0 && (
                      <div className="personal-batch-row-feedback-list">
                        {diag.issues.map((issue, issueIdx) => (
                          <div
                            key={`${issue.kind}-${issue.term}-${issueIdx}`}
                            className={`personal-batch-row-feedback is-${issue.level}`}
                            role={issue.level === "error" || issue.level === "warning" ? "alert" : "status"}
                          >
                            <div className="personal-dict-conflict-text">
                              {(issue.level === "error" || issue.level === "warning") && (
                                <ShieldAlert size={13} />
                              )}
                              {issue.level === "ok" && <Check size={13} />}
                              <span>
                                {issue.kind === "batch-duplicate"
                                  ? `与第 ${issue.prevRowIndex} 行的「${issue.term}（${issue.typeLabel}）」内容及类型重复，请修改或删除此行。`
                                  : issue.kind === "opposite-same-type"
                                    ? isBlacklist
                                      ? `冲突：「${issue.term}」在脱敏白名单中已存在且同为「${issue.typeLabel}」，相同内容与类型不能同时存在于黑白名单。`
                                      : `冲突：「${issue.term}」在脱敏黑名单中已存在且同为「${issue.typeLabel}」，相同内容与类型不能同时存在于黑白名单。`
                                    : issue.kind === "opposite-diff-type"
                                      ? isBlacklist
                                        ? `同名不同类型提示：脱敏白名单中已有「${issue.term}」，但类型为「${issue.oppositeTypeLabel}」（当前行选择为「${issue.typeLabel}」）。`
                                        : `同名不同类型提示：脱敏黑名单中已有「${issue.term}」，但类型为「${issue.oppositeTypeLabel}」（当前行选择为「${issue.typeLabel}」）。`
                                      : issue.kind === "opposite-diff-type-confirmed"
                                        ? `已确认：「${issue.term}（${issue.typeLabel}）」将与对侧名单中的「${issue.term}（${issue.oppositeTypeLabel}）」按不同类型共存。`
                                        : issue.kind === "same-list-same-type"
                                          ? `提示：当前名单已存在「${issue.term}（${issue.typeLabel}）」，提交后将更新其备注并保持启用。`
                                          : `提示：当前名单已有「${issue.term}（${issue.existingTypeLabel}）」，提交后将新增「${issue.typeLabel}」类型的同名记录。`}
                              </span>
                            </div>

                            {issue.kind === "opposite-same-type" &&
                              (isBlacklist ? onConvertToBlacklist : onConvertToWhitelist) && (
                                <div className="personal-batch-row-feedback-actions">
                                  <button
                                    type="button"
                                    className={`personal-convert-btn ${isBlacklist ? "is-to-blacklist" : "is-to-whitelist"}`}
                                    disabled={busy}
                                    onClick={() => handleConvertSingleDraftRow(row, issue.entityType)}
                                  >
                                    <ArrowLeftRight size={12} />
                                    <span>
                                      {isBlacklist ? "从白名单移出并转为黑名单" : "从黑名单移出并转为白名单"}
                                    </span>
                                  </button>
                                </div>
                              )}

                            {issue.kind === "opposite-diff-type" && (
                              <div className="personal-batch-row-feedback-actions">
                                {(isBlacklist ? onConvertToBlacklist : onConvertToWhitelist) && (
                                  <button
                                    type="button"
                                    className={`personal-convert-btn ${isBlacklist ? "is-to-blacklist" : "is-to-whitelist"}`}
                                    disabled={busy}
                                    onClick={() => handleConvertSingleDraftRow(row, issue.oppositeType)}
                                  >
                                    <ArrowLeftRight size={12} />
                                    <span>
                                      {isBlacklist
                                        ? `按「${issue.oppositeTypeLabel}」从白名单转入黑名单`
                                        : `按「${issue.oppositeTypeLabel}」从黑名单转入白名单`}
                                    </span>
                                  </button>
                                )}
                                <button
                                  type="button"
                                  className="personal-coexist-btn"
                                  disabled={busy}
                                  onClick={() => updateDraftRow(row.id, { allowCrossType: true })}
                                >
                                  <Check size={12} />
                                  <span>允许按不同类型共存</span>
                                </button>
                              </div>
                            )}
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                );
              })}
            </div>

            <div className="personal-dict-add-footer">
              <button
                type="button"
                className="personal-batch-add-row-btn"
                onClick={addDraftRow}
              >
                <Plus size={13} />
                <span>新增一行</span>
              </button>

              <div className="personal-dict-add-btns">
                <button
                  type="button"
                  className="personal-dict-cancel-btn"
                  onClick={() => setAddOpen(false)}
                >
                  取消
                </button>
                <button
                  type="submit"
                  className={`personal-dict-submit-btn ${isBlacklist ? "is-bl" : "is-wl"}`}
                  disabled={busy || !preparedEntries.length || hasBlockingRowIssue}
                  title={
                    hasBlockingRowIssue
                      ? "请先按每行下方的提示处理冲突或确认不同类型共存"
                      : undefined
                  }
                >
                  <ListPlus size={15} />
                  <span>{isBlacklist ? "添加到黑名单" : "添加到白名单"}</span>
                  {preparedEntries.length > 1 && <em>{preparedEntries.length}</em>}
                </button>
              </div>
            </div>
          </form>
        )}

        <div className="personal-whitelist-toolbar">
          <label className="personal-select-all" title="全选或取消全选当前页条目">
            <input
              type="checkbox"
              checked={allPageSelected}
              disabled={!pageItems.length}
              onChange={toggleAllOnPage}
              aria-label="全选本页"
            />
            <span>全选</span>
          </label>

          <div className="personal-search-box">
            <Search size={13} className="personal-search-icon" aria-hidden="true" />
            <input
              type="search"
              value={query}
              onChange={(event) => {
                setQuery(event.target.value);
                setPage(1);
              }}
              placeholder={isBlacklist ? "搜索黑名单内容、字段类型或备注" : "搜索白名单内容、字段类型或备注"}
            />
            {query.trim() && (
              <button
                type="button"
                className="personal-search-clear"
                aria-label="清空搜索"
                title="清空搜索"
                onClick={() => {
                  setQuery("");
                  setPage(1);
                }}
              >
                <X size={12} />
              </button>
            )}
          </div>

          <div className={`personal-type-filter${hasTypeFilter ? " is-filtered" : ""}`}>
            <TypeMenu
              compact
              multiple
              value={typeFilter}
              options={filterTypeOptions}
              optionCounts={filterOptionCounts}
              label="按字段类型筛选"
              onChange={(nextType) => {
                setTypeFilter(nextType);
                setPage(1);
              }}
            />
          </div>

          <div className="personal-status-pills" role="group" aria-label="状态筛选">
            {[
              ["all", `全部 ${stats.total}`],
              ["enabled", `已启用 ${stats.enabled}`],
              ["disabled", `已停用 ${stats.disabled}`],
            ].map(([key, label]) => (
              <button
                key={key}
                type="button"
                className={`personal-status-pill${statusFilter === key ? " active" : ""}`}
                onClick={() => {
                  setStatusFilter(key);
                  setPage(1);
                }}
              >
                {label}
              </button>
            ))}
          </div>

          {selected.size > 0 && (
            <div className="personal-bulk-actions">
              <small>{`已选 ${selected.size} 条`}</small>
              <button
                type="button"
                className="personal-enable-btn"
                disabled={busy}
                onClick={() => handleBulk("enable")}
              >
                启用
              </button>
              <button
                type="button"
                className="personal-disable-btn"
                disabled={busy}
                onClick={() => handleBulk("disable")}
              >
                停用
              </button>
              {(isBlacklist ? onConvertToWhitelist : onConvertToBlacklist) && (
                <button
                  type="button"
                  className={`personal-convert-btn ${isBlacklist ? "is-to-whitelist" : "is-to-blacklist"}`}
                  disabled={busy}
                  onClick={() => handleConvert(allItems.filter((item) => selected.has(item.id)))}
                >
                  <ArrowLeftRight size={12} />
                  {isBlacklist ? "转为白名单" : "转为黑名单"}
                </button>
              )}
              <button
                type="button"
                className="danger"
                disabled={busy}
                onClick={async () => {
                  const ids = [...selected];
                  if (!ids.length) return;
                  const ok = await askConfirm({
                    title: isBlacklist ? "批量删除黑名单" : "批量删除白名单",
                    message: isBlacklist
                      ? `确定批量删除所选的 ${ids.length} 条黑名单词条吗？删除后将不再全局强制脱敏这些词条。`
                      : `确定批量删除所选的 ${ids.length} 条白名单词条吗？删除后再次识别到这些词条将会重新脱敏。`,
                    confirmText: `确认删除 (${ids.length})`,
                    cancelText: "取消",
                    tone: "danger",
                  });
                  if (ok) void handleBulk("delete", ids);
                }}
              >
                删除
              </button>
            </div>
          )}
        </div>

        <div className="personal-whitelist-list">
          {pageItems.length ? (
            pageItems.map((item) => {
              const isEditing = editingId === item.id;
              const itemTypeLabel =
                item.field_name || entityLabel(item.entity_type || defaultEntityType);
              if (isEditing) {
                return (
                  <div className="personal-whitelist-row is-editing" key={item.id}>
                    <input
                      type="checkbox"
                      checked={selected.has(item.id)}
                      onChange={() => toggleOne(item.id)}
                      aria-label={`选择 ${item.value}`}
                    />
                    <div className="personal-inline-edit-fields">
                      <input
                        value={editValue}
                        onChange={(e) => setEditValue(e.target.value)}
                        placeholder="词条内容"
                        aria-label="编辑词条内容"
                      />
                      <TypeMenu
                        compact
                        value={editType}
                        options={typeOptions}
                        recommendedTypes={recommendTypesForText(editValue, editType)}
                        onCreateCustomType={onCreateCustomType}
                        onChange={setEditType}
                        label="字段类型"
                      />
                      <input
                        value={editNote}
                        onChange={(e) => setEditNote(e.target.value)}
                        placeholder="备注（可选）"
                        aria-label="编辑备注"
                      />
                    </div>
                    <button
                      type="button"
                      className="primary-action"
                      disabled={busy || !editValue.trim() || Boolean(editOppositeSameType || editSameDuplicate)}
                      title={
                        editOppositeSameType
                          ? isBlacklist
                            ? "该词条及相同类型已在脱敏白名单中，不能保存为冲突内容"
                            : "该词条及相同类型已在脱敏黑名单中，不能保存为冲突内容"
                          : editSameDuplicate
                            ? "当前名单中已存在相同内容与类型的词条"
                            : undefined
                      }
                      onClick={() => saveEdit(item)}
                    >
                      <Check size={13} />
                      保存
                    </button>
                    <button type="button" disabled={busy} onClick={cancelEdit}>
                      取消
                    </button>
                    {(editOppositeSameType || editSameDuplicate) && (
                      <small className="personal-inline-edit-error" role="alert">
                        {editOppositeSameType
                          ? isBlacklist
                            ? `冲突：「${editValue.trim()}（${resolveTypeLabel(editType)}）」已在脱敏白名单中，相同内容与类型不能共存`
                            : `冲突：「${editValue.trim()}（${resolveTypeLabel(editType)}）」已在脱敏黑名单中，相同内容与类型不能共存`
                          : `「${editValue.trim()}（${resolveTypeLabel(editType)}）」在当前名单中已存在`}
                      </small>
                    )}
                    {!editOppositeSameType && !editSameDuplicate && editOppositeDiffType && (
                      <small className="personal-inline-edit-warning" role="status">
                        {isBlacklist
                          ? `提示：脱敏白名单中已有「${editValue.trim()}（${resolveTypeLabel(editOppositeDiffType.entity_type || oppositeDefaultType)}）」，保存后将按不同类型共存`
                          : `提示：脱敏黑名单中已有「${editValue.trim()}（${resolveTypeLabel(editOppositeDiffType.entity_type || oppositeDefaultType)}）」，保存后将按不同类型共存`}
                      </small>
                    )}
                  </div>
                );
              }

              return (
                <div className="personal-whitelist-row" key={item.id}>
                  <input
                    type="checkbox"
                    checked={selected.has(item.id)}
                    onChange={() => toggleOne(item.id)}
                    aria-label={`选择 ${item.value}`}
                  />
                  <div>
                    <strong title={item.value}>
                      {item.value}
                      <em className={`personal-blacklist-badge${isBlacklist ? " is-blacklist-badge" : " is-whitelist-badge"}`}>
                        {itemTypeLabel}
                      </em>
                    </strong>
                    <small title={item.note || ""}>{item.note || "无备注"}</small>
                  </div>
                  <span className={item.enabled ? "enabled" : "disabled"}>
                    {item.enabled ? "已启用" : "已停用"}
                  </span>
                  <button
                    type="button"
                    disabled={busy}
                    title={`编辑 ${item.value}`}
                    onClick={() => startEdit(item)}
                  >
                    <Pencil size={12} />
                  </button>
                  {(isBlacklist ? onConvertToWhitelist : onConvertToBlacklist) && (
                    <button
                      type="button"
                      className={`personal-convert-btn ${isBlacklist ? "is-to-whitelist" : "is-to-blacklist"}`}
                      disabled={busy}
                      title={
                        isBlacklist
                          ? `将「${item.value}」转为白名单（全局跳过不脱敏）`
                          : `将「${item.value}」转为黑名单（全局强制脱敏）`
                      }
                      onClick={() => handleConvert([item])}
                    >
                      <ArrowLeftRight size={12} />
                      {isBlacklist ? "转白名单" : "转黑名单"}
                    </button>
                  )}
                  <button
                    type="button"
                    className={item.enabled ? "personal-disable-btn" : "personal-enable-btn"}
                    disabled={busy}
                    onClick={() => handleBulk(item.enabled ? "disable" : "enable", [item.id])}
                  >
                    {item.enabled ? "停用" : "启用"}
                  </button>
                  <button
                    type="button"
                    className="icon-button danger"
                    title={`删除 ${item.value}`}
                    disabled={busy}
                    onClick={async () => {
                      const ok = await askConfirm({
                        title: isBlacklist ? "删除黑名单" : "删除白名单",
                        message: isBlacklist
                          ? `确定删除黑名单“${item.value}”？之后将不再强制脱敏该词。`
                          : `确定删除白名单“${item.value}”？之后再识别到它会重新脱敏。`,
                        confirmText: "删除",
                        tone: "danger",
                      });
                      if (ok) void handleBulk("delete", [item.id]);
                    }}
                  >
                    <Trash2 size={14} />
                  </button>
                </div>
              );
            })
          ) : (
            <div className="personal-settings-empty">
              {loading
                ? isBlacklist
                  ? "正在加载黑名单…"
                  : "正在加载白名单…"
                : isFiltering
                  ? isBlacklist
                    ? "没有匹配的黑名单"
                    : "没有匹配的白名单"
                  : isBlacklist
                    ? "还没有黑名单内容"
                    : "还没有白名单内容"}
            </div>
          )}
        </div>

        {allItems.length > 0 && (
          <div className="personal-pagination" role="navigation" aria-label="黑白名单分页">
            <span className="personal-pagination-info">
              {isFiltering
                ? `匹配 ${visibleItems.length} / ${allItems.length}`
                : `共 ${allItems.length} 条 · 第 ${currentPage}/${pageCount} 页`}
            </span>
            <div className="personal-pagination-controls">
              <button
                type="button"
                disabled={currentPage <= 1}
                onClick={() => setPage((value) => Math.max(1, value - 1))}
                aria-label="上一页"
                title="上一页"
              >
                <ChevronLeft size={14} />
              </button>
              <span>
                {currentPage} / {pageCount}
              </span>
              <button
                type="button"
                disabled={currentPage >= pageCount}
                onClick={() => setPage((value) => Math.min(pageCount, value + 1))}
                aria-label="下一页"
                title="下一页"
              >
                <ChevronRight size={14} />
              </button>
            </div>
          </div>
        )}
      </div>
    </section>
  );
}
