import { ESTIMATED_ROW_HEIGHT, joinRanges, layoutSegments, mergeExtents, needsNewWindow, rowContaining, rowOffsets, rowsInView, sheetIndexContaining, windowAround } from "./excel-virtual";
import { PdfPreviewFrame } from "../pdf/pdf-preview";
import { cellsInRowOrder, collectSheetColumnCells, collectSheetRowCells, isVerticalExcelCell, rowCoveredColumns, sheetWidth } from "./excel-grid";
import { columnLetter, parseSpreadsheetSheets, renderRedactedSlice, renderRestoredText, renderSourceText } from "../text/text-marks";
import { createExcelItemIndex } from "./excel-cell-index";
import { normalizeWorkbookSheets } from "./excel-virtual";
import { ExcelSheetNavigation } from "./excel-sheet-navigation";
import { pointSlice, redactBySpans } from "../../review/span-contract";
import React, { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";

export function ExcelDocumentView({
  text,
  workbook,
  previewPdf,
  previewPdfError,
  items,
  itemLayout,
  selectedId,
  onSelect,
  mode,
  emptyText,
  peerText,
  excelView,
  onExcelZoom,
  onExcelSheet,
  excelLoadState,
  pickable,
  pickedCells,
  onToggleCell,
}) {
  if (!workbook && (excelLoadState?.pending || excelLoadState?.error)) {
    return <ExcelSheetLoading state={excelLoadState} />;
  }
  if (emptyText && typeof emptyText !== "string" && !workbook && !previewPdf) {
    return <div className="redact-progress-host">{emptyText}</div>;
  }
  if (mode === "redacted" && !items?.length && !workbook) {
    return <div className="xlsx-office-cover">{emptyText || "上传后会自动脱敏"}</div>;
  }
  if (workbook || (!previewPdf && !previewPdfError && text)) {
    return (
      <ExcelWorkbookView
        text={text}
        workbook={workbook}
        items={items}
        selectedId={selectedId}
        onSelect={onSelect}
        mode={mode}
        peerText={peerText}
        excelView={excelView}
        onExcelZoom={onExcelZoom}
        onExcelSheet={onExcelSheet}
        excelLoadState={excelLoadState}
        pickable={pickable}
        pickedCells={pickedCells}
        onToggleCell={onToggleCell}
      />
    );
  }
  if (previewPdf) {
    return (
      <PdfPreviewFrame
        source={previewPdf}
        emptyText={emptyText}
        items={items}
        itemLayout={itemLayout}
        selectedId={selectedId}
        onSelect={onSelect}
        mode={mode}
        peerText={peerText}
        zoom={excelView?.zoom ?? 1}
        onZoomChange={onExcelZoom}
      />
    );
  }
  if (previewPdfError) {
    return <div className="xlsx-office-cover xlsx-office-error">{previewPdfError}</div>;
  }
  if (emptyText && typeof emptyText !== "string") {
    return <div className="redact-progress-host">{emptyText}</div>;
  }
  return <div className="xlsx-office-cover">{emptyText || "暂无表格"}</div>;
}

export function ExcelPreviewFrame({ html, emptyText }) {
  if (!html) return <div className="xlsx-office-cover">{emptyText || "暂无表格"}</div>;
  return (
    <iframe
      className="xlsx-preview-frame"
      title="Excel 预览"
      sandbox="allow-same-origin"
      srcDoc={html}
    />
  );
}

export function ExcelSheetLoading({ state }) {
  return (
    <div className="xlsx-loading" role={state?.error ? "alert" : "status"} aria-live="polite" aria-busy={!state?.error}>
      <strong>{state?.error ? "子表加载失败" : "正在加载子表…"}</strong>
      <span>{state?.error || "数据较多时可能需要稍等片刻"}</span>
      {state?.error && <button type="button" onClick={state.retry}>重新加载</button>}
    </div>
  );
}

export function ExcelWorkbookView({
  text,
  workbook,
  items,
  selectedId,
  onSelect,
  mode,
  peerText,
  pickable,
  pickedCells,
  onToggleCell,
  excelView,
  onExcelZoom,
  onExcelSheet,
  excelLoadState,
}) {
  const nativeSheets = useMemo(() => normalizeWorkbookSheets(workbook), [workbook]);
  const fallbackSheets = nativeSheets.length ? [] : parseSpreadsheetSheets(text);
  const sheets = nativeSheets.length ? nativeSheets : fallbackSheets;
  const zoom = excelView?.zoom ?? 1;
  const activeIndex = Math.min(excelView?.sheetIndex || 0, Math.max(0, sheets.length - 1));
  const tabsRef = useRef(null);

  useEffect(() => {
    const container = tabsRef.current;
    if (!container) return;
    const activeBtn = container.querySelector(".xlsx-sheet-tab.active");
    if (activeBtn && typeof activeBtn.scrollIntoView === "function") {
      activeBtn.scrollIntoView({ block: "nearest", inline: "nearest" });
    }
  }, [activeIndex, sheets.length]);

  if (!sheets.length) return "暂无表格";
  const sheet = sheets[activeIndex];
  const native = Boolean(nativeSheets.length);

  return (
    <div className="xlsx-workbook">
      <div className="xlsx-pdf-toolbar">
        <button type="button" onClick={() => onExcelZoom?.(Math.max(0.4, Math.round((zoom - 0.25) * 100) / 100))} disabled={zoom <= 0.4}>
          −
        </button>
        <span>{Math.round(zoom * 100)}%</span>
        <button type="button" onClick={() => onExcelZoom?.(Math.min(3, Math.round((zoom + 0.25) * 100) / 100))} disabled={zoom >= 3}>
          +
        </button>
      </div>
      <section className="xlsx-sheet-wrap">
        <div className="xlsx-scroll">
          <div className="xlsx-zoom-surface" style={{ zoom }}>
          {native && !Array.isArray(sheet.rows) ? (
            <ExcelSheetLoading state={excelLoadState} />
          ) : native ? (
            <NativeExcelSheet
              key={activeIndex}
              sheet={sheet}
              items={items}
              selectedId={selectedId}
              onSelect={onSelect}
              mode={mode}
              zoom={zoom}
              pickable={pickable}
              pickedCells={pickedCells}
              onToggleCell={onToggleCell}
            />
          ) : (
            <FallbackExcelSheet
              sheet={sheet}
              items={items}
              selectedId={selectedId}
              onSelect={onSelect}
              mode={mode}
              pickable={pickable}
              pickedCells={pickedCells}
              onToggleCell={onToggleCell}
            />
          )}
          </div>
        </div>
        {sheets.length > 1 && (
          <div className="xlsx-sheet-tabs">
            <ExcelSheetNavigation sheets={sheets} activeIndex={activeIndex} onSelect={onExcelSheet} />
            <div className="xlsx-sheet-tab-list" ref={tabsRef}>
              {sheets.map((item, index) => (
                <button
                  key={`${item.name || "sheet"}-${index}`}
                  type="button"
                  className={index === activeIndex ? "xlsx-sheet-tab active" : "xlsx-sheet-tab"}
                  aria-current={index === activeIndex ? "true" : undefined}
                  title={item.name || `Sheet${index + 1}`}
                  onClick={() => onExcelSheet?.(index)}
                >
                  {item.name || `Sheet${index + 1}`}
                </button>
              ))}
            </div>
          </div>
        )}
      </section>
    </div>
  );
}

export function NativeExcelSheet({ sheet, items, selectedId, onSelect, mode, zoom = 1, pickable, pickedCells, onToggleCell }) {
  const rows = useMemo(() => sheet.rows || [], [sheet]);
  const columns = sheet.columns || [];
  const width = useMemo(() => sheetWidth(sheet), [sheet]);
  const coveredByRow = useMemo(() => rowCoveredColumns(rows, width), [rows, width]);
  const extents = useMemo(() => mergeExtents(rows), [rows]);
  const index = useMemo(() => createExcelItemIndex(items), [items]);
  const tableRef = useRef(null);
  const measuredRef = useRef(new Map());
  const [measureTick, setMeasureTick] = useState(0);
  const estimate = (row) => Math.max(Number(row?.height) || 0, ESTIMATED_ROW_HEIGHT);
  const offsets = useMemo(
    () => rowOffsets(rows, (row, rowIndex) => measuredRef.current.get(rowIndex) ?? estimate(row)),
    [rows, measureTick]
  );
  const [windowRange, setWindowRange] = useState(() =>
    windowAround({ start: 0, end: Math.min(rows.length, 40) }, rows.length, extents)
  );
  const selectedRow = useMemo(() => {
    if (!selectedId) return -1;
    const item = (items || []).find((candidate) => candidate.id === selectedId);
    return item ? rowContaining(rows, item.start) : -1;
  }, [rows, items, selectedId]);
  // 定位 scrolls to the selected mark right after this render, so its row must already exist.
  const pinned = selectedRow >= 0 ? windowAround({ start: selectedRow, end: selectedRow + 1 }, rows.length, extents, 6) : null;
  useEffect(() => {
    if (selectedRow >= 0) {
      setWindowRange(windowAround({ start: selectedRow, end: selectedRow + 1 }, rows.length, extents));
    }
  }, [selectedRow, rows.length, extents]);
  const segments = layoutSegments(joinRanges([windowRange, pinned]), offsets);

  const latestRef = useRef(null);
  latestRef.current = { offsets, windowRange, zoom, extents, count: rows.length };
  const scheduleRef = useRef(null);
  useEffect(() => {
    const table = tableRef.current;
    const scroller = table?.closest(".xlsx-scroll");
    const body = table?.tBodies[0];
    if (!scroller || !body) return undefined;
    let frame = 0;
    const update = () => {
      frame = 0;
      const latest = latestRef.current;
      const scale = latest.zoom > 0 ? latest.zoom : 1;
      const top = (scroller.getBoundingClientRect().top - body.getBoundingClientRect().top) / scale;
      const view = rowsInView(latest.offsets, top, top + scroller.clientHeight / scale);
      if (!needsNewWindow(latest.windowRange, view, latest.count)) return;
      setWindowRange(windowAround(view, latest.count, latest.extents));
    };
    const schedule = () => {
      if (!frame) frame = window.requestAnimationFrame(update);
    };
    scheduleRef.current = schedule;
    scroller.addEventListener("scroll", schedule, { passive: true });
    const resize = typeof ResizeObserver === "function" ? new ResizeObserver(schedule) : null;
    resize?.observe(scroller);
    schedule();
    return () => {
      scheduleRef.current = null;
      scroller.removeEventListener("scroll", schedule);
      resize?.disconnect();
      if (frame) window.cancelAnimationFrame(frame);
    };
  }, []);
  useEffect(() => {
    scheduleRef.current?.();
  }, [offsets, zoom]);

  // Spacer heights come from estimates until a row has been on screen once.
  useLayoutEffect(() => {
    const body = tableRef.current?.tBodies[0];
    if (!body) return;
    const scale = zoom > 0 ? zoom : 1;
    let changed = false;
    for (const tr of body.querySelectorAll("tr[data-row-index]")) {
      const rowIndex = Number(tr.dataset.rowIndex);
      const height = tr.getBoundingClientRect().height / scale;
      if (!(height > 0)) continue;
      const used = measuredRef.current.get(rowIndex) ?? estimate(rows[rowIndex]);
      measuredRef.current.set(rowIndex, height);
      if (Math.abs(used - height) > 0.5) changed = true;
    }
    if (changed) setMeasureTick((tick) => tick + 1);
  });

  const renderRow = (row, rowIndex) => {
    if (row.hidden) return null;
    const rowCells = pickable ? collectSheetRowCells(sheet, rowIndex).cells : [];
    const rowAllPicked = pickable && rowCells.length > 0 && rowCells.every((c) => isCellPicked(pickedCells, c));
    return (
      <tr key={row.number ?? `row-${rowIndex}`} data-row-index={rowIndex} style={row.height ? { height: row.height } : undefined}>
        <th
          className={`xlsx-row-head${pickable ? " xlsx-head-pickable" : ""}${rowAllPicked ? " xlsx-head-picked" : ""}`}
          onMouseDown={pickable ? preventExcelHeaderTextSelection : undefined}
          title={pickable ? `点击选中第 ${row.number ?? rowIndex + 1} 行全部非空单元格` : undefined}
          onClick={
            pickable
              ? (event) => {
                  preventExcelHeaderTextSelection(event);
                  const rowData = collectSheetRowCells(sheet, rowIndex);
                  if (!rowData.cells.length) {
                    if (!event.ctrlKey && !event.metaKey) onToggleCell?.({ clearSelection: true });
                    return;
                  }
                  onToggleCell?.({
                    batch: true,
                    ctrlKey: Boolean(event.ctrlKey),
                    metaKey: Boolean(event.metaKey),
                    kind: "row",
                    rowIndex,
                    label: `第 ${row.number ?? rowIndex + 1} 行`,
                    cells: rowData.cells,
                    allCells: rowData.cells,
                    headerCell: rowData.headerCell,
                    rect: event.currentTarget?.getBoundingClientRect?.(),
                  });
                }
              : undefined
          }
        >
          {row.number}
        </th>
        {cellsInRowOrder(row, width, coveredByRow[rowIndex]).map((cell) => (
          <td
            key={`${row.number}-${cell.c}`}
            className={`${excelPickClass(cell, pickable, pickedCells)}${isVerticalExcelCell(cell) ? " xlsx-cell-vertical" : ""}`}
            style={excelCellStyle(cell)}
            colSpan={cell.colspan > 1 ? cell.colspan : undefined}
            rowSpan={cell.rowspan > 1 ? cell.rowspan : undefined}
            data-source-start={cell.start}
            data-source-end={cell.end}
            onClick={pickable ? (event) => handlePickableCellClick(event, cell, onToggleCell) : undefined}
          >
            {renderExcelCell(cell, index, selectedId, onSelect, mode)}
          </td>
        ))}
      </tr>
    );
  };

  return (
    <table ref={tableRef} className="xlsx-grid xlsx-grid-native">
      <colgroup>
        <col className="xlsx-row-head-col" />
        {Array.from({ length: width }, (_, index) => (
          <col key={index} style={{ width: columns[index]?.hidden ? 0 : columns[index]?.width || 72 }} />
        ))}
      </colgroup>
      <thead>
        <tr>
          <th className="xlsx-corner" />
          {Array.from({ length: width }, (_, colIdx) => {
            const colCells = pickable ? collectSheetColumnCells(sheet, colIdx, { skipHeader: true }).cells : [];
            const colAllPicked = pickable && colCells.length > 0 && colCells.every((c) => isCellPicked(pickedCells, c));
            return (
              <th
                key={colIdx}
                className={`xlsx-col-head${pickable ? " xlsx-head-pickable" : ""}${colAllPicked ? " xlsx-head-picked" : ""}`}
                onMouseDown={pickable ? preventExcelHeaderTextSelection : undefined}
                title={pickable ? `点击选中 ${columnLetter(colIdx)} 列数据（按住 Shift 点击包含首行表头）` : undefined}
                onClick={
                  pickable
                    ? (event) => {
                        preventExcelHeaderTextSelection(event);
                        const colData = collectSheetColumnCells(sheet, colIdx, { skipHeader: !event.shiftKey });
                        if (!colData.cells.length) {
                          if (!event.ctrlKey && !event.metaKey) onToggleCell?.({ clearSelection: true });
                          return;
                        }
                        onToggleCell?.({
                          batch: true,
                          ctrlKey: Boolean(event.ctrlKey),
                          metaKey: Boolean(event.metaKey),
                          kind: "column",
                          colIndex: colIdx,
                          label: `${columnLetter(colIdx)} 列`,
                          cells: colData.cells,
                          allCells: colData.allCells,
                          headerCell: colData.headerCell,
                          rect: event.currentTarget?.getBoundingClientRect?.(),
                        });
                      }
                    : undefined
                }
              >
                {columnLetter(colIdx)}
              </th>
            );
          })}
        </tr>
      </thead>
      <tbody>
        {segments.flatMap((segment) => {
          if (!segment.gap) {
            return rows.slice(segment.start, segment.end).map((row, offset) => renderRow(row, segment.start + offset));
          }
          if (!(segment.height > 0.5)) return [];
          return [
            <tr key={`gap-${segment.start}`} className="xlsx-gap" aria-hidden="true" style={{ height: segment.height }}>
              <td colSpan={width + 1} />
            </tr>,
          ];
        })}
      </tbody>
    </table>
  );
}

export function FallbackExcelSheet({ sheet, items, selectedId, onSelect, mode, pickable, pickedCells, onToggleCell }) {
  const index = useMemo(() => createExcelItemIndex(items), [items]);
  return (
    <table className="xlsx-grid">
      <thead>
        <tr>
          <th className="xlsx-corner" />
          {Array.from({ length: sheet.width }, (_, colIdx) => {
            const colCells = pickable ? collectSheetColumnCells(sheet, colIdx, { skipHeader: true }).cells : [];
            const colAllPicked = pickable && colCells.length > 0 && colCells.every((c) => isCellPicked(pickedCells, c));
            return (
              <th
                key={colIdx}
                className={`xlsx-col-head${pickable ? " xlsx-head-pickable" : ""}${colAllPicked ? " xlsx-head-picked" : ""}`}
                onMouseDown={pickable ? preventExcelHeaderTextSelection : undefined}
                title={pickable ? `点击选中 ${columnLetter(colIdx)} 列数据（按住 Shift 点击包含首行表头）` : undefined}
                onClick={
                  pickable
                    ? (event) => {
                        preventExcelHeaderTextSelection(event);
                        const colData = collectSheetColumnCells(sheet, colIdx, { skipHeader: !event.shiftKey });
                        if (!colData.cells.length) {
                          if (!event.ctrlKey && !event.metaKey) onToggleCell?.({ clearSelection: true });
                          return;
                        }
                        onToggleCell?.({
                          batch: true,
                          ctrlKey: Boolean(event.ctrlKey),
                          metaKey: Boolean(event.metaKey),
                          kind: "column",
                          colIndex: colIdx,
                          label: `${columnLetter(colIdx)} 列`,
                          cells: colData.cells,
                          allCells: colData.allCells,
                          headerCell: colData.headerCell,
                          rect: event.currentTarget?.getBoundingClientRect?.(),
                        });
                      }
                    : undefined
                }
              >
                {columnLetter(colIdx)}
              </th>
            );
          })}
        </tr>
      </thead>
      <tbody>
        {sheet.rows.map((row, rowIndex) => {
          const rowCells = pickable ? collectSheetRowCells(sheet, rowIndex).cells : [];
          const rowAllPicked = pickable && rowCells.length > 0 && rowCells.every((c) => isCellPicked(pickedCells, c));
          return (
            <tr key={rowIndex}>
              <th
                className={`xlsx-row-head${pickable ? " xlsx-head-pickable" : ""}${rowAllPicked ? " xlsx-head-picked" : ""}`}
                onMouseDown={pickable ? preventExcelHeaderTextSelection : undefined}
                title={pickable ? `点击选中第 ${rowIndex + 1} 行全部非空单元格` : undefined}
                onClick={
                  pickable
                    ? (event) => {
                        preventExcelHeaderTextSelection(event);
                        const rowData = collectSheetRowCells(sheet, rowIndex);
                        if (!rowData.cells.length) {
                          if (!event.ctrlKey && !event.metaKey) onToggleCell?.({ clearSelection: true });
                          return;
                        }
                        onToggleCell?.({
                          batch: true,
                          ctrlKey: Boolean(event.ctrlKey),
                          metaKey: Boolean(event.metaKey),
                          kind: "row",
                          rowIndex,
                          label: `第 ${rowIndex + 1} 行`,
                          cells: rowData.cells,
                          allCells: rowData.cells,
                          headerCell: rowData.headerCell,
                          rect: event.currentTarget?.getBoundingClientRect?.(),
                        });
                      }
                    : undefined
                }
              >
                {rowIndex + 1}
              </th>
              {row.map((cell, cellIndex) => (
                <td
                  key={cellIndex}
                  className={excelPickClass(cell, pickable, pickedCells)}
                  data-source-start={cell.start}
                  data-source-end={cell.end}
                  onClick={pickable ? (event) => handlePickableCellClick(event, cell, onToggleCell) : undefined}
                >
                  {renderExcelCell(cell, index, selectedId, onSelect, mode)}
                </td>
              ))}
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}

export function excelPickClass(cell, pickable, pickedCells) {
  const classes = ["xlsx-cell"];
  if (pickable) classes.push("xlsx-cell-pickable");
  if (isCellPicked(pickedCells, cell)) classes.push("xlsx-cell-picked");
  return classes.join(" ");
}

export function isCellPicked(pickedCells, cell) {
  return (pickedCells || []).some((item) => item.start === cell.start && item.end === cell.end);
}

// Header clicks choose a batch, never a native browser text range. Prevent
// Shift+mousedown range extension here without blocking text drags inside cells.
export function preventExcelHeaderTextSelection(event) {
  if (event.button !== 0) return;
  event.preventDefault();
  window.getSelection()?.removeAllRanges();
}

export function handlePickableCellClick(event, cell, onToggleCell) {
  if (!onToggleCell) return;
  const selection = window.getSelection();
  if (selection && !selection.isCollapsed) return;
  event.preventDefault();
  const cellText = String(cell.text || "").trim();
  if (!Number.isFinite(cell.start) || !Number.isFinite(cell.end) || !(cell.end > cell.start) || !cellText) {
    if (!event.ctrlKey && !event.metaKey) onToggleCell({ clearSelection: true });
    return;
  }
  onToggleCell({
    ...cell,
    ctrlKey: Boolean(event.ctrlKey),
    metaKey: Boolean(event.metaKey),
    originalText: cellText,
    value: cellText,
    rect: event.currentTarget?.getBoundingClientRect?.(),
  });
}

export function excelRunStyle(style) {
  if (!style || typeof style !== "object") return undefined;
  const css = {};
  if (style.color) css.color = style.color;
  if (style.bold === true) css.fontWeight = 700;
  else if (style.bold === false) css.fontWeight = 400;
  if (style.italic === true) css.fontStyle = "italic";
  else if (style.italic === false) css.fontStyle = "normal";
  const decorations = [];
  if (style.underline) decorations.push("underline");
  if (style.strike) decorations.push("line-through");
  if (decorations.length) css.textDecoration = decorations.join(" ");
  if (style.fontSize) css.fontSize = `${style.fontSize}px`;
  if (style.fontFamily) css.fontFamily = `"${style.fontFamily}", "Microsoft YaHei", "PingFang SC", sans-serif`;
  return Object.keys(css).length ? css : undefined;
}

function renderExcelRuns(runs, localItems, selectedId, onSelect) {
  let cursor = 0;
  return runs.map((run, idx) => {
    const runText = String(run.text || "");
    const runLen = Array.from(runText).length;
    const runStart = cursor;
    const runEnd = cursor + runLen;
    cursor = runEnd;
    const runItems = (localItems || [])
      .filter((item) => item.start >= runStart && item.end <= runEnd)
      .map((item) => ({ ...item, start: item.start - runStart, end: item.end - runStart }));
    const content = runItems.length
      ? renderSourceText(runText, runItems, selectedId, onSelect)
      : runText;
    const style = excelRunStyle(run.style);
    return style ? <span key={idx} style={style}>{content}</span> : <React.Fragment key={idx}>{content}</React.Fragment>;
  });
}

export function renderExcelCell(cell, index, selectedId, onSelect, mode) {
  if (mode === "redacted") {
    const overlapped = index.overlapping(cell).filter(
      (item) => pointSlice(cell.text || "", item.start - cell.start, item.end - cell.start) === item.original_text
    );
    const localItems = overlapped.length ? overlapped : index.redacted(cell);
    const local = localItems.map(item => ({...item,start:item.start-cell.start,end:item.end-cell.start}));
    let content = cell.text;
    try { content = redactBySpans(cell.text,local); } catch { /* Preserve visible text when coordinates do not belong to this revision. */ }
    if (!local.length && Array.isArray(cell.runs) && cell.runs.length) {
      return renderExcelRuns(cell.runs, [], selectedId, onSelect);
    }
    return renderRedactedSlice(content, local, selectedId, onSelect);
  }
  const source = String(cell.text || "");
  const runs = Array.isArray(cell.runs) && cell.runs.length ? cell.runs : null;
  if (!index.size) {
    if (runs) return renderExcelRuns(runs, [], selectedId, onSelect);
    return source || "\u00a0";
  }
  const localItems = index
    .overlapping(cell)
    .map(item => ({...item, start:item.start-cell.start, end:item.end-cell.start}))
    .filter(item => pointSlice(cell.text || "",item.start,item.end) === item.original_text);
  if (!localItems.length) {
    if (mode === "restored" && index.restored) {
      const matched = index.restored(cell);
      if (matched.length) return renderRestoredText(source, matched, selectedId, onSelect);
    }
    if (runs) return renderExcelRuns(runs, [], selectedId, onSelect);
    return source || "\u00a0";
  }
  if (runs) {
    let cursor = 0;
    const allWithinRuns = localItems.every((item) => {
      let c = 0;
      for (const run of runs) {
        const len = Array.from(String(run.text || "")).length;
        if (item.start >= c && item.end <= c + len) return true;
        c += len;
      }
      return false;
    });
    if (allWithinRuns) return renderExcelRuns(runs, localItems, selectedId, onSelect);
  }
  return renderSourceText(source, localItems, selectedId, onSelect);
}

function formatBorderCss(value) {
  const str = String(value || "").trim();
  if (!str) return undefined;
  return str.includes(" ") ? str : `1px solid ${str}`;
}

export function excelCellStyle(cell) {
  const style = cell.style || {};
  const css = {};
  if (style.background) css.background = style.background;
  if (style.color) css.color = style.color;
  if (style.bold) css.fontWeight = 700;
  if (style.italic) css.fontStyle = "italic";
  const decorations = [];
  if (style.underline) decorations.push("underline");
  if (style.strike) decorations.push("line-through");
  if (decorations.length) css.textDecoration = decorations.join(" ");
  if (style.fontSize) css.fontSize = `${style.fontSize}px`;
  if (style.fontFamily) css.fontFamily = `"${style.fontFamily}", "Microsoft YaHei", "PingFang SC", sans-serif`;
  if (style.align && style.align !== "general") css.textAlign = style.align;
  if (style.valign) css.verticalAlign = style.valign;
  if (isVerticalExcelCell({ style, text: cell.text, rowspan: cell.rowspan, colspan: cell.colspan })) {
    css.writingMode = "vertical-rl";
    css.textOrientation = "upright";
    css.whiteSpace = "nowrap";
    css.overflow = "visible";
  } else {
    css.whiteSpace = style.wrap ? "pre-wrap" : "pre";
  }
  if (style.borders?.top) css.borderTop = formatBorderCss(style.borders.top);
  if (style.borders?.right) css.borderRight = formatBorderCss(style.borders.right);
  if (style.borders?.bottom) css.borderBottom = formatBorderCss(style.borders.bottom);
  if (style.borders?.left) css.borderLeft = formatBorderCss(style.borders.left);
  return css;
}
