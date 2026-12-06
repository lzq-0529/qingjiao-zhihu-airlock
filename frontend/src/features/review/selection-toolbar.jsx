import React, { useEffect, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import {
  Ban,
  CircleMinus,
  Columns3,
  CopyPlus,
  Crosshair,
  EyeOff,
  Loader2,
  PanelTop,
  RotateCcw,
  Rows3,
  ScanText,
  ShieldAlert,
  ShieldCheck,
  ShieldOff,
} from "lucide-react";
import { TypeMenu } from "./type-menu";
import { REGION_TYPE_OPTIONS } from "../workbench/workbench-config";

export { REGION_TYPE_OPTIONS };

const MENU_WIDTH = 236;
const VIEWPORT_MARGIN = 12;

function clampToolbarPosition(tool, width = MENU_WIDTH, height = 220) {
  if (typeof window === "undefined") {
    return { left: Math.round(tool.x || VIEWPORT_MARGIN), top: Math.round((tool.y || 0) + 8) };
  }
  const vw = window.innerWidth;
  const vh = window.innerHeight;
  const left = Math.min(
    Math.max(Math.round(tool.x - width / 2), VIEWPORT_MARGIN),
    Math.max(VIEWPORT_MARGIN, Math.round(vw - width - VIEWPORT_MARGIN)),
  );
  const belowTop = Math.round(tool.y + 8);
  if (belowTop + height <= vh - VIEWPORT_MARGIN) {
    return { left, top: Math.max(VIEWPORT_MARGIN, belowTop) };
  }
  const aboveTop = Math.round(tool.y - height - 28);
  if (aboveTop >= VIEWPORT_MARGIN) {
    return { left, top: aboveTop };
  }
  return {
    left,
    top: Math.max(VIEWPORT_MARGIN, Math.round(vh - height - VIEWPORT_MARGIN)),
  };
}

function RowButton({
  tone = "",
  icon,
  label,
  rhs = "",
  title = "",
  ariaLabel,
  disabled = false,
  onClick,
}) {
  return (
    <button
      type="button"
      className={`st-row${tone ? ` ${tone}` : ""}`}
      disabled={disabled}
      onClick={onClick}
      title={title}
      aria-label={ariaLabel}
    >
      <span className="st-row-lhs">
        {icon}
        <span className="st-row-label">{label}</span>
      </span>
      {rhs ? (
        <span className="st-row-rhs" aria-hidden="true">
          {rhs}
        </span>
      ) : null}
    </button>
  );
}

// Floats under (or above when near viewport bottom) a text selection, a drawn region box,
// a table vector header, or a clicked highlight/region in the preview.
// Vertical equal-height (32px) single-line menu aligned with the right-hand review icon language.
export function SelectionToolbar({
  tool,
  typeOptions,
  onType,
  onMark,
  onMarkTableRanges,
  onRemoveTableRanges,
  onBlacklist,
  onWhitelist,
  onRemoveFromBlacklist,
  onRemoveFromWhitelist,
  onRemoveWhitelistAndMark,
  onCreateCustomType,
  onRemoveOne,
  onRemoveAll,
  onRegionLabel,
  onMarkRegion,
  onRecognizeRegionText,
  onClose,
}) {
  const ref = useRef(null);
  const [pos, setPos] = useState(() => clampToolbarPosition(tool));

  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) {
      setPos(clampToolbarPosition(tool));
      return;
    }
    const rect = el.getBoundingClientRect();
    const width = rect.width > 0 ? rect.width : MENU_WIDTH;
    const height = rect.height > 0 ? rect.height : 220;
    const next = clampToolbarPosition(tool, width, height);
    setPos((prev) => (prev.left === next.left && prev.top === next.top ? prev : next));
  }, [
    tool.x,
    tool.y,
    tool.mode,
    tool.count,
    tool.inBlacklist,
    tool.inWhitelist,
    tool.matchingBusy,
    tool.ocrBusy,
    tool.confirmed,
    tool.similarAdditions?.length,
    tool.tableVector?.columnRanges?.length,
    tool.tableVector?.rowRanges?.length,
    tool.ranges?.length,
    tool.allColumnRanges?.length,
    tool.existingInVectorCount,
  ]);

  useEffect(() => {
    function targetEl(event) {
      const t = event?.target;
      if (!t) return null;
      return t instanceof Element ? t : t.parentElement || null;
    }
    function onPointerDown(event) {
      const el = targetEl(event);
      if (el && ref.current?.contains(el)) return;
      if (el?.closest?.("[data-entity-id], [data-region-id], .type-menu-list, .xlsx-col-head, .xlsx-row-head, .xlsx-cell-pickable")) return;
      onClose();
    }
    function onKey(event) {
      if (event.key === "Escape") onClose();
    }
    function onScroll(event) {
      const el = targetEl(event);
      if (el && ref.current?.contains(el)) return;
      if (el?.closest?.(".result-panel, .sidebar, .type-menu-list")) return;
      onClose();
    }
    window.addEventListener("pointerdown", onPointerDown, true);
    window.addEventListener("keydown", onKey);
    window.addEventListener("scroll", onScroll, true);
    return () => {
      window.removeEventListener("pointerdown", onPointerDown, true);
      window.removeEventListener("keydown", onKey);
      window.removeEventListener("scroll", onScroll, true);
    };
  }, [onClose]);

  const style = { left: pos.left, top: pos.top };
  const existing = tool.mode === "existing";
  const regionDraft = tool.mode === "region-draft";
  const regionExisting = tool.mode === "region-existing";
  const tableVectorMode = tool.mode === "table-vector";

  if (tableVectorMode) {
    const cellCount = tool.ranges?.length || 0;
    const allColCount = tool.allColumnRanges?.length || 0;
    const vLabel = tool.vectorLabel || "整列";
    const isRow = tool.vectorKind === "row" || /行|\brow\b/i.test(String(vLabel));
    const VectorIcon = isRow ? Rows3 : Columns3;
    const hasMarkActions = cellCount > 0 || allColCount > cellCount;
    const hasRemoveAction = tool.existingInVectorCount > 0 && Boolean(onRemoveTableRanges);
    return createPortal(
      <div
        ref={ref}
        className="selection-toolbar"
        style={style}
        role="toolbar"
        aria-label="表格行列批量脱敏"
      >
        <TypeMenu
          value={tool.type}
          options={typeOptions}
          recommendedTypes={tool.recommendedTypes}
          onCreateCustomType={onCreateCustomType}
          onChange={onType}
          variant="menu-row"
          label="类型"
        />
        {hasMarkActions && <div className="st-sep" role="separator" />}
        {cellCount > 0 && (
          <RowButton
            tone="primary"
            icon={<VectorIcon size={15} aria-hidden="true" />}
            label={`脱敏${vLabel}`}
            rhs={`${cellCount}格`}
            title={`将${vLabel}的 ${cellCount} 个数据单元格批量脱敏`}
            ariaLabel={`脱敏${vLabel} ${cellCount} 格`}
            onClick={() => onMarkTableRanges?.(tool.ranges, tool.type, vLabel)}
          />
        )}
        {allColCount > cellCount && (
          <RowButton
            tone="secondary"
            icon={<PanelTop size={15} aria-hidden="true" />}
            label="含表头脱敏"
            rhs={`${allColCount}格`}
            title={`连同首行表头一起脱敏（共 ${allColCount} 格）`}
            ariaLabel={`含表头脱敏 ${allColCount} 格`}
            onClick={() => onMarkTableRanges?.(tool.allColumnRanges, tool.type, `${vLabel}（含表头）`)}
          />
        )}
        {hasRemoveAction && (
          <>
            <div className="st-sep" role="separator" />
            <RowButton
              tone={hasMarkActions ? "danger-sub" : "danger"}
              icon={<Ban size={15} aria-hidden="true" />}
              label={`取消${vLabel}`}
              rhs={`${tool.existingInVectorCount}处`}
              title={`取消${vLabel}内已有的 ${tool.existingInVectorCount} 处脱敏`}
              ariaLabel={`取消${vLabel} ${tool.existingInVectorCount} 处`}
              onClick={() => onRemoveTableRanges(tool.allColumnRanges || tool.ranges, vLabel)}
            />
          </>
        )}
      </div>,
      document.body,
    );
  }

  if (regionDraft || regionExisting) {
    const similarAddCount = Array.isArray(tool.similarAdditions) ? tool.similarAdditions.length : 0;
    const totalWithSimilar = (tool.count || 1) + similarAddCount;
    const hasRegionConfirm = regionExisting && (tool.confirmed === false || similarAddCount > 0);
    return createPortal(
      <div
        ref={ref}
        className="selection-toolbar"
        style={style}
        role="toolbar"
        aria-label={regionExisting ? "管理已框选区域" : "标记框选区域"}
      >
        <TypeMenu
          value={tool.regionLabel || "Logo/图形"}
          options={REGION_TYPE_OPTIONS}
          recommendedTypes={[tool.regionLabel || "Logo/图形"]}
          onChange={(val) => onRegionLabel?.(val)}
          variant="menu-row"
          label="区域"
        />
        <div className="st-sep" role="separator" />
        {regionDraft ? (
          <>
            <RowButton
              tone={tool.matchingBusy ? "busy" : "primary"}
              disabled={tool.ocrBusy}
              icon={
                tool.matchingBusy ? (
                  <Loader2 size={15} className="st-spin" aria-hidden="true" />
                ) : tool.count > 1 ? (
                  <CopyPlus size={15} aria-hidden="true" />
                ) : (
                  <EyeOff size={15} aria-hidden="true" />
                )
              }
              label={
                tool.matchingBusy
                  ? "匹配相似区域…"
                  : tool.count > 1
                    ? "全部脱敏"
                    : "脱敏"
              }
              rhs={
                tool.matchingBusy
                  ? "排队"
                  : tool.count > 1
                    ? `${tool.count}处 · N`
                    : "N"
              }
              title={
                tool.matchingBusy
                  ? "正在全篇匹配相似区域，点击将在匹配完成后对相似区域全部脱敏（N）"
                  : tool.count > 1
                    ? `已自动识别本文件全部 ${tool.count} 处相似区域，点击全部脱敏（N）`
                    : "标记（N）"
              }
              ariaLabel={
                tool.matchingBusy
                  ? "匹配相似区域中"
                  : tool.count > 1
                    ? `全部脱敏 ${tool.count} 处`
                    : "脱敏"
              }
              onClick={() => onMarkRegion?.(true)}
            />
            {tool.count > 1 && (
              <RowButton
                tone="secondary"
                disabled={tool.ocrBusy}
                icon={<Crosshair size={15} aria-hidden="true" />}
                label="仅脱敏此处"
                rhs="1处"
                title="只脱敏当前框选的这一处"
                ariaLabel="仅脱敏此处"
                onClick={() => onMarkRegion?.(false)}
              />
            )}
            {onRecognizeRegionText && (
              <>
                <div className="st-sep" role="separator" />
                <RowButton
                  tone={tool.ocrBusy ? "busy" : "ocr"}
                  disabled={tool.ocrBusy}
                  icon={
                    tool.ocrBusy ? (
                      <Loader2 size={15} className="st-spin" aria-hidden="true" />
                    ) : (
                      <ScanText size={15} aria-hidden="true" />
                    )
                  }
                  label={tool.ocrBusy ? "正在识别文字…" : "识别框内文字"}
                  rhs="OCR"
                  title="识别框内的文字并按文本字段替换脱敏"
                  ariaLabel={tool.ocrBusy ? "正在识别文字" : "识别框内文字"}
                  onClick={onRecognizeRegionText}
                />
              </>
            )}
          </>
        ) : (
          <>
            {hasRegionConfirm && (
              <RowButton
                tone="primary"
                icon={
                  similarAddCount > 0 || tool.count > 1 ? (
                    <CopyPlus size={15} aria-hidden="true" />
                  ) : (
                    <EyeOff size={15} aria-hidden="true" />
                  )
                }
                label={
                  tool.confirmed !== false && similarAddCount > 0
                    ? "脱敏其余相似"
                    : similarAddCount > 0 || tool.count > 1
                      ? "全部脱敏"
                      : "脱敏"
                }
                rhs={
                  tool.confirmed !== false && similarAddCount > 0
                    ? `+${similarAddCount}处`
                    : similarAddCount > 0 || tool.count > 1
                      ? `${totalWithSimilar}处 · N`
                      : "N"
                }
                title={
                  similarAddCount > 0
                    ? `已自动识别其余 ${similarAddCount} 处未脱敏的相似区域，点击一键补全脱敏`
                    : "脱敏当前区域"
                }
                ariaLabel={
                  tool.confirmed !== false && similarAddCount > 0
                    ? `脱敏其余相似 ${similarAddCount} 处`
                    : similarAddCount > 0 || tool.count > 1
                      ? `全部脱敏 ${totalWithSimilar} 处`
                      : "脱敏"
                }
                onClick={() => onMarkRegion?.(true)}
              />
            )}
            {tool.confirmed === false && tool.count > 1 && (
              <RowButton
                tone="secondary"
                icon={<Crosshair size={15} aria-hidden="true" />}
                label="仅脱敏此处"
                rhs="1处"
                title="只脱敏当前选中的这一处"
                ariaLabel="仅脱敏此处"
                onClick={() => onMarkRegion?.(false)}
              />
            )}
            {hasRegionConfirm && <div className="st-sep" role="separator" />}
            {tool.count > 1 ? (
              <>
                <RowButton
                  tone="danger-soft"
                  icon={<CircleMinus size={15} aria-hidden="true" />}
                  label="仅取消此处"
                  rhs="Shift+X"
                  title="仅取消当前这 1 处（Shift + X）"
                  ariaLabel="仅取消此处"
                  onClick={onRemoveOne}
                />
                <RowButton
                  tone={hasRegionConfirm ? "danger-sub" : "danger"}
                  icon={<Ban size={15} aria-hidden="true" />}
                  label="取消全部"
                  rhs={`${tool.count}处 · X`}
                  title={`取消本文件里全部 ${tool.count} 处脱敏（X）`}
                  ariaLabel={`取消全部 ${tool.count} 处`}
                  onClick={onRemoveAll}
                />
              </>
            ) : (
              <RowButton
                tone={hasRegionConfirm ? "danger-sub" : "danger"}
                icon={<Ban size={15} aria-hidden="true" />}
                label="取消脱敏"
                rhs="X"
                title="取消此处脱敏（X）"
                ariaLabel="取消脱敏"
                onClick={onRemoveAll}
              />
            )}
          </>
        )}
      </div>,
      document.body,
    );
  }

  const inBlacklist = Boolean(tool.inBlacklist);
  const inWhitelist = Boolean(tool.inWhitelist);
  const colCount = onMarkTableRanges ? tool.tableVector?.columnRanges?.length || 0 : 0;
  const rowCount = onMarkTableRanges ? tool.tableVector?.rowRanges?.length || 0 : 0;
  const hasTableExtras = !existing && !inBlacklist && !inWhitelist && (colCount > 1 || rowCount > 1);
  const hasStandardDictActions =
    (existing && !inBlacklist && !inWhitelist && (Boolean(onWhitelist) || Boolean(onBlacklist)))
    || (!existing && !inBlacklist && !inWhitelist && (Boolean(onWhitelist) || Boolean(onBlacklist)));

  return createPortal(
    <div
      ref={ref}
      className="selection-toolbar"
      style={style}
      role="toolbar"
      aria-label={existing ? "管理已脱敏字段" : "标记选中的文字"}
    >
      {inBlacklist && (
        <>
          <div
            className="st-row st-status-bl"
            title="该词当前在全局黑名单中，默认所有文件强制脱敏"
          >
            <span className="st-row-lhs">
              <ShieldAlert size={15} aria-hidden="true" />
              <span className="st-row-label">已在黑名单</span>
            </span>
            <span className="st-row-rhs" aria-hidden="true">全局强制</span>
          </div>
          <div className="st-sep" role="separator" />
        </>
      )}
      {!inBlacklist && inWhitelist && (
        <>
          <div
            className="st-row st-status-wl"
            title="该词当前在全局白名单中，默认自动跳过不脱敏"
          >
            <span className="st-row-lhs">
              <ShieldCheck size={15} aria-hidden="true" />
              <span className="st-row-label">已在白名单</span>
            </span>
            <span className="st-row-rhs" aria-hidden="true">默认跳过</span>
          </div>
          <div className="st-sep" role="separator" />
        </>
      )}
      <TypeMenu
        value={tool.type}
        options={typeOptions}
        recommendedTypes={tool.recommendedTypes}
        onCreateCustomType={onCreateCustomType}
        onChange={onType}
        variant="menu-row"
        label="类型"
      />
      <div className="st-sep" role="separator" />
      {existing ? (
        inBlacklist ? (
          <>
            {tool.count > 1 ? (
              <>
                <RowButton
                  tone="danger-soft"
                  icon={<CircleMinus size={15} aria-hidden="true" />}
                  label="仅取消此处"
                  rhs="Shift+X"
                  title="仅取消当前这 1 处（Shift + X）"
                  ariaLabel="仅取消此处"
                  onClick={onRemoveOne}
                />
                <RowButton
                  tone="danger"
                  icon={<Ban size={15} aria-hidden="true" />}
                  label="仅本文件取消"
                  rhs={`${tool.count}处 · X`}
                  title="仅在本文件内取消该词脱敏，全局黑名单对其他文件仍生效（X）"
                  ariaLabel={`仅本文件取消 ${tool.count} 处`}
                  onClick={onRemoveAll}
                />
              </>
            ) : (
              <RowButton
                tone="danger"
                icon={<Ban size={15} aria-hidden="true" />}
                label="仅本文件取消"
                rhs="X"
                title="仅在本文件内取消此处脱敏，全局黑名单对其他文件仍生效（X）"
                ariaLabel="仅本文件取消"
                onClick={onRemoveAll}
              />
            )}
            {onRemoveFromBlacklist && (
              <>
                <div className="st-sep" role="separator" />
                <RowButton
                  tone="blacklist-action"
                  icon={<ShieldOff size={15} aria-hidden="true" />}
                  label="移出黑名单"
                  rhs="全局"
                  title="从全局黑名单移除，并取消本文件脱敏"
                  ariaLabel="移出黑名单"
                  onClick={onRemoveFromBlacklist}
                />
              </>
            )}
          </>
        ) : inWhitelist ? (
          <>
            {tool.count > 1 ? (
              <>
                <RowButton
                  tone="danger-soft"
                  icon={<CircleMinus size={15} aria-hidden="true" />}
                  label="仅取消此处"
                  rhs="Shift+X"
                  title="仅取消当前这 1 处（Shift + X）"
                  ariaLabel="仅取消此处"
                  onClick={onRemoveOne}
                />
                <RowButton
                  tone="enable"
                  icon={<RotateCcw size={15} aria-hidden="true" />}
                  label="恢复白名单跳过"
                  rhs={`${tool.count}处 · X`}
                  title="取消本文件内的临时脱敏，恢复白名单跳过状态（X）"
                  ariaLabel={`恢复白名单跳过 ${tool.count} 处`}
                  onClick={onRemoveAll}
                />
              </>
            ) : (
              <RowButton
                tone="enable"
                icon={<RotateCcw size={15} aria-hidden="true" />}
                label="恢复白名单跳过"
                rhs="X"
                title="取消本文件内的临时脱敏，恢复白名单跳过状态（X）"
                ariaLabel="恢复白名单跳过"
                onClick={onRemoveAll}
              />
            )}
            {onRemoveFromWhitelist && (
              <>
                <div className="st-sep" role="separator" />
                <RowButton
                  tone="whitelist-action"
                  icon={<ShieldOff size={15} aria-hidden="true" />}
                  label="移出白名单"
                  rhs="全局"
                  title="从全局白名单移除，保持本文件及后续文件脱敏"
                  ariaLabel="移出白名单"
                  onClick={onRemoveFromWhitelist}
                />
              </>
            )}
          </>
        ) : (
          <>
            {tool.count > 1 ? (
              <>
                <RowButton
                  tone="danger-soft"
                  icon={<CircleMinus size={15} aria-hidden="true" />}
                  label="仅取消此处"
                  rhs="Shift+X"
                  title="仅取消当前这 1 处（Shift + X）"
                  ariaLabel="仅取消此处"
                  onClick={onRemoveOne}
                />
                <RowButton
                  tone="danger"
                  icon={<Ban size={15} aria-hidden="true" />}
                  label="取消全部"
                  rhs={`${tool.count}处 · X`}
                  title={`取消本文件里全部 ${tool.count} 处脱敏（X）`}
                  ariaLabel={`取消全部 ${tool.count} 处`}
                  onClick={onRemoveAll}
                />
              </>
            ) : (
              <RowButton
                tone="danger"
                icon={<Ban size={15} aria-hidden="true" />}
                label="取消脱敏"
                rhs="X"
                title="取消此处脱敏（X）"
                ariaLabel="取消脱敏"
                onClick={onRemoveAll}
              />
            )}
            {hasStandardDictActions && (
              <>
                <div className="st-sep" role="separator" />
                {onWhitelist && (
                  <RowButton
                    tone="whitelist-action"
                    icon={<ShieldCheck size={15} aria-hidden="true" />}
                    label="加入白名单"
                    rhs="跳过"
                    title="取消本文件脱敏并加入白名单，后续所有文件遇到该词自动免脱敏"
                    ariaLabel="加入白名单"
                    onClick={onWhitelist}
                  />
                )}
                {onBlacklist && (
                  <RowButton
                    tone="blacklist-action"
                    icon={<ShieldAlert size={15} aria-hidden="true" />}
                    label="加入黑名单"
                    rhs="强制"
                    title="将该词加入全局黑名单，后续所有文件遇到该词均强制脱敏"
                    ariaLabel="加入黑名单"
                    onClick={onBlacklist}
                  />
                )}
              </>
            )}
          </>
        )
      ) : inBlacklist ? (
        <>
          <RowButton
            tone="enable"
            icon={<RotateCcw size={15} aria-hidden="true" />}
            label="恢复本文件脱敏"
            rhs={tool.count > 1 ? `${tool.count}处 · N` : "N"}
            title="恢复当前文件内该黑名单条目的强制脱敏（N）"
            ariaLabel={tool.count > 1 ? `恢复本文件脱敏 ${tool.count} 处` : "恢复本文件脱敏"}
            onClick={() => onMark(true)}
          />
          {tool.count > 1 && tool.range && (
            <RowButton
              tone="secondary"
              icon={<Crosshair size={15} aria-hidden="true" />}
              label="仅脱敏此处"
              rhs="1处"
              title="只脱敏当前选中的这一处"
              ariaLabel="仅脱敏此处"
              onClick={() => onMark(false)}
            />
          )}
          {onRemoveFromBlacklist && (
            <>
              <div className="st-sep" role="separator" />
              <RowButton
                tone="blacklist-action"
                icon={<ShieldOff size={15} aria-hidden="true" />}
                label="移出黑名单"
                rhs="全局"
                title="从全局黑名单移除，后续文件不再强制脱敏"
                ariaLabel="移出黑名单"
                onClick={onRemoveFromBlacklist}
              />
            </>
          )}
        </>
      ) : inWhitelist ? (
        <>
          <RowButton
            tone="primary"
            icon={<EyeOff size={15} aria-hidden="true" />}
            label="仅本文件脱敏"
            rhs={tool.count > 1 ? `${tool.count}处 · N` : "N"}
            title="保留全局白名单不变，仅在当前这一份文件内脱敏该词（N）"
            ariaLabel={tool.count > 1 ? `仅本文件脱敏 ${tool.count} 处` : "仅本文件脱敏"}
            onClick={() => onMark(true)}
          />
          {tool.count > 1 && tool.range && (
            <RowButton
              tone="secondary"
              icon={<Crosshair size={15} aria-hidden="true" />}
              label="仅脱敏此处"
              rhs="1处"
              title="只脱敏当前选中的这一处"
              ariaLabel="仅脱敏此处"
              onClick={() => onMark(false)}
            />
          )}
          {onRemoveWhitelistAndMark && (
            <>
              <div className="st-sep" role="separator" />
              <RowButton
                tone="whitelist-action"
                icon={<ShieldOff size={15} aria-hidden="true" />}
                label="移出白并脱敏"
                rhs="全局"
                title="从全局白名单移除，并在本文件内脱敏该词"
                ariaLabel="移出白并脱敏"
                onClick={onRemoveWhitelistAndMark}
              />
            </>
          )}
        </>
      ) : (
        <>
          <RowButton
            tone="primary"
            icon={<EyeOff size={15} aria-hidden="true" />}
            label={tool.count > 1 ? "全部脱敏" : "脱敏"}
            rhs={tool.count > 1 ? `${tool.count}处 · N` : "N"}
            title={tool.count > 1 ? `将全文全部 ${tool.count} 处匹配批量脱敏（N）` : "标记（N）"}
            ariaLabel={tool.count > 1 ? `全部脱敏 ${tool.count} 处` : "脱敏"}
            onClick={() => onMark(true)}
          />
          {tool.count > 1 && tool.range && (
            <RowButton
              tone="secondary"
              icon={<Crosshair size={15} aria-hidden="true" />}
              label="仅脱敏此处"
              rhs="1处"
              title="只脱敏当前选中的这一处"
              ariaLabel="仅脱敏此处"
              onClick={() => onMark(false)}
            />
          )}
          {hasTableExtras && (
            <>
              <div className="st-sep" role="separator" />
              {colCount > 1 && (
                <RowButton
                  tone="secondary"
                  icon={<Columns3 size={15} aria-hidden="true" />}
                  label="整列脱敏"
                  rhs={`${colCount}格`}
                  title="将该单元格所在列的全部数据格批量脱敏（默认跳过首行表头）"
                  ariaLabel={`整列脱敏 ${colCount} 格`}
                  onClick={() => onMarkTableRanges(tool.tableVector.columnRanges, tool.type, "整列")}
                />
              )}
              {rowCount > 1 && (
                <RowButton
                  tone="secondary"
                  icon={<Rows3 size={15} aria-hidden="true" />}
                  label="整行脱敏"
                  rhs={`${rowCount}格`}
                  title="将该单元格所在行的全部非空单元格批量脱敏"
                  ariaLabel={`整行脱敏 ${rowCount} 格`}
                  onClick={() => onMarkTableRanges(tool.tableVector.rowRanges, tool.type, "整行")}
                />
              )}
            </>
          )}
          {hasStandardDictActions && (
            <>
              <div className="st-sep" role="separator" />
              {onWhitelist && !inWhitelist && (
                <RowButton
                  tone="whitelist-action"
                  icon={<ShieldCheck size={15} aria-hidden="true" />}
                  label="加入白名单"
                  rhs="跳过"
                  title="将该词加入全局白名单，后续所有文件遇到该词自动免脱敏"
                  ariaLabel="加入白名单"
                  onClick={onWhitelist}
                />
              )}
              {onBlacklist && !inBlacklist && (
                <RowButton
                  tone="blacklist-action"
                  icon={<ShieldAlert size={15} aria-hidden="true" />}
                  label="加入黑名单"
                  rhs="强制"
                  title="脱敏该词并加入黑名单，后续所有文件遇到该词均全局强制脱敏"
                  ariaLabel="加入黑名单"
                  onClick={onBlacklist}
                />
              )}
            </>
          )}
        </>
      )}
    </div>,
    document.body,
  );
}
