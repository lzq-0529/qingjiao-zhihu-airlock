import { useEffect, useId, useLayoutEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Check, ChevronDown, List, Search } from "lucide-react";

export function ExcelSheetNavigation({ sheets, activeIndex, onSelect }) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [focusedIndex, setFocusedIndex] = useState(activeIndex);
  const [position, setPosition] = useState(null);
  const triggerRef = useRef(null);
  const menuRef = useRef(null);
  const inputRef = useRef(null);
  const listId = useId();
  const searchable = sheets.length >= 8;
  const entries = useMemo(() => sheets.map((sheet, index) => ({
    index, name: sheet.name || `Sheet${index + 1}`,
  })), [sheets]);
  const matches = useMemo(() => {
    const needle = query.normalize("NFKC").trim().toLowerCase();
    return entries.filter(({ name }) => name.normalize("NFKC").toLowerCase().includes(needle));
  }, [entries, query]);

  function close(restoreFocus = false) {
    setOpen(false);
    if (restoreFocus) triggerRef.current?.focus({ preventScroll: true });
  }

  function choose(index) {
    onSelect?.(index);
    close(true);
  }

  function show() {
    setQuery("");
    setFocusedIndex(activeIndex);
    setOpen(true);
  }

  useLayoutEffect(() => {
    if (!open) return undefined;
    const measure = document.createElement("canvas").getContext("2d");
    if (measure) measure.font = `600 13px ${window.getComputedStyle(triggerRef.current).fontFamily}`;
    const longestName = measure ? entries.reduce((width, { name }) => Math.max(width, measure.measureText(name).width), 0) : 324;
    // Reserve room for the index, row padding, checkmark and scrollbar.
    // Size from all names so filtering never makes the menu jump in width.
    const desiredWidth = Math.max(searchable ? 200 : 160, Math.ceil(longestName + 96));
    function place() {
      const rect = triggerRef.current?.getBoundingClientRect();
      if (!rect) return;
      const width = Math.min(desiredWidth, 420, window.innerWidth - 16);
      const above = rect.top > window.innerHeight - rect.bottom;
      setPosition({
        left: Math.max(8, Math.min(rect.left, window.innerWidth - width - 8)),
        width,
        maxHeight: Math.min(360, Math.max(80, (above ? rect.top : window.innerHeight - rect.bottom) - 16)),
        ...(above ? { bottom: window.innerHeight - rect.top + 6 } : { top: rect.bottom + 6 }),
      });
    }
    function outside(event) {
      if (!triggerRef.current?.contains(event.target) && !menuRef.current?.contains(event.target)) close();
    }
    function scrolled(event) {
      if (!menuRef.current?.contains(event.target)) place();
    }
    place();
    window.addEventListener("pointerdown", outside, true);
    window.addEventListener("resize", place);
    window.addEventListener("scroll", scrolled, true);
    return () => {
      window.removeEventListener("pointerdown", outside, true);
      window.removeEventListener("resize", place);
      window.removeEventListener("scroll", scrolled, true);
    };
  }, [open, entries, searchable]);

  useEffect(() => {
    if (!open || !position) return;
    if (searchable) inputRef.current?.focus({ preventScroll: true });
  }, [open, Boolean(position), searchable]);

  useEffect(() => {
    if (!open || !position) return;
    const option = menuRef.current?.querySelector(`[data-sheet-index="${focusedIndex}"]`);
    option?.scrollIntoView({ block: "nearest" });
    if (!searchable) option?.focus({ preventScroll: true });
  }, [open, Boolean(position), focusedIndex, searchable]);

  function onKeyDown(event) {
    if (event.nativeEvent.isComposing || event.keyCode === 229) return;
    if (event.key === "Tab") {
      close(true);
      return;
    }
    if (event.key === "Escape") {
      event.preventDefault();
      event.stopPropagation();
      close(true);
      return;
    }
    if (event.key === "Enter" && event.target === inputRef.current) {
      event.preventDefault();
      if (matches.some(({ index }) => index === focusedIndex)) choose(focusedIndex);
      return;
    }
    const searchHasFocus = event.target === inputRef.current;
    if (!["ArrowDown", "ArrowUp", ...(!searchHasFocus ? ["Home", "End"] : [])].includes(event.key)) return;
    event.preventDefault();
    const at = matches.findIndex(({ index }) => index === focusedIndex);
    const next = event.key === "Home" ? 0 : event.key === "End" ? matches.length - 1
      : event.key === "ArrowDown" ? (at + 1) % matches.length : (at - 1 + matches.length) % matches.length;
    if (matches[next]) setFocusedIndex(matches[next].index);
  }

  return (
    <>
      <button
        ref={triggerRef}
        type="button"
        className="xlsx-sheet-picker-trigger"
        aria-label="全部子表"
        title="全部子表"
        aria-haspopup="dialog"
        aria-expanded={open}
        aria-controls={open ? `${listId}-menu` : undefined}
        onClick={() => open ? close() : show()}
        onKeyDown={(event) => {
          if (event.key === "ArrowDown" || event.key === "ArrowUp") {
            event.preventDefault();
            show();
          }
        }}
      >
        <List size={14} aria-hidden="true" />
        <span>{activeIndex + 1}/{sheets.length}</span>
        <ChevronDown size={12} aria-hidden="true" />
      </button>
      {open && position && createPortal(
        <div
          ref={menuRef}
          id={`${listId}-menu`}
          className="xlsx-sheet-picker"
          role="dialog"
          aria-label="全部子表"
          style={position}
          onKeyDown={onKeyDown}
          onBlur={(event) => {
            if (!event.currentTarget.contains(event.relatedTarget) && event.relatedTarget !== triggerRef.current) close();
          }}
        >
          <div className="xlsx-sheet-picker-heading"><strong>全部子表</strong><span>{sheets.length}</span></div>
          {searchable && (
            <label className="xlsx-sheet-picker-search">
              <Search size={15} aria-hidden="true" />
              <input
                ref={inputRef}
                type="search"
                role="combobox"
                aria-label="搜索子表名称"
                placeholder="搜索子表名称…"
                aria-autocomplete="list"
                aria-expanded="true"
                aria-controls={listId}
                aria-activedescendant={matches.some(({ index }) => index === focusedIndex) ? `${listId}-${focusedIndex}` : undefined}
                value={query}
                onChange={(event) => {
                  const value = event.target.value;
                  const needle = value.normalize("NFKC").trim().toLowerCase();
                  setQuery(value);
                  setFocusedIndex(entries.find(({ name }) => name.normalize("NFKC").toLowerCase().includes(needle))?.index ?? -1);
                }}
              />
            </label>
          )}
          <div id={listId} role="listbox" aria-label="选择子表" className="xlsx-sheet-picker-list">
            {matches.map(({ index, name }) => (
              <button
                key={index}
                id={`${listId}-${index}`}
                type="button"
                role="option"
                aria-selected={index === activeIndex}
                data-sheet-index={index}
                data-focused={index === focusedIndex}
                tabIndex={!searchable && index === focusedIndex ? 0 : -1}
                title={name}
                onClick={() => choose(index)}
              >
                <span className="xlsx-sheet-picker-number">{index + 1}</span>
                <span className="xlsx-sheet-picker-name">{name}</span>
                {index === activeIndex && <Check size={15} aria-hidden="true" />}
              </button>
            ))}
            {!matches.length && <div className="xlsx-sheet-picker-empty" role="status">没有匹配的子表</div>}
          </div>
        </div>, document.body
      )}
    </>
  );
}
