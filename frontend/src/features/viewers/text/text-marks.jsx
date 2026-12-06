import React, { useMemo } from "react";
import { appliedItems, clipRanges, isMaskedItem, maskedRanges, pairAppliedOccurrences, pairQueryOccurrences } from "../../review/entity-ranges";
import { entityLabel } from "../../review/item-groups";
import { locateHighlightRanges } from "../../review/restore-preview";
import { paginateDocumentBlocks } from "../../documents/document-pages";
import { pointCount, pointSlice, pointToUnit, unitToPointIndex } from "../../review/span-contract";

export function renderSourceText(text, items, selectedId, onSelect, peerText) {
  if (!text) return "No source preview";
  if (peerText && !items.every(item => pointSlice(text, item.start, item.end) === item.original_text)) {
    const ranges = pairAppliedOccurrences(text, peerText, appliedItems(items));
    if (!ranges.length) return text;
    return renderTokenMarks(
      text,
      ranges,
      selectedId,
      onSelect,
      "source-token",
      (item) => `${entityLabel(item.entity_type)}：${item.redacted_text}`
    );
  }
  items = appliedItems(items).map(item => ({...item, start: pointToUnit(text, item.start), end: pointToUnit(text, item.end)}));
  if (!items.length) return text;

  const nodes = [];
  let cursor = 0;
  for (const item of [...items].sort((left, right) => left.start - right.start)) {
    if (!hasValidRange(item) || item.start < cursor) continue;
    if (item.start > cursor) nodes.push(text.slice(cursor, item.start));
    const active = item.id === selectedId;
    nodes.push(
      <mark
        key={item.id}
        className={`source-token token-${item.entity_type.toLowerCase()}${active ? " active" : ""}`}
        data-entity-id={item.id}
        title={`${entityLabel(item.entity_type)}：${item.redacted_text}`}
        onClick={(event) => {
          if (typeof window !== "undefined" && !window.getSelection()?.isCollapsed) return;
          event.stopPropagation();
          onSelect(item.id, { scroll: false, revealResult: true, anchorRect: event.currentTarget?.getBoundingClientRect?.() });
        }}
      >
        {text.slice(item.start, item.end)}
      </mark>
    );
    cursor = item.end;
  }
  if (cursor < text.length) nodes.push(text.slice(cursor));
  return nodes;
}

export function renderRestoredText(text, items, selectedId, onSelect) {
  if (!text) return "暂无还原预览";
  if (!items.length) return text;
  const ranges = locateHighlightRanges(text, items, "original_text");
  if (!ranges.length) return text;
  return renderTokenMarks(text, ranges, selectedId, onSelect, "source-token", (item) => `${entityLabel(item.entity_type)}：${item.redacted_text}`);
}

export function renderRedactedText(text, items, selectedId, onSelect) {
  if (!text) return "暂无脱敏预览";
  if (!items.length) return text;

  const ranges = locateRedactedTokens(text, items);
  if (!ranges.length) return text;

  const nodes = [];
  let cursor = 0;
  for (const range of ranges) {
    if (range.start < cursor) continue;
    if (range.start > cursor) nodes.push(text.slice(cursor, range.start));
    const active = range.item.id === selectedId;
    nodes.push(
      <mark
        key={range.item.id}
        className={`redacted-token token-${range.item.entity_type.toLowerCase()}${active ? " active-token" : ""}`}
        data-entity-id={range.item.id}
        title={`${entityLabel(range.item.entity_type)}：${range.item.original_text}`}
        onClick={(event) => {
          if (typeof window !== "undefined" && !window.getSelection()?.isCollapsed) return;
          event.stopPropagation();
          onSelect(range.item.id, { scroll: false, revealResult: true, anchorRect: event.currentTarget?.getBoundingClientRect?.() });
        }}
      >
        {text.slice(range.start, range.end)}
      </mark>
    );
    cursor = range.end;
  }
  if (cursor < text.length) nodes.push(text.slice(cursor));
  return nodes;
}

export function locateRedactedTokens(text, items) {
  const applied = appliedItems(items);
  if (applied.length && applied.every(isMaskedItem)) return maskedRanges(text, applied);
  return pairQueryOccurrences(text, applied, (item) => item.redacted_text);
}

export function TextDocumentView({ text, items, selectedId, onSelect, mode, peerText }) {
  const ranges = useMemo(() => {
    if (!text || !items?.length) return [];
    if (mode === "restored") {
      return locateHighlightRanges(text, items, "original_text");
    }
    if (mode === "redacted") {
      return locateRedactedTokens(text, items);
    }
    if (peerText && !items.every((item) => pointSlice(text, item.start, item.end) === item.original_text)) {
      return pairAppliedOccurrences(text, peerText, appliedItems(items));
    }
    return appliedItems(items)
      .map((item) => ({ item, start: pointToUnit(text, item.start), end: pointToUnit(text, item.end) }))
      .filter((range) => hasValidRange(range))
      .sort((left, right) => left.start - right.start);
  }, [text, items, mode, peerText]);

  const content = useMemo(() => {
    if (!text) return mode === "restored" ? "暂无还原预览" : mode === "redacted" ? "暂无脱敏预览" : "No source preview";
    if (!ranges.length) return text;
    if (mode === "redacted") {
      return renderTokenMarks(
        text,
        ranges,
        selectedId,
        onSelect,
        "redacted-token",
        (item) => `${entityLabel(item.entity_type)}：${item.original_text}`,
        "active-token"
      );
    }
    return renderTokenMarks(
      text,
      ranges,
      selectedId,
      onSelect,
      "source-token",
      (item) => `${entityLabel(item.entity_type)}：${item.redacted_text}`
    );
  }, [text, ranges, selectedId, onSelect, mode]);

  if (mode === "restored") return content;
  return (
    <span data-source-start={0} data-source-end={pointCount(text)} data-source-exact="">
      {content}
    </span>
  );
}

export function hasValidRange(item) {
  return Number.isFinite(item?.start) && Number.isFinite(item?.end) && item.start >= 0 && item.end >= item.start;
}

export function PageDocumentView({ variant, text, items, selectedId, onSelect, mode, peerText, currentPage = 1 }) {
  const pages = useMemo(() => {
    const blocks = parseDocumentBlocks(text);
    const referenceBlocks = mode === "redacted" && peerText ? parseDocumentBlocks(peerText) : null;
    return paginateDocumentBlocks(blocks, 2200, referenceBlocks);
  }, [text, mode, peerText]);

  const activeRanges = useMemo(() => {
    if (!items?.length) return null;
    if (mode === "redacted") {
      return locateRedactedTokens(text, items);
    }
    if (mode === "restored") {
      return locateHighlightRanges(text, items, "original_text");
    }
    const exactSource = items.every((item) => pointSlice(text, item.start, item.end) === item.original_text);
    if (exactSource) {
      return appliedItems(items)
        .map((item) => ({ item, start: pointToUnit(text, item.start), end: pointToUnit(text, item.end) }))
        .sort((left, right) => left.start - right.start);
    }
    return peerText ? pairAppliedOccurrences(text, peerText, appliedItems(items)) : null;
  }, [text, items, mode, peerText]);

  // Blocks say where they sit in the text shown (source or redacted), so a selection maps
  // back to positions.
  const toPoint = useMemo(
    () => (mode === "source" || mode === "redacted" ? unitToPointIndex(text) : null),
    [text, mode]
  );
  const sourceSpan = (start, end) =>
    toPoint ? { "data-source-start": toPoint(start), "data-source-end": toPoint(end), "data-source-exact": "" } : {};

  // Virtualize large multi-page documents (>12 pages) so rendering an 8,000+ page
  // Word file renders only a small window around the active page instead of 100k DOM nodes.
  const VIRTUAL_THRESHOLD = 12;
  const WINDOW_RADIUS = 3;
  const isVirtualized = pages.length > VIRTUAL_THRESHOLD;
  const [viewPage, setViewPage] = React.useState(() => Math.min(Math.max(1, Number(currentPage) || 1), pages.length));
  React.useEffect(() => {
    const target = Math.min(Math.max(1, Number(currentPage) || 1), pages.length);
    setViewPage(target);
  }, [currentPage, pages.length]);

  const pageBoundaries = useMemo(() => {
    if (!isVirtualized) return null;
    return pages.map((page) => {
      let minStart = Infinity;
      let maxEnd = -1;
      for (const block of page) {
        if (block.kind === "table") {
          for (const row of block.rows || []) {
            for (const cell of row) {
              if (cell.start < minStart) minStart = cell.start;
              if (cell.end > maxEnd) maxEnd = cell.end;
            }
          }
        } else if (Number.isFinite(block.start)) {
          if (block.start < minStart) minStart = block.start;
          if (block.end > maxEnd) maxEnd = block.end;
        }
      }
      return { minStart, maxEnd };
    });
  }, [isVirtualized, pages]);

  // Jump automatically to the page holding the selected entity when user clicks a result row.
  React.useEffect(() => {
    if (!isVirtualized || !selectedId || !activeRanges?.length || !pageBoundaries) return;
    const hit = activeRanges.find((range) => range?.item?.id === selectedId);
    if (!hit) return;
    const foundIndex = pageBoundaries.findIndex(
      (b) => hit.start < b.maxEnd && hit.end > b.minStart
    );
    if (foundIndex >= 0) {
      setViewPage(foundIndex + 1);
    }
  }, [isVirtualized, selectedId, activeRanges, pageBoundaries]);

  const shownPage = Math.min(Math.max(1, isVirtualized ? viewPage : (Number(currentPage) || 1)), pages.length);
  const startPageIdx = isVirtualized ? Math.max(0, shownPage - 1 - WINDOW_RADIUS) : 0;
  const endPageIdx = isVirtualized ? Math.min(pages.length, shownPage + WINDOW_RADIUS) : pages.length;
  const visiblePages = pages.slice(startPageIdx, endPageIdx);

  return (
    <div className={`${variant}-canvas`}>
      {pages.length > 1 && (
        <div className="doc-page-toolbar" data-offset-skip="">
          {isVirtualized && (
            <button
              type="button"
              className="doc-page-nav"
              disabled={shownPage <= 1}
              onClick={() => setViewPage((p) => Math.max(1, p - 1))}
            >
              上一页
            </button>
          )}
          <span className="pdf-page-indicator" aria-label="当前页码">
            {shownPage} / {pages.length}
          </span>
          {isVirtualized && (
            <>
              <button
                type="button"
                className="doc-page-nav"
                disabled={shownPage >= pages.length}
                onClick={() => setViewPage((p) => Math.min(pages.length, p + 1))}
              >
                下一页
              </button>
              <label className="doc-page-jump">
                <span>跳至</span>
                <input
                  type="number"
                  min={1}
                  max={pages.length}
                  value={shownPage}
                  onChange={(event) => {
                    const next = Number(event.target.value);
                    if (Number.isFinite(next) && next >= 1) {
                      setViewPage(Math.min(Math.max(1, Math.trunc(next)), pages.length));
                    }
                  }}
                  aria-label="跳转到页码"
                />
              </label>
            </>
          )}
        </div>
      )}
      {visiblePages.map((page, relIndex) => {
        const pageIndex = startPageIdx + relIndex;
        return (
        <article key={pageIndex} className={`${variant}-page`} data-page-number={pageIndex + 1} aria-label={`第 ${pageIndex + 1} 页，共 ${pages.length} 页`}>
          {page.map((block, index) => {
            if (block.kind === "table") {
              return (
                <table key={index} className={`${variant}-table`}>
                  <tbody>
                    {block.rows.map((row, rowIndex) => (
                      <tr key={rowIndex}>
                        {row.map((cell, cellIndex) => (
                          <td key={cellIndex} {...sourceSpan(cell.start, cell.end)}>
                            {renderRange(text, cell.start, cell.end, items, selectedId, onSelect, mode, activeRanges)}
                          </td>
                        ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
              );
            }
            if (!block.text) return <div key={index} className={`${variant}-break`} />;
            return (
              <p key={index} className={`${variant}-paragraph`} {...sourceSpan(block.start, block.end)}>
                {renderRange(text, block.start, block.end, items, selectedId, onSelect, mode, activeRanges)}
              </p>
            );
          })}
          {pages.length > 1 && (
            <footer className={`${variant}-page-num`} data-offset-skip="">
              {pageIndex + 1} / {pages.length}
            </footer>
          )}
        </article>
        );
      })}
    </div>
  );
}

export function renderRange(text, start, end, items, selectedId, onSelect, mode, sourceRanges) {
  const slice = text.slice(start, end);
  if (!slice) return "\u00a0";
  if (!items?.length) return slice;
  if (mode === "redacted") {
    return renderTokenMarks(
      slice,
      clipRanges(sourceRanges || locateRedactedTokens(text, items), start, end),
      selectedId,
      onSelect,
      "redacted-token",
      (item) => `${entityLabel(item.entity_type)}：${item.original_text}`,
      "active-token"
    );
  }
  if (mode === "restored") {
    return renderTokenMarks(
      slice,
      clipRanges(sourceRanges || locateHighlightRanges(text, items, "original_text"), start, end),
      selectedId,
      onSelect,
      "source-token",
      (item) => `${entityLabel(item.entity_type)}：${item.redacted_text}`
    );
  }
  if (sourceRanges) {
    return renderTokenMarks(
      slice,
      clipRanges(sourceRanges, start, end),
      selectedId,
      onSelect,
      "source-token",
      (item) => `${entityLabel(item.entity_type)}：${item.redacted_text}`
    );
  }
  return renderSourceText(slice, itemsForSlice(items, start, end, slice), selectedId, onSelect);
}

export function renderTokenMarks(text, ranges, selectedId, onSelect, className, titleOf, activeClass = "active") {
  if (!ranges?.length) return text || "\u00a0";
  const nodes = [];
  let cursor = 0;
  for (const range of ranges) {
    if (range.start < cursor) continue;
    if (range.start > cursor) nodes.push(text.slice(cursor, range.start));
    const active = range.item.id === selectedId;
    nodes.push(
      <mark
        key={`${range.item.id}-${range.start}`}
        className={`${className} token-${range.item.entity_type.toLowerCase()}${active ? ` ${activeClass}` : ""}`}
        data-entity-id={range.item.id}
        title={titleOf(range.item)}
        onClick={(event) => {
          if (typeof window !== "undefined" && !window.getSelection()?.isCollapsed) return;
          event.stopPropagation();
          onSelect(range.item.id, { scroll: false, revealResult: true, anchorRect: event.currentTarget?.getBoundingClientRect?.() });
        }}
      >
        {text.slice(range.start, range.end)}
      </mark>
    );
    cursor = range.end;
  }
  if (cursor < text.length) nodes.push(text.slice(cursor));
  return nodes;
}

// Masked items must carry positions relative to `slice`.
export function renderRedactedSlice(slice, items, selectedId, onSelect) {
  const ranges = items.length && items.every(isMaskedItem)
    ? maskedRanges(slice, items)
    : pairQueryOccurrences(slice, items, (item) => item.redacted_text);
  return renderTokenMarks(
    slice,
    ranges,
    selectedId,
    onSelect,
    "redacted-token",
    (item) => `${entityLabel(item.entity_type)}：${item.original_text}`,
    "active-token"
  );
}

export function itemsForSlice(items, start, end, slice) {
  return items
    .filter((item) => item.start < end && item.end > start)
    .map((item) => ({
      ...item,
      start: Math.max(item.start, start) - start,
      end: Math.min(item.end, end) - start,
    }))
    .filter((item) => item.end > item.start && item.end <= slice.length);
}

export function parseSpreadsheetSheets(text) {
  const lines = splitDocumentLines(text);
  const groups = [];
  let current = { name: "", lines: [] };

  lines.forEach((line, index) => {
    const next = lines[index + 1];
    const isSheetTitle =
      Boolean(line.text) &&
      !line.text.includes("\t") &&
      Boolean(next?.text.includes("\t")) &&
      (current.lines.length === 0 || current.lines[current.lines.length - 1].text === "");

    if (isSheetTitle) {
      if (current.lines.some((item) => item.text)) groups.push(current);
      current = { name: line.text, lines: [] };
      return;
    }
    current.lines.push(line);
  });
  groups.push(current);
  return groups.map((sheet) => buildSheet(sheet.name, sheet.lines));
}

export function buildSheet(name, lines) {
  const rows = lines
    .filter((line, index) => line.text.length || index < lines.length - 1)
    .map((line) => parseTabRow(line.text, line.start));
  const width = Math.max(1, ...rows.map((row) => row.length));
  const padded = rows.map((row) => {
    if (row.length >= width) return row;
    const last = row[row.length - 1];
    const padStart = last ? last.end : 0;
    return row.concat(Array.from({ length: width - row.length }, () => ({ text: "", start: padStart, end: padStart })));
  });
  return { name, width, rows: padded.length ? padded : [[{ text: "", start: 0, end: 0 }]] };
}

export function parseDocumentBlocks(text) {
  const lines = splitDocumentLines(text);
  const blocks = [];
  let table = [];

  const flushTable = () => {
    if (!table.length) return;
    const width = Math.max(...table.map((row) => row.length));
    blocks.push({
      kind: "table",
      rows: table.map((row) => {
        if (row.length >= width) return row;
        const last = row[row.length - 1];
        return row.concat(Array.from({ length: width - row.length }, () => ({ text: "", start: last.end, end: last.end })));
      }),
    });
    table = [];
  };

  lines.forEach((line) => {
    if (line.text.includes("\t")) {
      table.push(parseTabRow(line.text, line.start));
      return;
    }
    flushTable();
    blocks.push({ kind: "p", text: line.text, start: line.start, end: line.end });
  });
  flushTable();
  return blocks;
}

export function splitDocumentLines(text) {
  const lines = [];
  let cursor = 0;
  const parts = text.split("\n");
  parts.forEach((part, index) => {
    lines.push({ text: part, start: cursor, end: cursor + part.length });
    cursor += part.length + (index < parts.length - 1 ? 1 : 0);
  });
  return lines;
}

export function parseTabRow(line, start) {
  const cells = [];
  let cursor = start;
  const parts = line.split("\t");
  parts.forEach((part, index) => {
    cells.push({ text: part, start: cursor, end: cursor + part.length });
    cursor += part.length + (index < parts.length - 1 ? 1 : 0);
  });
  return cells;
}

export function columnLetter(index) {
  let value = index + 1;
  let label = "";
  while (value > 0) {
    const remainder = (value - 1) % 26;
    label = String.fromCharCode(65 + remainder) + label;
    value = Math.floor((value - 1) / 26);
  }
  return label;
}
