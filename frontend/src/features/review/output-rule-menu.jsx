import { useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Check, ChevronDown } from "lucide-react";
import { OUTPUT_MODES, defaultOutputPolicy, formatOutputRuleSummary } from "../workbench/processing-options";

function isImeComposing(event) {
  if (!event) return false;
  const native = event.nativeEvent || event;
  return Boolean(
    event.isComposing
    || native.isComposing
    || event.keyCode === 229
    || native.keyCode === 229
    || event.which === 229
    || native.which === 229
  );
}

function floatingRuleStyle(rect) {
  if (!rect || typeof window === "undefined") return undefined;
  const vw = window.innerWidth;
  const vh = window.innerHeight;
  const width = Math.min(280, Math.max(220, vw - 16));
  const left = Math.min(Math.max(8, Math.round(rect.right - width)), Math.max(8, vw - width - 8));
  const spaceBelow = vh - rect.bottom - 16;
  const spaceAbove = rect.top - 16;
  const openUp = spaceBelow < 250 && spaceAbove > spaceBelow;
  if (openUp) {
    return {
      position: "fixed",
      top: "auto",
      bottom: Math.max(8, Math.round(vh - rect.top + 6)),
      left,
      right: "auto",
      width,
      maxHeight: Math.min(360, Math.max(180, Math.round(spaceAbove - 8))),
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
    maxHeight: Math.min(360, Math.max(180, Math.round(spaceBelow - 8))),
    zIndex: 2200,
  };
}

export function OutputParameterInput({ label, value, kind = "integer", min, max, onCommit, disabled }) {
  const [draft, setDraft] = useState(String(value ?? ""));
  const [invalid, setInvalid] = useState(false);
  useEffect(() => {
    setDraft(String(value ?? ""));
    setInvalid(false);
  }, [value]);
  const commit = () => {
    const raw = draft.trim();
    let next = raw;
    let valid = false;
    if (kind === "integer") {
      valid = /^-?\d+$/.test(raw) && Number.isSafeInteger(Number(raw))
        && Number(raw) >= min && Number(raw) <= max;
      next = Number(raw);
    } else if (kind === "decimal") {
      valid = /^-?\d{1,12}(?:\.\d{1,8})?$/.test(raw);
    } else {
      valid = [...raw].length === 1 && !/[\s\p{C}/\\<>&]/u.test(raw);
    }
    setInvalid(!valid);
    if (valid && String(next) !== String(value ?? "")) onCommit(next);
  };
  return (
    <label className="output-param-field">
      <span>{label}</span>
      <input
        type="text"
        inputMode={kind === "integer" ? "numeric" : kind === "decimal" ? "decimal" : "text"}
        value={draft}
        disabled={disabled}
        aria-label={label}
        aria-invalid={invalid}
        title={invalid ? "参数格式无效，请检查后重试" : undefined}
        onChange={(event) => { setDraft(event.target.value); setInvalid(false); }}
        onBlur={commit}
        onKeyDown={(event) => {
          event.stopPropagation();
          if (event.key === "Enter" && !isImeComposing(event)) {
            event.preventDefault();
            event.currentTarget.blur();
          }
        }}
        className={invalid ? "is-invalid" : ""}
      />
      {invalid && <small role="alert" className="output-param-error">参数格式无效</small>}
    </label>
  );
}

/**
 * Compact inline trigger + popover for configuring the output style of a field type or an individual field.
 */
export function OutputRuleMenu({
  entityType,
  targetLabel,
  rule = null,
  onChange,
  disabled = false,
  fallbackLabel = "跟随整体",
  ariaLabel = "",
  compact = false,
  className = "",
}) {
  const [open, setOpen] = useState(false);
  const [anchorRect, setAnchorRect] = useState(null);
  const rootRef = useRef(null);
  const menuRef = useRef(null);

  const mode = rule?.mode || "";
  const availableModes = useMemo(
    () =>
      OUTPUT_MODES.filter(
        ([value]) =>
          (value !== "date_shift" || entityType === "DATE")
          && (value !== "money" || entityType === "MONEY")
      ),
    [entityType]
  );

  const summaryText = formatOutputRuleSummary(rule, { fallbackLabel });
  const hasCustomRule = Boolean(rule && rule.mode);

  useEffect(() => {
    if (!open) return undefined;
    function onPointerDown(event) {
      if (
        rootRef.current?.contains(event.target)
        || menuRef.current?.contains(event.target)
      ) {
        return;
      }
      setOpen(false);
    }
    function onKeyDown(event) {
      if (event.key === "Escape") {
        event.stopPropagation();
        setOpen(false);
      }
    }
    function onScrollOrResize(event) {
      if (menuRef.current?.contains(event?.target)) return;
      if (rootRef.current) {
        setAnchorRect(rootRef.current.getBoundingClientRect());
      }
    }
    document.addEventListener("mousedown", onPointerDown);
    document.addEventListener("keydown", onKeyDown, true);
    window.addEventListener("resize", onScrollOrResize);
    window.addEventListener("scroll", onScrollOrResize, true);
    return () => {
      document.removeEventListener("mousedown", onPointerDown);
      document.removeEventListener("keydown", onKeyDown, true);
      window.removeEventListener("resize", onScrollOrResize);
      window.removeEventListener("scroll", onScrollOrResize, true);
    };
  }, [open]);

  function selectMode(nextMode) {
    if (!nextMode) {
      onChange?.(null);
      setOpen(false);
      return;
    }
    const nextRule = defaultOutputPolicy(nextMode);
    onChange?.(nextRule);
    if (!["full", "partial", "date_shift", "money"].includes(nextMode)) {
      setOpen(false);
    }
  }

  function updateParam(field, value) {
    if (!rule) return;
    onChange?.({ ...rule, [field]: value });
  }

  const parameter = (field, label, kind, min, max) => (
    <OutputParameterInput
      key={field}
      label={`${targetLabel}·${label}`}
      value={rule?.[field]}
      kind={kind}
      min={min}
      max={max}
      disabled={disabled}
      onCommit={(val) => updateParam(field, val)}
    />
  );

  const menuNode = open ? (
    <div
      ref={menuRef}
      className="pdf-mode-menu output-rule-popover"
      role="dialog"
      aria-label={ariaLabel || `${targetLabel}输出方式`}
      style={floatingRuleStyle(anchorRect)}
      onClick={(event) => event.stopPropagation()}
      onKeyDown={(event) => event.stopPropagation()}
    >
      <div className="output-rule-popover-head">
        <strong>{`${targetLabel} · 脱敏样式`}</strong>
      </div>
      <div className="output-rule-options" role="listbox" aria-label={`${targetLabel}输出方式`}>
        <button
          type="button"
          role="option"
          aria-selected={!mode}
          className={!mode ? "active" : ""}
          disabled={disabled}
          onClick={() => selectMode("")}
        >
          <Check size={13} />
          <span>{fallbackLabel}</span>
        </button>
        {availableModes.map(([value, label]) => (
          <button
            key={value}
            type="button"
            role="option"
            aria-selected={mode === value}
            className={mode === value ? "active" : ""}
            disabled={disabled}
            onClick={() => selectMode(value)}
          >
            <Check size={13} />
            <span>{label}</span>
          </button>
        ))}
      </div>
      {(mode === "full" || mode === "partial") && (
        <div className={`output-rule-params${mode === "partial" ? " is-three" : ""}`}>
          {mode === "partial" && parameter("keep_start", "保留前", "integer", 0, 100)}
          {mode === "partial" && parameter("keep_end", "保留后", "integer", 0, 100)}
          {parameter("mask", "遮盖字符", "mask")}
        </div>
      )}
      {mode === "date_shift" && (
        <div className="output-rule-params">
          {parameter("days", "偏移天数", "integer", -36500, 36500)}
        </div>
      )}
      {mode === "money" && (
        <div className="output-rule-params is-two">
          {parameter("multiply", "乘以", "decimal")}
          {parameter("add", "加上", "decimal")}
        </div>
      )}
    </div>
  ) : null;

  return (
    <div
      ref={rootRef}
      className={`output-rule-menu${compact ? " is-compact" : ""}${hasCustomRule ? " is-overridden" : ""}${className ? ` ${className}` : ""}`}
      onClick={(event) => event.stopPropagation()}
      onKeyDown={(event) => event.stopPropagation()}
    >
      <button
        type="button"
        className={`output-rule-trigger${hasCustomRule ? " is-overridden" : ""}`}
        aria-label={ariaLabel || `${targetLabel}输出方式`}
        aria-haspopup="dialog"
        aria-expanded={open}
        disabled={disabled}
        title={`修改「${targetLabel}」的脱敏样式（当前：${summaryText}）`}
        onClick={(event) => {
          event.stopPropagation();
          setAnchorRect(event.currentTarget.getBoundingClientRect());
          setOpen((prev) => !prev);
        }}
      >
        <span>{summaryText}</span>
        <ChevronDown size={11} />
      </button>
      {menuNode && (typeof document !== "undefined" ? createPortal(menuNode, document.body) : menuNode)}
    </div>
  );
}
