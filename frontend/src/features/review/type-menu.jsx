import React, { useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Check, ChevronDown, ChevronRight, Plus, Search, Sparkles, Tag } from "lucide-react";
import "./result-list.css";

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

function floatingTypeMenuStyle(rect, { side = false } = {}) {
  if (!rect || typeof window === "undefined") return undefined;
  const vw = window.innerWidth;
  const vh = window.innerHeight;
  if (side) {
    const width = 232;
    const canOpenRight = rect.right + 8 + width <= vw - 8;
    const left = canOpenRight
      ? Math.round(rect.right + 8)
      : Math.max(8, Math.round(rect.left - width - 8));
    const maxHeight = Math.min(340, Math.max(180, vh - 16));
    const top = Math.min(
      Math.max(8, Math.round(rect.top - 4)),
      Math.max(8, Math.round(vh - Math.min(maxHeight, 260) - 8)),
    );
    return {
      position: "fixed",
      top,
      bottom: "auto",
      left,
      right: "auto",
      width,
      maxHeight: Math.min(maxHeight, Math.max(180, vh - top - 8)),
      zIndex: 2200,
    };
  }
  const minWidth = Math.max(220, Math.round(rect.width));
  const width = Math.min(280, Math.max(minWidth, 220));
  const left = Math.min(Math.max(8, Math.round(rect.left)), Math.max(8, vw - width - 8));
  const spaceBelow = vh - rect.bottom - 16;
  const spaceAbove = rect.top - 16;
  const openUp = spaceBelow < 260 && spaceAbove > spaceBelow;
  if (openUp) {
    return {
      position: "fixed",
      top: "auto",
      bottom: Math.max(8, Math.round(vh - rect.top + 6)),
      left,
      right: "auto",
      width,
      maxHeight: Math.min(340, Math.max(180, Math.round(spaceAbove - 8))),
      zIndex: 2200,
    };
  }
  return {
    position: "fixed",
    top: Math.round(rect.bottom + 6),
    bottom: "auto",
    left,
    right: "auto",
    width,
    maxHeight: Math.min(340, Math.max(180, Math.round(spaceBelow - 8))),
    zIndex: 2200,
  };
}

// Field type picker in the workbench's own dropdown style (pdf-mode-trigger / pdf-mode-menu)
// instead of a native select. Portals to document.body so parent scroll containers never clip it.
export function TypeMenu({
  value,
  options,
  onChange,
  label = "类型",
  compact = false,
  disabled = false,
  className = "",
  recommendedTypes = [],
  onCreateCustomType = null,
  multiple = false,
  allValue = "all",
  optionCounts = null,
  variant = "default",
}) {
  const [open, setOpen] = useState(false);
  const [anchorRect, setAnchorRect] = useState(null);
  const [query, setQuery] = useState("");
  const [creating, setCreating] = useState(false);
  const rootRef = useRef(null);
  const menuRef = useRef(null);
  const scrollRef = useRef(null);
  const searchInputRef = useRef(null);

  const selectedList = useMemo(() => {
    if (!multiple) return [];
    if (Array.isArray(value)) return value.filter((v) => v && v !== allValue);
    if (value instanceof Set) return [...value].filter((v) => v && v !== allValue);
    if (value && value !== allValue) return [value];
    return [];
  }, [multiple, value, allValue]);

  const selectedSet = useMemo(() => new Set(selectedList), [selectedList]);

  const current = options.find(([type]) => type === value);
  const triggerLabel = useMemo(() => {
    if (!multiple) return current?.[1] || value;
    if (selectedList.length === 0) {
      return options.find(([type]) => type === allValue)?.[1] || "全部字段";
    }
    const labels = selectedList.map(
      (code) => options.find(([type]) => type === code)?.[1] || code,
    );
    return labels.join("、");
  }, [multiple, current, value, selectedList, options, allValue]);

  function isOptionSelected(type) {
    if (!multiple) return type === value;
    if (type === allValue) return selectedList.length === 0;
    return selectedSet.has(type);
  }

  function handleSelectOption(type) {
    if (!multiple) {
      setOpen(false);
      onChange(type);
      return;
    }
    if (type === allValue) {
      onChange([]);
      return;
    }
    const next = selectedSet.has(type)
      ? selectedList.filter((item) => item !== type)
      : [...selectedList, type];
    onChange(next);
  }

  function countOf(type) {
    if (!optionCounts) return 0;
    if (optionCounts instanceof Map) return optionCounts.get(type) || 0;
    return optionCounts[type] || 0;
  }

  useEffect(() => {
    if (!open) {
      setQuery("");
      setCreating(false);
      return undefined;
    }
    function targetEl(event) {
      const t = event?.target;
      if (!t) return null;
      return t instanceof Element ? t : t.parentElement || null;
    }
    function syncPosition(event) {
      const el = targetEl(event);
      if (event?.type === "scroll" && el && menuRef.current?.contains(el)) return;
      const rect = rootRef.current?.getBoundingClientRect();
      if (rect) setAnchorRect(rect);
    }
    function onPointerDown(event) {
      const el = targetEl(event);
      if (
        (!el || !rootRef.current?.contains(el))
        && (!el || !menuRef.current?.contains(el))
      ) {
        setOpen(false);
      }
    }
    function onKey(event) {
      if (event.key === "Escape") {
        event.stopPropagation();
        setOpen(false);
      }
    }
    syncPosition();
    window.addEventListener("pointerdown", onPointerDown, true);
    window.addEventListener("keydown", onKey, true);
    window.addEventListener("resize", syncPosition);
    window.addEventListener("scroll", syncPosition, true);
    return () => {
      window.removeEventListener("pointerdown", onPointerDown, true);
      window.removeEventListener("keydown", onKey, true);
      window.removeEventListener("resize", syncPosition);
      window.removeEventListener("scroll", syncPosition, true);
    };
  }, [open]);

  const trimmedQuery = query.trim();
  const normalizedQuery = trimmedQuery.toLowerCase();

  const filteredOptions = useMemo(() => {
    if (!normalizedQuery) return options;
    return options.filter(
      ([type, typeLabel]) =>
        String(typeLabel || "").toLowerCase().includes(normalizedQuery) ||
        String(type || "").toLowerCase().includes(normalizedQuery)
    );
  }, [options, normalizedQuery]);

  const exactLabelMatch = useMemo(() => {
    if (!trimmedQuery) return true;
    return options.some(([, typeLabel]) => String(typeLabel || "").trim().toLowerCase() === normalizedQuery);
  }, [options, trimmedQuery, normalizedQuery]);

  const recommendedEntries = useMemo(() => {
    if (multiple || normalizedQuery || !Array.isArray(recommendedTypes) || !recommendedTypes.length) return [];
    const byType = new Map(options);
    return recommendedTypes
      .filter((t) => byType.has(t))
      .slice(0, 3)
      .map((t) => [t, byType.get(t)]);
  }, [multiple, options, recommendedTypes, normalizedQuery]);

  useEffect(() => {
    if (!open) return;
    const scrollEl = scrollRef.current;
    if (!scrollEl) return;
    if (recommendedEntries.length > 0) {
      scrollEl.scrollTop = 0;
      return;
    }
    const selectedEl = scrollEl.querySelector("[aria-selected='true']");
    if (selectedEl) {
      const targetTop = selectedEl.offsetTop - scrollEl.clientHeight / 2 + selectedEl.offsetHeight / 2;
      scrollEl.scrollTop = Math.max(0, targetTop);
    }
  }, [open, recommendedEntries.length]);

  function toggle() {
    if (!open) {
      const rect = rootRef.current?.getBoundingClientRect();
      if (rect) setAnchorRect(rect);
    }
    setOpen((state) => !state);
  }

  async function handleCreateCustom(event) {
    event?.preventDefault?.();
    event?.stopPropagation?.();
    if (!onCreateCustomType) return;
    if (!trimmedQuery) {
      searchInputRef.current?.focus();
      return;
    }
    if (creating) return;
    setCreating(true);
    try {
      const createdCode = await onCreateCustomType(trimmedQuery);
      setOpen(false);
      if (createdCode) {
        onChange(createdCode);
      }
    } finally {
      setCreating(false);
    }
  }

  const showSearch = options.length > 6 || Boolean(onCreateCustomType);

  const menuNode = open ? (
    <div
      ref={menuRef}
      className={`pdf-mode-menu type-menu-list${multiple ? " is-multiple" : ""}${className ? ` ${className}` : ""}`}
      role="listbox"
      aria-multiselectable={multiple ? "true" : undefined}
      aria-label={label}
      style={floatingTypeMenuStyle(anchorRect, { side: variant === "menu-row" })}
    >
      {showSearch && (
        <div className="type-menu-search" onClick={(e) => e.stopPropagation()}>
          <Search size={12} className="type-menu-search-icon" aria-hidden="true" />
          <input
            ref={searchInputRef}
            type="text"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            onCompositionStart={markImeStart}
            onCompositionEnd={markImeEnd}
            onKeyDown={(e) => {
              e.stopPropagation();
              if (isImeComposing(e)) return;
              if (e.key === "Enter") {
                e.preventDefault();
                if (filteredOptions.length === 1) {
                  handleSelectOption(filteredOptions[0][0]);
                } else if (onCreateCustomType && trimmedQuery && !exactLabelMatch) {
                  handleCreateCustom(e);
                }
              } else if (e.key === "Escape") {
                setOpen(false);
              }
            }}
            placeholder={onCreateCustomType ? "搜索或输入新类型名…" : "搜索字段类型…"}
            aria-label="搜索字段类型"
          />
        </div>
      )}
      <div className="type-menu-scroll" ref={scrollRef}>
        {recommendedEntries.length > 0 && (
          <div className="type-menu-section">
            <div className="type-menu-group-label">
              <Sparkles size={11} aria-hidden="true" />
              <span>智能推荐</span>
            </div>
            {recommendedEntries.map(([type, typeLabel], idx) => {
              const selected = isOptionSelected(type);
              return (
                <button
                  key={`rec-${type}`}
                  type="button"
                  role="option"
                  aria-selected={selected}
                  className={`type-menu-option recommended${selected ? " active" : ""}`}
                  onClick={() => handleSelectOption(type)}
                >
                  <Check size={13} />
                  <span>{typeLabel}</span>
                  {idx === 0 && <em className="type-menu-rec-badge">推荐</em>}
                </button>
              );
            })}
            <div className="type-menu-divider" />
          </div>
        )}
        {filteredOptions.map(([type, typeLabel]) => {
          const selected = isOptionSelected(type);
          const count = type === allValue ? 0 : countOf(type);
          return (
            <button
              key={type}
              type="button"
              role="option"
              aria-selected={selected}
              className={selected ? "active" : ""}
              onClick={() => handleSelectOption(type)}
            >
              {multiple ? (
                <span className={`type-menu-checkbox${selected ? " is-checked" : ""}`} aria-hidden="true">
                  <Check size={10} strokeWidth={3} />
                </span>
              ) : (
                <Check size={13} />
              )}
              <span className="type-menu-option-label">{typeLabel}</span>
              {count > 0 && <em className="type-menu-count-badge">{count}</em>}
              {String(type).startsWith("CUSTOM_") && <em className="type-menu-custom-badge">自定义</em>}
            </button>
          );
        })}
        {filteredOptions.length === 0 && !onCreateCustomType && (
          <div className="type-menu-empty">无匹配字段类型</div>
        )}
      </div>
      {onCreateCustomType && (
        <button
          type="button"
          className="type-menu-create"
          disabled={creating}
          onClick={handleCreateCustom}
          title="新建自定义脱敏类型并立即选中"
        >
          <Plus size={13} />
          <span>
            {creating
              ? "正在创建…"
              : trimmedQuery && !exactLabelMatch
                ? `新建自定义类型「${trimmedQuery}」`
                : "输入新名称可新建自定义类型"}
          </span>
        </button>
      )}
    </div>
  ) : null;

  if (variant === "menu-row") {
    return (
      <div className={`type-menu is-menu-row${className ? ` ${className}` : ""}`} ref={rootRef}>
        <button
          type="button"
          className={`st-row st-type-row type-menu-trigger${open ? " is-open" : ""}`}
          aria-haspopup="listbox"
          aria-expanded={open}
          aria-label={`${label}：${triggerLabel}`}
          disabled={disabled}
          onClick={toggle}
        >
          <span className="st-row-lhs">
            <Tag size={15} aria-hidden="true" />
            <span className="st-row-label">{label}</span>
          </span>
          <span className="st-type-val">
            <span className="st-type-val-text">{triggerLabel}</span>
            <ChevronRight size={13} aria-hidden="true" />
          </span>
        </button>
        {menuNode && (typeof document !== "undefined" ? createPortal(menuNode, document.body) : menuNode)}
      </div>
    );
  }

  return (
    <div className={`type-menu${compact ? " compact" : ""}${className ? ` ${className}` : ""}`} ref={rootRef}>
      <button
        type="button"
        className="pdf-mode-trigger type-menu-trigger"
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-label={label}
        disabled={disabled}
        onClick={toggle}
      >
        {!compact && <span>{label}</span>}
        <strong>{triggerLabel}</strong>
        {multiple && selectedList.length > 1 && (
          <em className="type-menu-trigger-count">{selectedList.length}</em>
        )}
        <ChevronDown size={13} />
      </button>
      {menuNode && (typeof document !== "undefined" ? createPortal(menuNode, document.body) : menuNode)}
    </div>
  );
}
