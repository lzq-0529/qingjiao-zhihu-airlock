import { useEffect, useMemo, useState } from "react";
import { createPortal } from "react-dom";
import { ChevronDown, Pencil, Plus, Search, Trash2, X } from "lucide-react";
import { useConfirm, useToast } from "./ui";
import { REDACTION_MODE_OPTIONS } from "../features/review/redaction-mode";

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

function splitCustomTerms(raw) {
  return Array.from(
    new Set(
      String(raw || "")
        .split(/[\r\n,，;；、|]+/)
        .map((item) => item.trim())
        .filter((item) => item && item.length <= 120)
    )
  );
}
import {
  LOGO_SUBTYPES,
  QRCODE_SUBTYPES,
  SEAL_SUBTYPES,
  SIGNATURE_SUBTYPES,
  isSubtypeToken,
  selectedTypeCount,
  subtypeToken,
} from "../features/workbench/workbench-config";

export { isSubtypeToken, selectedTypeCount, subtypeToken };

const TYPE_GROUPS = [
  ["number", "号码类敏感信息"],
  ["proper_noun", "专有名词"],
  ["geo_time", "地理与时间信息"],
  ["extension", "扩展类型"],
];

// A pane header can be narrower than the menu, and the pane clips overflow:
// float the menu at the trigger's screen position, kept inside the window.
function floatingMenuStyle(anchor) {
  const vw = window.innerWidth;
  const vh = window.innerHeight;
  const width = Math.max(1, Math.min(392, vw - 16));
  const left = Math.min(Math.max(8, anchor.right - width), vw - width - 8);
  const spaceBelow = vh - anchor.bottom - 52;
  const spaceAbove = anchor.top - 16;
  const openUp = spaceBelow < 220 && spaceAbove >= 48 && spaceAbove > spaceBelow;
  if (openUp) {
    return {
      position: "fixed",
      top: "auto",
      bottom: Math.max(8, vh - anchor.top + 6),
      left,
      right: "auto",
      width,
      boxSizing: "border-box",
      maxHeight: Math.max(48, Math.min(480, spaceAbove - 6)),
      zIndex: 90,
    };
  }
  const top = Math.max(8, Math.min(anchor.bottom + 6, vh - 56));
  return {
    position: "fixed",
    top,
    left,
    right: "auto",
    width,
    boxSizing: "border-box",
    maxHeight: Math.max(48, Math.min(480, vh - top - 8)),
    zIndex: 90,
  };
}

export function EntityTypePickerMenu({
  types,
  entityTypes,
  extraRuleIds,
  catalogRules,
  onToggleType,
  onToggleAll,
  onToggleExtra,
  onToggleSubtype = null,
  onCreateCustomType = null,
  onUpdateCustomTypeExamples = null,
  onDeleteCustomType = null,
  outputRules = null,
  defaultOutputMode = "placeholder",
  onOutputRuleChange = null,
  onDefaultOutputModeChange = null,
  onSaveMyDefaults = null,
  onRestoreMyDefaults = null,
  onRestoreFactoryDefaults = null,
  outputBusy = false,
  embedded = false,
  regionTools = null,
  anchor = null,
  menuRef = null,
}) {
  const askConfirm = useConfirm();
  const toast = useToast();
  const canManageFieldSchema = Boolean(embedded);
  const showOutputControls = !embedded && Boolean(onDefaultOutputModeChange);
  const [query, setQuery] = useState("");
  const [openTypes, setOpenTypes] = useState(() => new Set());
  const [collapsedGroups, setCollapsedGroups] = useState(() => new Set());
  const [creatingCustom, setCreatingCustom] = useState(false);
  const [newCustomName, setNewCustomName] = useState("");
  const [newCustomNote, setNewCustomNote] = useState("");
  const [editingCustomId, setEditingCustomId] = useState("");
  const [editCustomName, setEditCustomName] = useState("");
  const [editCustomNote, setEditCustomNote] = useState("");
  const [customBusy, setCustomBusy] = useState(false);
  const [termDrafts, setTermDrafts] = useState({});
  const [selectedTermsByType, setSelectedTermsByType] = useState({});
  const extraByType = useMemo(() => {
    const grouped = new Map();
    for (const rule of catalogRules) {
      const list = grouped.get(rule.entity_type) || [];
      list.push(rule);
      grouped.set(rule.entity_type, list);
    }
    return grouped;
  }, [catalogRules]);

  const filteredTypes = useMemo(() => {
    const needle = query.trim().toLowerCase();
    if (!needle) return types;
    return types.filter((type) => {
      const extras = extraByType.get(type.id) || [];
      const hay = [
        type.id,
        type.label,
        type.hint,
        ...(type.examples || []),
        ...(type.subtypes || []).flatMap((sub) => [sub.label, sub.example]),
        ...extras.flatMap((rule) => [rule.title, rule.keywords, ...(rule.examples || [])]),
      ]
        .join(" ")
        .toLowerCase();
      return hay.includes(needle);
    });
  }, [types, extraByType, query]);

  const customTypesInList = useMemo(
    () => filteredTypes.filter((type) => type.custom || String(type.group || "").startsWith("custom:")),
    [filteredTypes]
  );
  const builtInFilteredTypes = useMemo(
    () => filteredTypes.filter((type) => !(type.custom || String(type.group || "").startsWith("custom:"))),
    [filteredTypes]
  );
  const groupDefinitions = [
    ...TYPE_GROUPS.filter(([id]) => id !== "extension"),
    ...TYPE_GROUPS.filter(([id]) => id === "extension"),
  ];
  const groupedTypes = groupDefinitions
    .map(([id, title]) => ({
      id,
      title,
      types: builtInFilteredTypes.filter((type) => (type.group || (type.extension ? "extension" : "proper_noun")) === id),
    }))
    .filter((group) => group.types.length);
  const showCustomSection = Boolean(
    customTypesInList.length > 0
    || (onCreateCustomType && (!query.trim() || "自定义字段 自定义类型".includes(query.trim())))
  );
  const allSelected =
    types.length > 0
    && types.every((type) => entityTypes.includes(type.id))
    && !entityTypes.some(isSubtypeToken)
    && (
      !regionTools
      || (
        regionTools.selected
        && (regionTools.signatureSelected ?? true)
        && (regionTools.qrcodeSelected ?? true)
        && (regionTools.logoSelected ?? true)
      )
    );

  const needle = query.trim().toLowerCase();
  const showSealRegion = Boolean(
    regionTools
    && (
      !needle
      || ["页面区域", "印章", "签章", "盖章", "SEAL", ...SEAL_SUBTYPES.flatMap((s) => [s.label, s.example])]
        .join(" ")
        .toLowerCase()
        .includes(needle)
    )
  );
  const showSignatureRegion = Boolean(
    regionTools?.onToggleSignature
    && (
      !needle
      || ["页面区域", "手写签名", "签字", "签名", "SIGNATURE", ...SIGNATURE_SUBTYPES.flatMap((s) => [s.label, s.example])]
        .join(" ")
        .toLowerCase()
        .includes(needle)
    )
  );
  const showQrcodeRegion = Boolean(
    regionTools?.onToggleQrcode
    && (
      !needle
      || ["页面区域", "二维码", "条码", "条形码", "扫码", "QRCODE", ...QRCODE_SUBTYPES.flatMap((s) => [s.label, s.example])]
        .join(" ")
        .toLowerCase()
        .includes(needle)
    )
  );
  const showLogoRegion = Boolean(
    regionTools?.onToggleLogo
    && (
      !needle
      || ["页面区域", "企业", "Logo", "商标", "徽标", "图标", "图形", ...LOGO_SUBTYPES.flatMap((s) => [s.label, s.example])]
        .join(" ")
        .toLowerCase()
        .includes(needle)
    )
  );
  const sealExpanded = openTypes.has("REGION_SEAL") || Boolean(needle && showSealRegion);
  const signatureExpanded = openTypes.has("REGION_SIGNATURE") || Boolean(needle && showSignatureRegion);
  const qrcodeExpanded = openTypes.has("REGION_QRCODE") || Boolean(needle && showQrcodeRegion);
  const logoExpanded = openTypes.has("REGION_LOGO") || Boolean(needle && showLogoRegion);

  function toggleOpen(typeId) {
    setOpenTypes((current) => {
      const next = new Set(current);
      if (next.has(typeId)) next.delete(typeId);
      else next.add(typeId);
      return next;
    });
  }

  function toggleGroupCollapse(groupId) {
    setCollapsedGroups((current) => {
      const next = new Set(current);
      if (next.has(groupId)) next.delete(groupId);
      else next.add(groupId);
      return next;
    });
  }

  const customCollapsed = !needle && !creatingCustom && collapsedGroups.has("custom");
  const regionCollapsed = !needle && collapsedGroups.has("region");
  const regionTotalCount =
    (showSealRegion ? 1 : 0)
    + (showSignatureRegion ? 1 : 0)
    + (showQrcodeRegion ? 1 : 0)
    + (showLogoRegion ? 1 : 0);
  const regionSelectedCount =
    (showSealRegion && regionTools?.selected ? 1 : 0)
    + (showSignatureRegion && (regionTools?.signatureSelected ?? true) ? 1 : 0)
    + (showQrcodeRegion && (regionTools?.qrcodeSelected ?? true) ? 1 : 0)
    + (showLogoRegion && (regionTools?.logoSelected ?? true) ? 1 : 0);
  const customSelectedCount = customTypesInList.filter((type) => entityTypes.includes(type.id)).length;

  async function submitCreateCustomType(event) {
    event?.preventDefault?.();
    if (!onCreateCustomType || customBusy) return;
    const cleanName = newCustomName.trim();
    if (!cleanName) return;
    const cleanNote = newCustomNote.trim();
    setCustomBusy(true);
    try {
      const code = await onCreateCustomType(cleanName, { definition: cleanNote });
      if (code) {
        setNewCustomName("");
        setNewCustomNote("");
        setCreatingCustom(false);
        setOpenTypes((current) => {
          const next = new Set(current);
          next.add(code);
          return next;
        });
      }
    } finally {
      setCustomBusy(false);
    }
  }

  function startEditCustomType(type) {
    setEditingCustomId(type.id);
    setEditCustomName(type.label || "");
    setEditCustomNote(type.hint || "");
    setOpenTypes((current) => {
      const next = new Set(current);
      next.add(type.id);
      return next;
    });
  }

  async function submitEditCustomType(type) {
    if (!onUpdateCustomTypeExamples || customBusy) return;
    const cleanName = editCustomName.trim();
    if (!cleanName) return;
    setCustomBusy(true);
    try {
      const ok = await onUpdateCustomTypeExamples(type.customId || type.id, {
        name: cleanName,
        definition: editCustomNote.trim(),
      });
      if (ok !== false) {
        setEditingCustomId("");
      }
    } finally {
      setCustomBusy(false);
    }
  }

  async function addCustomTerm(type, rawOverride) {
    if (!onUpdateCustomTypeExamples || customBusy) return;
    const draft = String(rawOverride ?? termDrafts[type.id] ?? "").trim();
    const incoming = splitCustomTerms(draft);
    if (!incoming.length) return;
    const current = Array.isArray(type.examples) ? type.examples : [];
    const currentLower = new Set(current.map((item) => String(item).trim().toLowerCase()));
    const newTerms = incoming.filter(
      (item) => !currentLower.has(String(item).trim().toLowerCase())
    );
    if (newTerms.length === 0) {
      toast?.({
        message:
          incoming.length === 1
            ? `词条「${incoming[0]}」已存在，请继续输入完整内容后再按回车添加。`
            : "输入的词条已存在，无需重复添加。",
        tone: "warning",
      });
      return;
    }
    const merged = [...current, ...newTerms];
    setCustomBusy(true);
    try {
      const ok = await onUpdateCustomTypeExamples(type.customId || type.id, merged);
      if (ok !== false) {
        setTermDrafts((prev) => {
          const latest = String(prev[type.id] || "");
          if (latest.trim() === draft) {
            return { ...prev, [type.id]: "" };
          }
          if (latest.startsWith(draft)) {
            return {
              ...prev,
              [type.id]: latest.slice(draft.length).replace(/^[\s,，;；、|]+/, ""),
            };
          }
          return { ...prev, [type.id]: "" };
        });
      }
    } finally {
      setCustomBusy(false);
    }
  }

  function toggleSelectTerm(typeId, term) {
    setSelectedTermsByType((prev) => {
      const current = Array.isArray(prev[typeId]) ? prev[typeId] : [];
      const next = current.includes(term)
        ? current.filter((item) => item !== term)
        : [...current, term];
      return { ...prev, [typeId]: next };
    });
  }

  function toggleSelectAllTerms(typeId, examples) {
    setSelectedTermsByType((prev) => {
      const current = (Array.isArray(prev[typeId]) ? prev[typeId] : []).filter((item) =>
        examples.includes(item)
      );
      const next = current.length === examples.length ? [] : [...examples];
      return { ...prev, [typeId]: next };
    });
  }

  async function removeCustomTerm(type, termToRemove) {
    if (!onUpdateCustomTypeExamples || customBusy) return;
    const ok = await askConfirm({
      title: "删除自定义词条",
      message: `确定从自定义字段「${type.label}」中删除词条「${termToRemove}」吗？删除后将不再按该词条自动匹配脱敏。`,
      confirmText: "确认删除",
      cancelText: "取消",
      tone: "danger",
    });
    if (!ok) return;
    const current = Array.isArray(type.examples) ? type.examples : [];
    const next = current.filter((item) => item !== termToRemove);
    setCustomBusy(true);
    try {
      const saved = await onUpdateCustomTypeExamples(type.customId || type.id, next);
      if (saved !== false) {
        setSelectedTermsByType((prev) => ({
          ...prev,
          [type.id]: (prev[type.id] || []).filter((item) => item !== termToRemove),
        }));
      }
    } finally {
      setCustomBusy(false);
    }
  }

  async function removeCustomTermsBatch(type, termsToRemove) {
    if (!onUpdateCustomTypeExamples || customBusy || !Array.isArray(termsToRemove) || !termsToRemove.length) {
      return;
    }
    const preview = termsToRemove
      .slice(0, 5)
      .map((item) => `「${item}」`)
      .join("、");
    const suffix =
      termsToRemove.length > 5
        ? ` 等 ${termsToRemove.length} 个词条`
        : termsToRemove.length > 1
          ? `（共 ${termsToRemove.length} 个词条）`
          : "";
    const ok = await askConfirm({
      title: "批量删除自定义词条",
      message: `确定从自定义字段「${type.label}」中删除所选词条 ${preview}${suffix}吗？删除后将不再按这些词条自动匹配脱敏。`,
      confirmText: `确认删除 (${termsToRemove.length})`,
      cancelText: "取消",
      tone: "danger",
    });
    if (!ok) return;
    const removeSet = new Set(termsToRemove);
    const current = Array.isArray(type.examples) ? type.examples : [];
    const next = current.filter((item) => !removeSet.has(item));
    setCustomBusy(true);
    try {
      const saved = await onUpdateCustomTypeExamples(type.customId || type.id, next);
      if (saved !== false) {
        setSelectedTermsByType((prev) => ({ ...prev, [type.id]: [] }));
      }
    } finally {
      setCustomBusy(false);
    }
  }

  async function handleDeleteCustomField(type) {
    if (!canManageFieldSchema || !onDeleteCustomType || customBusy) return;
    const examples = Array.isArray(type.examples) ? type.examples : [];
    if (examples.length > 0) {
      setOpenTypes((current) => {
        const next = new Set(current);
        next.add(type.id);
        return next;
      });
      await askConfirm({
        title: "无法删除自定义字段",
        message: `自定义字段「${type.label}」下包含 ${examples.length} 个词条，禁止直接删除。请先删除或批量清空该字段下的全部词条，再删除该自定义字段。`,
        confirmText: "我知道了",
        cancelText: null,
        tone: "warning",
      });
      return;
    }
    const ok = await askConfirm({
      title: "删除自定义字段",
      message: `确定删除自定义字段「${type.label}」吗？删除后该自定义字段配置将无法恢复。`,
      confirmText: "确认删除",
      cancelText: "取消",
      tone: "danger",
    });
    if (!ok) return;
    setCustomBusy(true);
    try {
      await onDeleteCustomType(type);
    } finally {
      setCustomBusy(false);
    }
  }

  const menuNode = (
    <div
      ref={menuRef}
      className={`entity-type-menu${embedded ? " is-embedded" : ""}`}
      role="menu"
      style={anchor && !embedded ? floatingMenuStyle(anchor) : undefined}
    >
      {showOutputControls && (
        <div className="entity-settings-section">
          <div className="entity-settings-head">
            <small>文章脱敏形式</small>
          </div>
          <div className="entity-mode-segmented" role="radiogroup" aria-label="文章脱敏形式">
            {REDACTION_MODE_OPTIONS.map((option) => {
              const active = defaultOutputMode === option.value;
              return (
                <button
                  key={option.value}
                  type="button"
                  role="radio"
                  aria-checked={active}
                  disabled={outputBusy || !onDefaultOutputModeChange}
                  className={`entity-mode-seg-btn${active ? " active" : ""}`}
                  onClick={() => onDefaultOutputModeChange?.(option.value)}
                  title={option.hint}
                >
                  <strong>{option.uploadLabel}</strong>
                  <em className={option.restorable ? "is-restorable" : "is-irreversible"}>
                    {option.restorable ? "可还原" : "不可还原"}
                  </em>
                </button>
              );
            })}
          </div>
        </div>
      )}
      {showOutputControls && (
        <div className="entity-fields-header">
          <small>脱敏字段</small>
        </div>
      )}
      <label className="entity-type-search">
        <Search size={13} />
        <input
          type="search"
          name="entity-type-search"
          autoComplete="off"
          autoCorrect="off"
          autoCapitalize="off"
          spellCheck={false}
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          placeholder="搜索类型或写法，如印章、手写签名、车牌、单价"
          autoFocus={!embedded}
        />
      </label>
      <label className="entity-type-option all">
        <input type="checkbox" checked={allSelected} onChange={onToggleAll} />
        全选类型
      </label>
      {showCustomSection && (
        <div className={`entity-type-group entity-custom-group is-top${customCollapsed ? " is-collapsed" : ""}`}>
          <div className="entity-custom-group-head">
            <button
              type="button"
              className={`entity-group-toggle${customCollapsed ? " is-collapsed" : ""}`}
              aria-expanded={!customCollapsed}
              onClick={() => toggleGroupCollapse("custom")}
            >
              <ChevronDown size={13} className="entity-group-chevron" />
              <small>自定义字段</small>
              <em className="entity-group-count">{`${customSelectedCount}/${customTypesInList.length}`}</em>
            </button>
            {onCreateCustomType && (
              <button
                type="button"
                className="entity-custom-add-btn"
                onClick={() => {
                  setCollapsedGroups((current) => {
                    if (!current.has("custom")) return current;
                    const next = new Set(current);
                    next.delete("custom");
                    return next;
                  });
                  setCreatingCustom((value) => !value);
                }}
              >
                {!creatingCustom && <Plus size={12} />}
                {creatingCustom ? "收起" : "新增自定义字段"}
              </button>
            )}
          </div>
          {!customCollapsed && (
            <>
              {creatingCustom && onCreateCustomType && (
                <div className="entity-custom-create-form">
                  <div className="entity-custom-create-row">
                    <input
                      type="text"
                      className="entity-custom-name-input"
                      value={newCustomName}
                      onChange={(event) => setNewCustomName(event.target.value)}
                      onCompositionStart={markImeStart}
                      onCompositionEnd={markImeEnd}
                      placeholder="字段名称，如：内部代号"
                      maxLength={40}
                      onKeyDown={(event) => {
                        if (event.key === "Enter" && !isImeComposing(event)) {
                          event.preventDefault();
                          void submitCreateCustomType(event);
                        }
                      }}
                    />
                    <input
                      type="text"
                      className="entity-custom-note-input"
                      value={newCustomNote}
                      onChange={(event) => setNewCustomNote(event.target.value)}
                      onCompositionStart={markImeStart}
                      onCompositionEnd={markImeEnd}
                      placeholder="备注说明（选填）"
                      maxLength={120}
                      onKeyDown={(event) => {
                        if (event.key === "Enter" && !isImeComposing(event)) {
                          event.preventDefault();
                          void submitCreateCustomType(event);
                        }
                      }}
                    />
                  </div>
                  <div className="entity-custom-create-foot">
                    <div className="entity-custom-create-btns">
                      <button
                        type="button"
                        className="ghost-btn entity-custom-cancel-btn"
                        onClick={() => {
                          setCreatingCustom(false);
                          setNewCustomName("");
                          setNewCustomNote("");
                        }}
                      >
                        取消
                      </button>
                      <button
                        type="button"
                        className="primary-action entity-custom-submit-btn"
                        disabled={customBusy || !newCustomName.trim()}
                        onClick={submitCreateCustomType}
                      >
                        创建字段
                      </button>
                    </div>
                  </div>
                </div>
              )}
              {customTypesInList.length === 0 && !creatingCustom && (
                <div className="entity-custom-empty">
                  暂无自定义字段；点击右上角「新增自定义字段」或在文档划词时新建，添加的词条会保存在本账号下自动识别。
                </div>
              )}
              {customTypesInList.map((type) => {
                const typeOn = entityTypes.includes(type.id);
                const examples = Array.isArray(type.examples) ? type.examples : [];
                const expanded = openTypes.has(type.id) || Boolean(query.trim());
                const draft = termDrafts[type.id] || "";
                const isEditingMeta = canManageFieldSchema && editingCustomId === type.id;
                const selectedTerms = (selectedTermsByType[type.id] || []).filter((item) =>
                  examples.includes(item)
                );
                const allTermsSelected =
                  examples.length > 0 && selectedTerms.length === examples.length;
                const hasTermsBlockDelete = examples.length > 0;
                return (
                  <div key={type.id} className="entity-type-block is-custom">
                    <div className="entity-type-option">
                      <label className="entity-type-name">
                        <input
                          type="checkbox"
                          checked={typeOn}
                          onChange={() => onToggleType(type.id)}
                        />
                        <span>{type.label}</span>
                        {type.hint && <i className="entity-custom-note-tag">{type.hint}</i>}
                      </label>
                      {canManageFieldSchema && onUpdateCustomTypeExamples && (
                        <button
                          type="button"
                          className="entity-custom-edit-btn"
                          title="修改字段名称与备注"
                          disabled={customBusy}
                          onClick={() =>
                            isEditingMeta ? setEditingCustomId("") : startEditCustomType(type)
                          }
                        >
                          <Pencil size={11} />
                        </button>
                      )}
                      <button
                        type="button"
                        className={`entity-type-more${expanded ? " open" : ""}`}
                        onClick={() => toggleOpen(type.id)}
                        aria-expanded={expanded}
                      >
                        {`${examples.length} 个词条`}
                        <ChevronDown size={12} />
                      </button>
                      {canManageFieldSchema && onDeleteCustomType && (
                        <button
                          type="button"
                          className={`entity-custom-delete-btn${hasTermsBlockDelete ? " is-blocked" : ""}`}
                          data-blocked={hasTermsBlockDelete ? "true" : undefined}
                          title={
                            hasTermsBlockDelete
                              ? `该自定义字段下包含 ${examples.length} 个词条，请先清空词条后再删除`
                              : "删除此自定义字段"
                          }
                          disabled={customBusy}
                          onClick={() => void handleDeleteCustomField(type)}
                        >
                          <Trash2 size={12} />
                        </button>
                      )}
                    </div>
                    {expanded && (
                      <div className="entity-extra-list entity-custom-terms-box">
                        {isEditingMeta && onUpdateCustomTypeExamples ? (
                          <div className="entity-custom-inline-edit">
                            <div className="entity-custom-create-row">
                              <input
                                type="text"
                                className="entity-custom-name-input"
                                value={editCustomName}
                                onChange={(event) => setEditCustomName(event.target.value)}
                                onCompositionStart={markImeStart}
                                onCompositionEnd={markImeEnd}
                                placeholder="字段名称"
                                maxLength={40}
                                onKeyDown={(event) => {
                                  if (event.key === "Enter" && !isImeComposing(event)) {
                                    event.preventDefault();
                                    void submitEditCustomType(type);
                                  }
                                }}
                              />
                              <input
                                type="text"
                                className="entity-custom-note-input"
                                value={editCustomNote}
                                onChange={(event) => setEditCustomNote(event.target.value)}
                                onCompositionStart={markImeStart}
                                onCompositionEnd={markImeEnd}
                                placeholder="备注说明（选填）"
                                maxLength={120}
                                onKeyDown={(event) => {
                                  if (event.key === "Enter" && !isImeComposing(event)) {
                                    event.preventDefault();
                                    void submitEditCustomType(type);
                                  }
                                }}
                              />
                            </div>
                            <div className="entity-custom-create-foot">
                              <div className="entity-custom-create-btns">
                                <button
                                  type="button"
                                  className="ghost-btn entity-custom-cancel-btn"
                                  onClick={() => setEditingCustomId("")}
                                >
                                  取消
                                </button>
                                <button
                                  type="button"
                                  className="primary-action entity-custom-submit-btn"
                                  disabled={customBusy || !editCustomName.trim()}
                                  onClick={() => void submitEditCustomType(type)}
                                >
                                  保存
                                </button>
                              </div>
                            </div>
                          </div>
                        ) : (
                          onUpdateCustomTypeExamples &&
                          examples.length > 0 && (
                            <div className="entity-custom-terms-toolbar">
                              <div className="entity-custom-batch-bar">
                                <label
                                  className="entity-custom-select-all"
                                  title="全选或取消全选当前字段下的词条"
                                >
                                  <input
                                    type="checkbox"
                                    checked={allTermsSelected}
                                    disabled={customBusy}
                                    onChange={() => toggleSelectAllTerms(type.id, examples)}
                                  />
                                  <span>
                                    {selectedTerms.length > 0
                                      ? `已选 ${selectedTerms.length}/${examples.length}`
                                      : "全选词条"}
                                  </span>
                                </label>
                                {selectedTerms.length > 0 && (
                                  <button
                                    type="button"
                                    className="entity-custom-batch-delete-btn"
                                    disabled={customBusy}
                                    onClick={() => void removeCustomTermsBatch(type, selectedTerms)}
                                  >
                                    <Trash2 size={11} />
                                    <span>{`批量删除 (${selectedTerms.length})`}</span>
                                  </button>
                                )}
                              </div>
                            </div>
                          )
                        )}
                        {examples.length > 0 && (
                          <div className="entity-custom-tags" role="group" aria-label={`${type.label}词条列表`}>
                            {examples.map((term) => {
                              const isTermSelected = selectedTerms.includes(term);
                              return (
                                <span
                                  key={term}
                                  className={`entity-custom-tag${isTermSelected ? " is-selected" : ""}`}
                                >
                                  {onUpdateCustomTypeExamples && (
                                    <input
                                      type="checkbox"
                                      className="entity-custom-tag-check"
                                      checked={isTermSelected}
                                      disabled={customBusy}
                                      aria-label={`选择词条 ${term}`}
                                      onChange={() => toggleSelectTerm(type.id, term)}
                                    />
                                  )}
                                  <span
                                    className="entity-custom-tag-text"
                                    title="点击勾选；词条不支持直接修改，如需调整请删除后重新添加"
                                    onClick={() => {
                                      if (!customBusy && onUpdateCustomTypeExamples) {
                                        toggleSelectTerm(type.id, term);
                                      }
                                    }}
                                  >
                                    {term}
                                  </span>
                                  {onUpdateCustomTypeExamples && (
                                    <button
                                      type="button"
                                      className="entity-custom-tag-remove"
                                      title={`删除词条「${term}」`}
                                      aria-label={`删除词条 ${term}`}
                                      disabled={customBusy}
                                      onClick={(event) => {
                                        event.stopPropagation();
                                        void removeCustomTerm(type, term);
                                      }}
                                    >
                                      <X size={11} />
                                    </button>
                                  )}
                                </span>
                              );
                            })}
                          </div>
                        )}
                        {onUpdateCustomTypeExamples && (
                          <div className="entity-custom-term-input">
                            <input
                              type="text"
                              value={draft}
                              onChange={(event) =>
                                setTermDrafts((prev) => ({ ...prev, [type.id]: event.target.value }))
                              }
                              onCompositionStart={markImeStart}
                              onCompositionEnd={markImeEnd}
                              placeholder="添加匹配词条（多个用逗号分隔，不支持修改，有误请删后重添）"
                              onKeyDown={(event) => {
                                if (event.key === "Enter" && !isImeComposing(event)) {
                                  event.preventDefault();
                                  void addCustomTerm(type, event.currentTarget.value);
                                }
                              }}
                            />
                            <button
                              type="button"
                              disabled={customBusy || !draft.trim()}
                              onClick={() => void addCustomTerm(type)}
                            >
                              <Plus size={12} />
                              添加词条
                            </button>
                          </div>
                        )}
                      </div>
                    )}
                  </div>
                );
              })}
            </>
          )}
        </div>
      )}
      {(showSealRegion || showSignatureRegion || showQrcodeRegion || showLogoRegion) && (
        <div className={`entity-type-group entity-region-group${regionCollapsed ? " is-collapsed" : ""}`}>
          <button
            type="button"
            className={`entity-group-toggle${regionCollapsed ? " is-collapsed" : ""}`}
            aria-expanded={!regionCollapsed}
            onClick={() => toggleGroupCollapse("region")}
          >
            <ChevronDown size={13} className="entity-group-chevron" />
          <small>页面区域</small>
            <em className="entity-group-count">{`${regionSelectedCount}/${regionTotalCount}`}</em>
          </button>
          {!regionCollapsed && showSealRegion && (
            <div className="entity-type-block">
              <div className="entity-region-tool">
                <label>
                  <input
                    type="checkbox"
                    checked={regionTools.selected}
                    onChange={regionTools.onToggle}
                  />
                  <span>
                    <strong>印章 / 签章</strong>
                    <small>
                      {regionTools.sealCount
                        ? `自动查找公章、椭圆章、法人方章、骑缝章；当前已有 ${regionTools.sealCount} 个`
                        : "自动查找圆形公章、椭圆章、法人方章、骑缝章"}
                    </small>
                  </span>
                </label>
                <button
                  type="button"
                  className={`entity-type-more${sealExpanded ? " open" : ""}`}
                  onClick={() => toggleOpen("REGION_SEAL")}
                  aria-expanded={sealExpanded}
                >
                  {`${SEAL_SUBTYPES.length} 种写法`}
                  <ChevronDown size={12} />
                </button>
              </div>
              {sealExpanded && (
                <div className="entity-extra-list entity-subtype-list">
                  <small>自动区分印章与页眉 Logo、流程图色块、证件照，并在 PDF / 图片上涂黑遮盖</small>
                  {SEAL_SUBTYPES.map((sub) => (
                    <div key={sub.id} className="entity-extra-option">
                      <span>
                        {sub.label}
                        <i>例 {sub.example}</i>
                      </span>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}
          {!regionCollapsed && showSignatureRegion && (
            <div className="entity-type-block">
              <div className="entity-region-tool">
                <label>
                  <input
                    type="checkbox"
                    checked={regionTools.signatureSelected}
                    onChange={regionTools.onToggleSignature}
                  />
                  <span>
                    <strong>手写签名</strong>
                    <small>
                      {regionTools.signatureCount
                        ? `自动查找签署区手写签字；当前已有 ${regionTools.signatureCount} 个`
                        : "自动查找合同签署区与证书上的手写签字"}
                    </small>
                  </span>
                </label>
                <button
                  type="button"
                  className={`entity-type-more${signatureExpanded ? " open" : ""}`}
                  onClick={() => toggleOpen("REGION_SIGNATURE")}
                  aria-expanded={signatureExpanded}
                >
                  {`${SIGNATURE_SUBTYPES.length} 种写法`}
                  <ChevronDown size={12} />
                </button>
              </div>
              {signatureExpanded && (
                <div className="entity-extra-list entity-subtype-list">
                  <small>自动检测签署栏与印章周边的手写连笔签名、蓝黑墨水签批</small>
                  {SIGNATURE_SUBTYPES.map((sub) => (
                    <div key={sub.id} className="entity-extra-option">
                      <span>
                        {sub.label}
                        <i>例 {sub.example}</i>
                      </span>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}
          {!regionCollapsed && showQrcodeRegion && (
            <div className="entity-type-block">
              <div className="entity-region-tool">
                <label>
                  <input
                    type="checkbox"
                    checked={regionTools.qrcodeSelected ?? true}
                    onChange={regionTools.onToggleQrcode}
                  />
                  <span>
                    <strong>二维码 / 条码</strong>
                    <small>
                      {regionTools.qrcodeCount
                        ? `自动查找发票与合同二维码；当前已有 ${regionTools.qrcodeCount} 个`
                        : "自动查找电子发票查验码、合同公证验真二维码"}
                    </small>
                  </span>
                </label>
                <button
                  type="button"
                  className={`entity-type-more${qrcodeExpanded ? " open" : ""}`}
                  onClick={() => toggleOpen("REGION_QRCODE")}
                  aria-expanded={qrcodeExpanded}
                >
                  {`${QRCODE_SUBTYPES.length} 种写法`}
                  <ChevronDown size={12} />
                </button>
              </div>
              {qrcodeExpanded && (
                <div className="entity-extra-list entity-subtype-list">
                  <small>按三层回字形定位角自动定位页面二维码并彻底涂黑，防止扫码泄露</small>
                  {QRCODE_SUBTYPES.map((sub) => (
                    <div key={sub.id} className="entity-extra-option">
                      <span>
                        {sub.label}
                        <i>例 {sub.example}</i>
                      </span>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}
          {!regionCollapsed && showLogoRegion && (
            <div className="entity-type-block">
              <div className="entity-region-tool">
                <label>
                  <input
                    type="checkbox"
                    checked={regionTools.logoSelected ?? true}
                    onChange={regionTools.onToggleLogo}
                  />
                  <span>
                    <strong>Logo / 图形</strong>
                    <small>
                      {regionTools.logoCount
                        ? `自动查找页眉页脚与角落徽标；当前已有 ${regionTools.logoCount} 个`
                        : "自动查找跨页页眉页脚徽标与页面角落企业商标"}
                    </small>
                  </span>
                </label>
                <button
                  type="button"
                  className={`entity-type-more${logoExpanded ? " open" : ""}`}
                  onClick={() => toggleOpen("REGION_LOGO")}
                  aria-expanded={logoExpanded}
                >
                  {`${LOGO_SUBTYPES.length} 种写法`}
                  <ChevronDown size={12} />
                </button>
              </div>
              {logoExpanded && (
                <div className="entity-extra-list entity-subtype-list">
                  <small>自动识别页眉页脚徽标，也可在页面上使用「框选区域」自动匹配并一键脱敏全篇同款 Logo</small>
                  {LOGO_SUBTYPES.map((sub) => (
                    <div key={sub.id} className="entity-extra-option">
                      <span>
                        {sub.label}
                        <i>例 {sub.example}</i>
                      </span>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}
        </div>
      )}
      {groupedTypes.map((group) => (
        <TypeGroup
          key={group.id}
          groupId={group.id}
          title={group.title}
          types={group.types}
          extraByType={extraByType}
          entityTypes={entityTypes}
          extraRuleIds={extraRuleIds}
          openTypes={openTypes}
          collapsed={!needle && collapsedGroups.has(group.id)}
          query={query}
          onToggleGroup={() => toggleGroupCollapse(group.id)}
          onToggleType={onToggleType}
          onToggleExtra={onToggleExtra}
          onToggleSubtype={onToggleSubtype}
          onToggleOpen={toggleOpen}
          outputRules={showOutputControls ? outputRules : null}
          onOutputRuleChange={onOutputRuleChange}
          outputBusy={outputBusy}
        />
      ))}
      {!filteredTypes.length && !showSealRegion && !showSignatureRegion && !showQrcodeRegion && !showLogoRegion && !showCustomSection && <p>没有匹配的类型或正则</p>}
    </div>
  );

  if (anchor && !embedded && typeof document !== "undefined") {
    return createPortal(menuNode, document.body);
  }
  return menuNode;
}

function TypeGroup({
  title,
  types,
  extraByType,
  entityTypes,
  extraRuleIds,
  openTypes,
  collapsed = false,
  query,
  onToggleGroup,
  onToggleType,
  onToggleExtra,
  onToggleSubtype,
  onToggleOpen,
  outputRules = null,
  onOutputRuleChange = null,
  outputBusy = false,
}) {
  if (!types.length) return null;
  const selectedInGroup = types.filter((type) => entityTypes.includes(type.id)).length;
  return (
    <div className={`entity-type-group${collapsed ? " is-collapsed" : ""}`}>
      <button
        type="button"
        className={`entity-group-toggle${collapsed ? " is-collapsed" : ""}`}
        aria-expanded={!collapsed}
        onClick={onToggleGroup}
      >
        <ChevronDown size={13} className="entity-group-chevron" />
      <small>{title}</small>
        <em className="entity-group-count">{`${selectedInGroup}/${types.length}`}</em>
      </button>
      {!collapsed &&
        types.map((type) => {
        const extras = extraByType.get(type.id) || [];
        const selectedExtras = extras.filter((rule) => extraRuleIds.includes(rule.id));
        const subtypes = onToggleSubtype ? type.subtypes || [] : [];
        const typeOn = entityTypes.includes(type.id);
        const subtypesOff = subtypes.filter((sub) => entityTypes.includes(subtypeToken(sub.id)));
        const expandable = extras.length > 0 || subtypes.length > 0 || Boolean(type.hint);
        const expanded = openTypes.has(type.id) || (Boolean(query.trim()) && expandable);
        return (
          <div key={type.id} className="entity-type-block">
            <div className="entity-type-option">
              <label className="entity-type-name">
                <input
                  type="checkbox"
                  checked={typeOn}
                  onChange={() => onToggleType(type.id)}
                />
                {type.label}
              </label>
              {selectedExtras.length > 0 && <em>+{selectedExtras.length}</em>}
              {typeOn && subtypesOff.length > 0 && <em>{subtypes.length - subtypesOff.length}/{subtypes.length}</em>}
              {expandable && (
                <button
                  type="button"
                  className={`entity-type-more${expanded ? " open" : ""}`}
                  onClick={() => onToggleOpen(type.id)}
                  aria-expanded={expanded}
                >
                  {subtypes.length ? `${subtypes.length} 种写法` : extras.length ? `${extras.length} 条正则` : "说明"}
                  <ChevronDown size={12} />
                </button>
              )}
            </div>
            {expanded && subtypes.length > 0 && (
              <div className="entity-extra-list entity-subtype-list">
                {type.hint && <small>{type.hint}</small>}
                {subtypes.map((sub) => (
                  <label key={sub.id} className={`entity-extra-option${typeOn ? "" : " is-disabled"}`}>
                    <input
                      type="checkbox"
                      disabled={!typeOn}
                      checked={typeOn && !entityTypes.includes(subtypeToken(sub.id))}
                      onChange={() => onToggleSubtype(sub.id)}
                    />
                    <span>
                      {sub.label}
                      {sub.example && <i>例 {sub.example}</i>}
                    </span>
                  </label>
                ))}
              </div>
            )}
            {expanded && !subtypes.length && !extras.length && type.hint && (
              <div className="entity-extra-list">
                <small>{type.hint}</small>
              </div>
            )}
            {expanded && extras.length > 0 && (
              <div className="entity-extra-list">
                {type.hint && !subtypes.length && <small>{type.hint}</small>}
                {extras.map((rule) => (
                  <label key={rule.id} className="entity-extra-option">
                    <input
                      type="checkbox"
                      checked={extraRuleIds.includes(rule.id)}
                      onChange={() => onToggleExtra(rule)}
                    />
                    <span>
                      {rule.title}
                      {rule.broad && <b>易误伤</b>}
                      {rule.examples?.[0] && <i>例 {String(rule.examples[0])}</i>}
                    </span>
                  </label>
                ))}
              </div>
            )}
          </div>
        );
      })}
    </div>
  );
}
