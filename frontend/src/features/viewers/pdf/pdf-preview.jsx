import React, { useEffect, useMemo, useRef, useState } from "react";
import { getDocument, GlobalWorkerOptions, Util } from "pdfjs-dist/legacy/build/pdf.mjs";
import workerSrc from "pdfjs-dist/legacy/build/pdf.worker.min.mjs?url";
import { appliedItems, compactQuery, pairAcrossHaystacks, pairAppliedAcrossHaystacks } from "../../review/entity-ranges";

if (typeof ReadableStream !== "undefined" && !ReadableStream.prototype[Symbol.asyncIterator]) {
  const readableStreamAsyncIterator = function ({ preventCancel = false } = {}) {
    const reader = this.getReader();
    return {
      async next() {
        try {
          const result = await reader.read();
          if (result.done) reader.releaseLock();
          return result;
        } catch (error) {
          reader.releaseLock();
          throw error;
        }
      },
      async return(value) {
        if (!preventCancel) {
          const cancelPromise = reader.cancel(value);
          reader.releaseLock();
          await cancelPromise;
        } else {
          reader.releaseLock();
        }
        return { done: true, value };
      },
      [Symbol.asyncIterator]() {
        return this;
      },
    };
  };
  ReadableStream.prototype.values = readableStreamAsyncIterator;
  ReadableStream.prototype[Symbol.asyncIterator] = readableStreamAsyncIterator;
}

import { pdfResourceOptions } from "./pdf-options";
import { isPdfLink } from "./pdf-source";
import { pdfPreviewFailure } from "./pdf-preview-error";
import { marksFromPdfLayout } from "./pdf-item-layout";
import { extractOcrChars, mergePageCharsWithOcr, mergeTextCharsToRects, selectCharsInBox, weightedTextUnits } from "./pdf-layout";
import { enrichPageTextIndex, pdfCacheKey, sharedPdfPageCache } from "./pdf-page-cache";
export { extractOcrChars, selectCharsInBox };
import {
  boxesEqual,
  moveBBox,
  normalizeBBox,
} from "./pdf-box-edit.js";
import {
  pdfLiveMask,
  shouldUseLivePdfLayer,
} from "./pdf-preview-policy";
import {
  deoverlapMaskBoxes,
  fitBoxFontSize,
  visualRegionLabelBox,
} from "./pdf-mask-fit";
import { applyScrollMetrics, readScrollMetrics } from "../../../shared/scroll-sync";

GlobalWorkerOptions.workerSrc = workerSrc;
if (typeof document !== "undefined" && workerSrc && !document.querySelector(`link[data-pdf-worker="${workerSrc}"]`)) {
  const link = document.createElement("link");
  link.rel = "preload";
  link.as = "script";
  link.href = workerSrc;
  link.crossOrigin = "anonymous";
  link.setAttribute("data-pdf-worker", workerSrc);
  document.head.appendChild(link);
}

const BASE_SCALE = 1.35;
const MIN_ZOOM = 0.1;
const MAX_ZOOM = 3;

export function PdfPreviewError({ error, redacted, onRetry }) {
  const failure = pdfPreviewFailure(error);
  return (
    <div className="xlsx-office-cover xlsx-office-error pdf-preview-error" role="alert">
      <strong>{failure.title}</strong>
      {redacted && <span>已有脱敏结果不受影响。</span>}
      <span>{failure.detail}</span>
      <button type="button" onClick={() => failure.reloadPage ? window.location.reload() : onRetry()}>
        {failure.reloadPage ? "刷新页面" : "重新加载预览"}
      </button>
    </div>
  );
}

export function RedactedPdfPreviewFrame({
  source,
  liveSource,
  preferLive = false,
  regions = [],
  liveRedactionMode = "",
  ...props
}) {
  const rootRef = useRef(null);
  const [paintedFiles, setPaintedFiles] = useState(() => ({
    primary: source && sharedPdfPageCache.getImage(source, "1") ? source : "",
    live: liveSource && sharedPdfPageCache.getImage(liveSource, "1") ? liveSource : "",
  }));
  useEffect(() => {
    setPaintedFiles((current) => {
      const nextPrimary = source && sharedPdfPageCache.getImage(source, "1")
        ? source
        : current.primary === source
          ? current.primary
          : "";
      const nextLive = liveSource && sharedPdfPageCache.getImage(liveSource, "1")
        ? liveSource
        : current.live === liveSource
          ? current.live
          : "";
      if (nextPrimary === current.primary && nextLive === current.live) return current;
      return { primary: nextPrimary, live: nextLive };
    });
  }, [source, liveSource]);
  const primaryReady = Boolean(
    source && paintedFiles.primary === source
  );
  const liveReady = Boolean(
    liveSource && paintedFiles.live === liveSource
  );
  const showLive = shouldUseLivePdfLayer({
    hasPrimary: Boolean(source),
    primaryReady,
    hasLive: Boolean(liveSource),
    liveReady,
    preferLive,
  });
  usePdfLayerScrollSync(rootRef, props.scrollMetrics);

  if (!liveSource || liveSource === source) {
    return (
      <PdfPreviewFrame
        {...props}
        source={liveSource || source}
        regions={regions}
        liveRedactionMode={liveSource ? liveRedactionMode : ""}
      />
    );
  }

  return (
    <div ref={rootRef} className="pdf-preview-stack">
      <div
        className={`pdf-preview-layer${showLive ? " is-standby" : " is-active"}`}
        aria-hidden={showLive}
      >
        <PdfPreviewFrame
          {...props}
          source={source}
          regions={regions}
          regionMaskMode={liveRedactionMode}
          onFirstPageReady={() =>
            setPaintedFiles((current) =>
              current.primary === source
                ? current
                : { ...current, primary: source }
            )
          }
        />
      </div>
      <div
        className={`pdf-preview-layer${showLive ? " is-active" : " is-standby"}`}
        aria-hidden={!showLive}
      >
        <PdfPreviewFrame
          {...props}
          source={liveSource}
          regions={regions}
          liveRedactionMode={liveRedactionMode}
          regionMaskMode={liveRedactionMode}
          onFirstPageReady={() =>
            setPaintedFiles((current) =>
              current.live === liveSource
                ? current
                : { ...current, live: liveSource }
            )
          }
        />
      </div>
    </div>
  );
}

export function PdfPreviewFrame({
  source,
  emptyText,
  items = [],
  itemLayout = {},
  selectedId,
  onSelect,
  mode = "source",
  peerText = "",
  zoom = 1,
  onZoomChange,
  onFitZoom,
  lead = false,
  regions = [],
  regionEditing = false,
  selectedRegionId = "",
  onAddRegion,
  onSelectRegion,
  onUpdateRegion,
  onUpdateItemLayout,
  onPickText,
  ocrPages = [],
  scrollMetrics = null,
  pendingFieldPicks = [],
  liveRedactionMode = "",
  regionMaskMode = "",
  pageCount = 0,
  onFirstPageReady,
  loadingPreview,
}) {
  const [firstPageSettled, setFirstPageSettled] = useState(false);
  const hostRef = useRef(null);
  const onFitZoomRef = useRef(onFitZoom);
  const scrollMetricsRef = useRef(scrollMetrics);
  const ocrPagesRef = useRef(ocrPages);
  const completeSourceRef = useRef(sharedPdfPageCache.getPages(source) ? pdfCacheKey(source) : "");
  const [status, setStatus] = useState(() => {
    if (!source) return "empty";
    return sharedPdfPageCache.getPages(source) ? "ready" : "loading";
  });
  const [error, setError] = useState("");
  const [previewAttempt, setPreviewAttempt] = useState(0);
  const [pages, setPages] = useState(() => sharedPdfPageCache.getPages(source) || []);
  const [currentPage, setCurrentPage] = useState(() => Math.max(1, Number(scrollMetrics?.page) || 1));

  useEffect(() => {
    onFitZoomRef.current = onFitZoom;
  }, [onFitZoom]);

  useEffect(() => {
    scrollMetricsRef.current = scrollMetrics;
    if (Number.isFinite(scrollMetrics?.page) && scrollMetrics.page >= 1) {
      setCurrentPage(scrollMetrics.page);
    }
  }, [scrollMetrics]);

  useEffect(() => {
    ocrPagesRef.current = ocrPages;
  }, [ocrPages]);

  useEffect(() => {
    if (!source) {
      completeSourceRef.current = "";
      setPages([]);
      setStatus("empty");
      setError("");
      return undefined;
    }

    const sourceKey = pdfCacheKey(source);
    const cachedPages = sharedPdfPageCache.getPages(source);
    if (cachedPages) {
      completeSourceRef.current = sourceKey;
      setPages(cachedPages);
      setStatus("ready");
      setError("");
      return undefined;
    }

    let cancelled = false;
    let cachedComplete = false;
    completeSourceRef.current = "";
    setStatus("loading");
    setError("");
    setPages([]);

    const task = getDocument({
      // One whole GET per link keeps the browser cache entry complete; mixed range reads leave it sparse.
      ...(isPdfLink(source) ? { url: source, disableRange: true } : { data: base64ToUint8(source) }),
      ...pdfResourceOptions(),
    });
    task.promise
      .then(async (pdf) => {
        const nextPages = [];
        const wantedPage = Math.max(1, Number(scrollMetricsRef.current?.page) || 1);
        const revealAt = Math.min(wantedPage, pdf.numPages);
        for (let pageNumber = 1; pageNumber <= pdf.numPages; pageNumber += 1) {
          if (cancelled) return;
          const page = await pdf.getPage(pageNumber);
          const cssViewport = page.getViewport({ scale: BASE_SCALE });
          const pdfViewport = page.getViewport({ scale: 1 });
          const content = await page.getTextContent();
          if (cancelled) return;
          const baseChars = extractChars(content.items, cssViewport);
          const ocrEntry = ocrPagesRef.current?.[pageNumber - 1];
          const hasOcr = hasOcrPageContent(ocrEntry);
          const chars = mergePageCharsWithOcr(baseChars, ocrEntry, cssViewport, hasOcr);
          const ocrMerged = hasOcr;
          nextPages.push(
            enrichPageTextIndex({
              sourceKey,
              key: `${pageNumber}`,
              width: cssViewport.width,
              height: cssViewport.height,
              pdfWidth: pdfViewport.width,
              pdfHeight: pdfViewport.height,
              pdfPage: page,
              baseChars,
              chars,
              ocrSourceRef: hasOcr ? ocrEntry : null,
              ocrMerged,
            })
          );
          if (pageNumber === revealAt || (pageNumber > revealAt && pageNumber % 8 === 0)) {
            setPages([...nextPages]);
            setStatus("ready");
          }
        }
        if (cancelled) return;
        completeSourceRef.current = sourceKey;
        const indexed = sharedPdfPageCache.setPages(source, nextPages, { task, complete: true }) || nextPages;
        cachedComplete = true;
        setPages(indexed);
        setStatus("ready");
      })
      .catch((item) => {
        if (cancelled) return;
        setStatus("error");
        setError(item?.message || "PDF 预览失败");
      });

    return () => {
      cancelled = true;
      if (!cachedComplete) {
        task.destroy();
      }
    };
  }, [source, previewAttempt]);

  // If ocrPages arrives or changes after the PDF pages were loaded (e.g. right after recognition or re-redaction), populate chars.
  useEffect(() => {
    const sourceKey = pdfCacheKey(source);
    if (!sourceKey || completeSourceRef.current !== sourceKey || !pages.length) return;
    if (pages.some((page) => page.sourceKey && page.sourceKey !== sourceKey)) return;
    const nextRefAt = (idx) => {
      const entry = ocrPages?.[idx];
      return hasOcrPageContent(entry) ? entry : null;
    };
    if (pages.every((page, idx) => (page.ocrSourceRef || null) === nextRefAt(idx))) return;
    setPages((current) => {
      if (!current.length || current.some((page) => page.sourceKey && page.sourceKey !== sourceKey)) {
        return current;
      }
      const updated = current.map((page, index) => {
        const nextRef = nextRefAt(index);
        if ((page.ocrSourceRef || null) === nextRef) return page;
        const base = page.baseChars ?? page.chars ?? [];
        const chars = mergePageCharsWithOcr(
          base,
          nextRef,
          { width: page.width, height: page.height },
          Boolean(nextRef)
        );
        return enrichPageTextIndex({
          ...page,
          sourceKey,
          baseChars: base,
          chars,
          ocrSourceRef: nextRef,
          ocrMerged: Boolean(nextRef),
        });
      });
      if (source && completeSourceRef.current === sourceKey) {
        sharedPdfPageCache.setPages(source, updated, { complete: true });
      }
      return updated;
    });
  }, [ocrPages, pages.length, source]);

  useEffect(() => {
    if (!lead || status !== "ready" || !pages[0] || !onFitZoom || !hostRef.current) return;
    const usable = hostRef.current.clientWidth - 36;
    if (usable < 80) return;
    onFitZoomRef.current?.(clamp(usable / pages[0].width, MIN_ZOOM, MAX_ZOOM));
  }, [lead, status, pages]);

  // Restore scroll / page alignment whenever pages finish loading into this frame.
  useEffect(() => {
    const host = hostRef.current;
    const target = scrollMetricsRef.current;
    if (!host || status !== "ready" || !pages.length || !target) return undefined;
    const wantedPage = Math.max(1, Number(target.page) || 1);
    if (wantedPage > pages.length) return undefined;
    const apply = () => {
      applyScrollMetrics(host, target);
      const metrics = readScrollMetrics(host);
      if (metrics.page) setCurrentPage(metrics.page);
    };
    apply();
    const frame = window.requestAnimationFrame(apply);
    return () => window.cancelAnimationFrame(frame);
  }, [status, pages.length, zoom]);

  useEffect(() => {
    const host = hostRef.current;
    if (!host || status !== "ready") return undefined;
    let frame = 0;
    const onScroll = () => {
      if (frame) return;
      frame = window.requestAnimationFrame(() => {
        frame = 0;
        const metrics = readScrollMetrics(host);
        if (metrics.page) {
          setCurrentPage((prev) => (prev === metrics.page ? prev : metrics.page));
        }
      });
    };
    host.addEventListener("scroll", onScroll, { passive: true });
    return () => {
      if (frame) window.cancelAnimationFrame(frame);
      host.removeEventListener("scroll", onScroll);
    };
  }, [status]);

  useEffect(() => {
    const host = hostRef.current;
    if (!host || !onZoomChange) return undefined;
    const onWheel = (event) => {
      if (!(event.ctrlKey || event.metaKey)) return;
      event.preventDefault();
      const next = clamp(zoom + (event.deltaY > 0 ? -0.15 : 0.15), MIN_ZOOM, MAX_ZOOM);
      if (Math.abs(next - zoom) < 0.001) return;
      onZoomChange(next);
    };
    host.addEventListener("wheel", onWheel, { passive: false });
    return () => host.removeEventListener("wheel", onWheel);
  }, [onZoomChange, zoom]);

  const marksByPage = useMemo(
    () =>
      assignMarksAcrossPages(
        pages,
        items,
        liveRedactionMode ? "live-redacted" : mode,
        peerText,
        itemLayout
      ),
    [pages, items, mode, peerText, itemLayout, liveRedactionMode]
  );

  const totalPages = pages.length || Number(pageCount) || 0;
  const shownPage = Math.min(
    Math.max(1, currentPage || Number(scrollMetrics?.page) || 1),
    Math.max(1, totalPages)
  );

  return (
    <div className="xlsx-pdf-shell">
      {loadingPreview && !firstPageSettled && (status === "loading" || status === "ready") && loadingPreview}
      <div className="xlsx-pdf-toolbar">
        {totalPages > 1 && (
          <span className="pdf-page-indicator" aria-label="当前页码">
            {shownPage} / {totalPages}
          </span>
        )}
        <button type="button" onClick={() => onZoomChange?.(clamp(zoom - 0.25, MIN_ZOOM, MAX_ZOOM))} disabled={zoom <= MIN_ZOOM}>
          −
        </button>
        <span>{Math.round(zoom * 100)}%</span>
        <button type="button" onClick={() => onZoomChange?.(clamp(zoom + 0.25, MIN_ZOOM, MAX_ZOOM))} disabled={zoom >= MAX_ZOOM}>
          +
        </button>
      </div>
      {status === "empty" ? <div className="xlsx-office-cover">{emptyText || "暂无预览"}</div> : null}
      {status === "loading" ? <PdfPageSkeleton count={pageCount} /> : null}
      {status === "error" ? (
        <PdfPreviewError
          error={error}
          redacted={mode === "redacted"}
          onRetry={() => setPreviewAttempt((attempt) => attempt + 1)}
        />
      ) : null}
      <div
        ref={hostRef}
        className="xlsx-pdf-pages"
        hidden={status !== "ready"}
      >
        {pages.map((page, pageIndex) => (
          <PdfPage
            key={`${pdfCacheKey(source)}:${page.key}`}
            source={source}
            page={page}
            totalPages={totalPages}
            marks={marksByPage[pageIndex] || []}
            zoom={zoom}
            selectedId={selectedId}
            onSelect={onSelect}
            mode={mode}
            regions={regions.filter((region) => Number(region.page) === Number(page.key))}
            regionEditing={regionEditing}
            selectedRegionId={selectedRegionId}
            onAddRegion={onAddRegion}
            onSelectRegion={onSelectRegion}
            onUpdateRegion={onUpdateRegion}
            onUpdateItemLayout={onUpdateItemLayout}
            onPickText={onPickText}
            pendingFieldPicks={(pendingFieldPicks || []).filter(
              (pick) => Number(pick.page) === Number(page.key)
            )}
            liveRedactionMode={liveRedactionMode}
            regionMaskMode={regionMaskMode || liveRedactionMode}
            priority={
              Number(page.key) <= 2
              || Math.abs(Number(page.key) - shownPage) <= 1
            }
            onPaintError={pageIndex === 0 && loadingPreview ? () => setFirstPageSettled(true) : undefined}
            onPainted={
              pageIndex === 0
                ? () => { if (loadingPreview) setFirstPageSettled(true); onFirstPageReady?.(source); }
                : undefined
            }
          />
        ))}
      </div>
    </div>
  );
}

function PdfPage({
  source,
  page,
  totalPages = 1,
  marks,
  zoom,
  selectedId,
  onSelect,
  mode,
  regions,
  regionEditing,
  selectedRegionId,
  onAddRegion,
  onSelectRegion,
  onUpdateRegion,
  onUpdateItemLayout,
  onPickText,
  pendingFieldPicks = [],
  liveRedactionMode,
  regionMaskMode = "",
  priority = false,
  onPainted,
  onPaintError,
}) {
  const slotRef = useRef(null);
  const overlayRef = useRef(null);
  const dragRef = useRef(null);
  const editRef = useRef(null);
  const [image, setImage] = useState(() => sharedPdfPageCache.getImage(source, page.key));
  const [renderError, setRenderError] = useState("");
  const [draft, setDraft] = useState(null);
  const [editBox, setEditBox] = useState(null);
  useEffect(() => {
    const cachedImage = sharedPdfPageCache.getImage(source, page.key);
    if (cachedImage) {
      setImage(cachedImage);
      setRenderError("");
      onPainted?.();
      return undefined;
    }
    setImage("");
    setRenderError("");
    let cancelled = false, rendering = null, started = false;
    const renderPageBitmap = async () => {
      if (started || cancelled) return;
      started = true;
      try {
        const ratio = Math.min(2, window.devicePixelRatio || 1, Math.sqrt(12000000 / (page.width * page.height)));
        const viewport = page.pdfPage.getViewport({scale: BASE_SCALE * ratio});
        const canvas = document.createElement("canvas");
        canvas.width = Math.ceil(viewport.width); canvas.height = Math.ceil(viewport.height);
        rendering = page.pdfPage.render({canvasContext: canvas.getContext("2d"), viewport});
        await rendering.promise;
        if (cancelled) return;
        const blob = await new Promise(resolve => canvas.toBlob(resolve, "image/png"));
        canvas.width = canvas.height = 0;
        if (cancelled || !blob) return;
        const url = URL.createObjectURL(blob);
        sharedPdfPageCache.setImage(source, page.key, url);
        setImage(url);
        onPainted?.();
      } catch (error) {
        if (!cancelled) {
          setImage("");
          setRenderError(error.message || "本页渲染失败");
          onPaintError?.();
        }
      }
    };
    if (priority) {
      void renderPageBitmap();
      return () => {cancelled = true; rendering?.cancel();};
    }
    const observer = new IntersectionObserver(entries => {
      if (!entries.some(entry => entry.isIntersecting)) return;
      void renderPageBitmap();
    }, {rootMargin: "800px"});
    if (slotRef.current) observer.observe(slotRef.current);
    return () => {cancelled = true; observer.disconnect(); rendering?.cancel();};
  }, [source, page.key, page.pdfPage, priority]);

  function beginEdit(event, target) {
    event.preventDefault();
    event.stopPropagation();
    const overlay = overlayRef.current;
    if (!overlay) return;
    const point = normalizedPointer(event, overlay);
    editRef.current = {
      ...target,
      origin: point,
      startBox: [...target.bbox],
      moved: false,
    };
    setEditBox({ id: target.id, kind: target.kind, bbox: [...target.bbox] });
    overlay.setPointerCapture?.(event.pointerId);
  }

  function moveEdit(event) {
    const session = editRef.current;
    if (!session || !overlayRef.current) return;
    const point = normalizedPointer(event, overlayRef.current);
    const dx = point.x - session.origin.x;
    const dy = point.y - session.origin.y;
    if (Math.abs(dx) > 0.001 || Math.abs(dy) > 0.001) session.moved = true;
    const next = moveBBox(session.startBox, dx, dy);
    if (next) {
      session.currentBox = next;
      setEditBox({ id: session.id, kind: session.kind, bbox: next });
    }
  }

  function endEdit(event) {
    const session = editRef.current;
    if (!session) return;
    moveEdit(event);
    const moved = session.moved;
    const next = session.currentBox || session.startBox;
    const kind = session.kind;
    const id = session.id;
    const pageNumber = session.page;
    const startBox = session.startBox;
    editRef.current = null;
    setEditBox(null);
    if (!moved || !next || boxesEqual(next, startBox)) {
      if (kind === "region") {
        onSelectRegion?.(id, {
          scroll: false,
          revealResult: true,
          anchorRect: session.anchorRect,
        });
      } else {
        onSelect?.(id, {
          scroll: false,
          revealResult: true,
          anchorRect: session.anchorRect,
        });
      }
      return;
    }
    if (kind === "region") onUpdateRegion?.(id, next);
    else onUpdateItemLayout?.(id, pageNumber, next);
  }

  const canPickText = Boolean(!regionEditing && onPickText);

  return (
    <div
      ref={slotRef}
      className="xlsx-pdf-slot"
      data-page-number={page.key}
      style={{ width: page.width * zoom, height: page.height * zoom }}
    >
      <div className="xlsx-pdf-inner" style={{ width: page.width, height: page.height, transform: `scale(${zoom})` }}>
        {image ? (
          <img className="xlsx-pdf-page" src={image} alt={`第 ${page.key} 页`} draggable={false} />
        ) : renderError ? (
          <div className="xlsx-pdf-page-loading is-error">{renderError}</div>
        ) : (
          <div className="xlsx-pdf-page-loading" aria-hidden="true">
            <div className="pdf-page-skeleton-lines">
              <i className="is-title" />
              <i className="is-sub" />
              <i />
              <i />
              <i className="is-short" />
              <i className="is-gap" />
              <i />
              <i />
              <i className="is-med" />
              <i className="is-gap" />
              <i />
              <i className="is-short" />
            </div>
          </div>
        )}
        {Boolean(image) && (
        <div
          ref={overlayRef}
          className={`xlsx-pdf-overlay${regionEditing ? " is-region-editing" : canPickText ? " is-text-selectable" : ""}`}
          onPointerDown={(event) => {
            if (event.button && event.button !== 0) return;
            if ((!regionEditing && !canPickText) || event.target !== event.currentTarget) return;
            event.preventDefault();
            const point = normalizedPointer(event, event.currentTarget);
            const dragKind = regionEditing || event.altKey ? "region" : "pick";
            dragRef.current = { kind: dragKind, start: point };
            setDraft({ x0: point.x, y0: point.y, x1: point.x, y1: point.y, kind: dragKind, rects: [] });
            event.currentTarget.setPointerCapture?.(event.pointerId);
          }}
          onPointerMove={(event) => {
            if (editRef.current) {
              moveEdit(event);
              return;
            }
            if (!dragRef.current) return;
            const point = normalizedPointer(event, event.currentTarget);
            const box = normalizedBox(dragRef.current.start, point);
            if (dragRef.current.kind === "pick") {
              const picked = selectCharsInBox(
                page.chars || [],
                box,
                page.width,
                page.height,
                dragRef.current.start,
                point
              );
              setDraft({
                ...box,
                kind: "pick",
                rects: mergeRects(picked.chars),
              });
              return;
            }
            setDraft({ ...box, kind: "region", rects: [] });
          }}
          onPointerUp={(event) => {
            if (editRef.current) {
              endEdit(event);
              return;
            }
            if (!dragRef.current) return;
            const dragKind = dragRef.current.kind;
            const start = dragRef.current.start;
            const point = normalizedPointer(event, event.currentTarget);
            const box = normalizedBox(start, point);
            dragRef.current = null;
            setDraft(null);
            const overlayRect = event.currentTarget.getBoundingClientRect();
            if (dragKind === "pick") {
              const dist = Math.hypot(point.x - start.x, point.y - start.y);
              if (dist < 0.004) return;
              const picked = selectCharsInBox(
                page.chars || [],
                box,
                page.width,
                page.height,
                start,
                point
              );
              if (!picked.chars.length && box.x1 - box.x0 < 0.004 && box.y1 - box.y0 < 0.004) return;
              const lineBoxes = picked.bboxes?.length ? picked.bboxes : picked.inkBox ? [picked.inkBox] : [];
              const anchorBox = lineBoxes[lineBoxes.length - 1] || picked.inkBox || [box.x0, box.y0, box.x1, box.y1];
              onPickText?.({
                page: Number(page.key),
                bbox: picked.inkBox || [box.x0, box.y0, box.x1, box.y1],
                bboxes: lineBoxes,
                rawBBox: [box.x0, box.y0, box.x1, box.y1],
                startPoint: [start.x, start.y],
                endPoint: [point.x, point.y],
                text: picked.text,
                x: overlayRect.left + ((anchorBox[0] + anchorBox[2]) / 2) * overlayRect.width,
                y: overlayRect.top + anchorBox[3] * overlayRect.height,
              });
              return;
            }
            if (box.x1 - box.x0 < 0.005 || box.y1 - box.y0 < 0.005) return;
            onAddRegion?.({
              page: Number(page.key),
              bbox: [box.x0, box.y0, box.x1, box.y1],
              coordinate_space: "normalized",
              x: overlayRect.left + ((box.x0 + box.x1) / 2) * overlayRect.width,
              y: overlayRect.top + box.y1 * overlayRect.height,
            });
          }}
        >
          {(regions || []).map((region) => {
            const baseBox = regionBoxForPage(region, page);
            if (!baseBox) return null;
            const active = region.id === selectedRegionId;
            const live =
              editBox?.kind === "region" && editBox.id === region.id
                ? {
                    x0: editBox.bbox[0],
                    y0: editBox.bbox[1],
                    x1: editBox.bbox[2],
                    y1: editBox.bbox[3],
                  }
                : baseBox;
            const style = {
              left: live.x0 * page.width,
              top: live.y0 * page.height,
              width: (live.x1 - live.x0) * page.width,
              height: (live.y1 - live.y0) * page.height,
            };
            const editable = Boolean(onUpdateRegion);
            const regionLabel =
              region.recognized_text
              || (region.source === "manual-region" ? "人工框选" : "印章");
            const effectiveRegionMode = liveRedactionMode || (mode === "redacted" ? regionMaskMode : "");
            const isLightRegionMask = Boolean(
              effectiveRegionMode && effectiveRegionMode !== "black_box" && region.confirmed
            );
            const regionMaskText =
              effectiveRegionMode === "asterisk"
                ? "******"
                : `[${regionLabel}]`;
            const regionLabelBox = visualRegionLabelBox(style.width, style.height);
            const effectiveZoom = Math.max(Number(zoom) || 1, 0.15);
            const regionFontSize =
              effectiveRegionMode && effectiveRegionMode !== "black_box"
                ? fitBoxFontSize(regionMaskText, {
                    width: regionLabelBox.width,
                    height: regionLabelBox.height,
                    maxSize: 28 / effectiveZoom,
                    heightRatio: 0.84,
                    fontDescriptor: "600 100px system-ui, -apple-system, sans-serif",
                  })
                : 12;
            const centerOverlapsMark = isLightRegionMask && (marks || []).some((m) => {
              const mx0 = m.fromLayout && m.layoutBBox ? m.layoutBBox[0] * page.width : m.x;
              const my0 = m.fromLayout && m.layoutBBox ? m.layoutBBox[1] * page.height : m.y;
              const mx1 = m.fromLayout && m.layoutBBox ? m.layoutBBox[2] * page.width : m.x + m.width;
              const my1 = m.fromLayout && m.layoutBBox ? m.layoutBBox[3] * page.height : m.y + m.height;
              const cx0 = style.left + style.width * 0.05;
              const cx1 = style.left + style.width * 0.95;
              const cy0 = style.top + style.height * 0.15;
              const cy1 = style.top + style.height * 0.85;
              return mx0 < cx1 && mx1 > cx0 && my0 < cy1 && my1 > cy0;
            });
            return (
              <React.Fragment key={region.id}>
                {effectiveRegionMode && region.confirmed && (
                  <span
                    aria-hidden="true"
                    className={`pdf-live-redaction-mask is-region-layer ${
                      effectiveRegionMode === "black_box"
                        ? "is-blackout"
                        : effectiveRegionMode === "asterisk"
                          ? "is-region-asterisk"
                          : "is-region-placeholder"
                    }${centerOverlapsMark ? " is-label-shifted" : ""}`}
                    data-redaction-region-id={liveRedactionMode ? region.id : undefined}
                    style={style}
                  >
                    {effectiveRegionMode !== "black_box" ? (
                      <span
                        className="pdf-region-placeholder-text"
                        style={{ fontSize: `${regionFontSize}px` }}
                      >
                        {regionMaskText}
                      </span>
                    ) : null}
                  </span>
                )}
                <button
                  type="button"
                  className={`pdf-region-mark${region.confirmed ? " is-confirmed" : " is-candidate"}${isLightRegionMask ? " is-light-masked" : ""}${active ? " active" : ""}${editable ? " is-editable" : ""}`}
                  data-region-id={region.id}
                  style={style}
                  title={`${region.recognized_text || (region.entity_type === "SEAL" ? "印章" : "页面区域")} · ${region.confirmed ? "已脱敏" : "待处理"}${editable ? " · 可拖动调整位置" : ""}`}
                  onPointerDown={(event) => {
                    event.stopPropagation();
                    if (!editable) return;
                    const anchorRect = event.currentTarget?.getBoundingClientRect?.();
                    onSelectRegion?.(region.id, { revealResult: true, keepToolbar: true });
                    beginEdit(event, {
                      kind: "region",
                      id: region.id,
                      page: Number(page.key),
                      bbox: normalizeBBox([baseBox.x0, baseBox.y0, baseBox.x1, baseBox.y1]),
                      anchorRect,
                    });
                  }}
                  onClick={(event) => {
                    event.stopPropagation();
                    if (editRef.current?.moved) return;
                    onSelectRegion?.(region.id, {
                      scroll: false,
                      revealResult: true,
                      anchorRect: event.currentTarget?.getBoundingClientRect?.(),
                    });
                  }}
                >
                  <span className="pdf-region-badge" aria-hidden="true">
                    {`${regionLabel} · ${region.confirmed ? "已应用" : "待处理"}`}
                  </span>
                </button>
              </React.Fragment>
            );
          })}
          {(() => {
            const effectiveTextMode = liveRedactionMode || (mode === "redacted" ? regionMaskMode : "");
            const markLayouts = marks.map((mark) => {
              const mask = effectiveTextMode
                ? pdfLiveMask(effectiveTextMode, {
                    original_text: mark.originalText,
                    redacted_text: mark.redactedText,
                  })
                : null;
              const liveBox =
                editBox?.kind === "item" && editBox.id === mark.id
                  ? editBox.bbox
                  : mark.fromLayout
                    ? mark.layoutBBox
                    : null;
              const style = liveBox
                ? {
                    left: liveBox[0] * page.width,
                    top: liveBox[1] * page.height,
                    width: (liveBox[2] - liveBox[0]) * page.width,
                    height: (liveBox[3] - liveBox[1]) * page.height,
                  }
                : { left: mark.x, top: mark.y, width: mark.width, height: mark.height };
              return { mark, mask, liveBox, style };
            });
            const deoverlappedMasks = effectiveTextMode
              ? deoverlapMaskBoxes(
                  markLayouts.map(({ mask, style }) => ({
                    x: style.left,
                    y: style.top,
                    width: style.width,
                    height: style.height,
                    text: mask?.text || "",
                  }))
                )
              : [];
            return markLayouts.map(({ mark, mask, liveBox, style }, idx) => {
              const active = mark.id === selectedId;
              const fittedBox = effectiveTextMode ? deoverlappedMasks[idx] : null;
              const effectiveZoom = Math.max(Number(zoom) || 1, 0.15);
              const maskStyle = fittedBox
                ? {
                    left: fittedBox.x,
                    top: fittedBox.y,
                    width: fittedBox.width,
                    height: fittedBox.height,
                    ...(mask?.text
                      ? {
                          fontSize: `${fitBoxFontSize(mask.text, {
                            width: fittedBox.width,
                            height: fittedBox.height,
                            maxSize: 28 / effectiveZoom,
                            heightRatio: 0.72,
                          })}px`,
                          lineHeight: 1.2,
                        }
                      : {}),
                  }
                : null;
              const markStyle = fittedBox
                ? {
                    left: fittedBox.x,
                    top: fittedBox.y,
                    width: fittedBox.width,
                    height: fittedBox.height,
                  }
                : liveBox
                  ? {
                      left: style.left - 2,
                      top: style.top - 2.5,
                      width: style.width + 4,
                      height: style.height + 5,
                    }
                  : style;
              const editable = Boolean(mode !== "source" && mark.fromLayout && onUpdateItemLayout && !liveRedactionMode);
              return (
                <React.Fragment key={`${mark.id}-${mark.x}-${mark.y}-${mark.layoutPage || 0}`}>
                  {mask && maskStyle && (
                    <span
                      aria-hidden="true"
                      className={`pdf-live-redaction-mask is-text-layer is-${mask.kind}`}
                      data-redaction-mask-id={mark.id}
                      style={maskStyle}
                    >
                      {mask.text}
                    </span>
                  )}
                  <button
                    type="button"
                    className={`xlsx-pdf-mark token-${String(mark.type || "").toLowerCase()}${mode === "redacted" || liveRedactionMode ? " is-redacted" : ""}${active ? " active" : ""}${editable ? " is-editable" : ""}`}
                    data-entity-id={mark.id}
                    title={editable ? `${mark.title || ""}（可拖动调整位置）` : mark.title}
                    style={markStyle}
                    onPointerDown={(event) => {
                      if (!editable) return;
                      const anchorRect = event.currentTarget?.getBoundingClientRect?.();
                      onSelect?.(mark.id, { scroll: false, revealResult: true });
                      beginEdit(event, {
                        kind: "item",
                        id: mark.id,
                        page: mark.layoutPage || Number(page.key),
                        bbox: normalizeBBox(mark.layoutBBox),
                        anchorRect,
                      });
                    }}
                    onClick={(event) => {
                      event.stopPropagation();
                      if (editRef.current?.moved) return;
                      onSelect?.(mark.id, {
                        scroll: false,
                        revealResult: true,
                        anchorRect: event.currentTarget?.getBoundingClientRect?.(),
                      });
                    }}
                  />
                </React.Fragment>
              );
            });
          })()}
          {(pendingFieldPicks || []).flatMap((pick, index) => {
            const boxes =
              Array.isArray(pick.bboxes) && pick.bboxes.length
                ? pick.bboxes
                : [pick.bbox];
            return boxes.map((bbox, boxIndex) => {
              const box = regionBoxForPage(
                {
                  page: pick.page,
                  bbox,
                  coordinate_space: pick.coordinate_space || "normalized",
                },
                page
              );
              if (!box) return null;
              return (
                <span
                  key={`field-pick-${pick.start}-${pick.end}-${index}-${boxIndex}`}
                  className={pick.isRegionDraft ? "pdf-region-draft" : "pdf-field-pick-mark"}
                  title={pick.originalText || "待添加字段"}
                  style={{
                    left: box.x0 * page.width,
                    top: box.y0 * page.height,
                    width: (box.x1 - box.x0) * page.width,
                    height: (box.y1 - box.y0) * page.height,
                  }}
                />
              );
            });
          })}
          {draft?.kind === "pick" && (draft.rects || []).map((rect, index) => (
            <span
              key={`pick-rect-${index}`}
              className="pdf-text-selection-mark"
              style={{
                left: rect.x,
                top: rect.y,
                width: rect.width,
                height: rect.height,
              }}
            />
          ))}
          {draft?.kind === "region" && (
            <span
              className="pdf-region-draft"
              style={{
                left: draft.x0 * page.width,
                top: draft.y0 * page.height,
                width: (draft.x1 - draft.x0) * page.width,
                height: (draft.y1 - draft.y0) * page.height,
              }}
            />
          )}
        </div>
        )}
        {totalPages > 1 && (
          <span className="pdf-slot-page-num" data-offset-skip="">
            {page.key} / {totalPages}
          </span>
        )}
      </div>
    </div>
  );
}

function hasOcrPageContent(entry) {
  return Boolean(
    entry
    && typeof entry === "object"
    && (
      (Array.isArray(entry.chars) && entry.chars.length > 0)
      || (Array.isArray(entry.lines) && entry.lines.length > 0)
      || (Array.isArray(entry.spans) && entry.spans.length > 0)
      || (typeof entry.text === "string" && entry.text.trim().length > 0)
    )
  );
}

function normalizedPointer(event, node) {
  const rect = node.getBoundingClientRect();
  return {
    x: clamp((event.clientX - rect.left) / Math.max(rect.width, 1), 0, 1),
    y: clamp((event.clientY - rect.top) / Math.max(rect.height, 1), 0, 1),
  };
}

function normalizedBox(start, end) {
  return {
    x0: Math.min(start.x, end.x),
    y0: Math.min(start.y, end.y),
    x1: Math.max(start.x, end.x),
    y1: Math.max(start.y, end.y),
  };
}

function regionBoxForPage(region, page) {
  const values = region?.bbox;
  if (!Array.isArray(values) || values.length !== 4) return null;
  const box = values.map(Number);
  if (box.some((value) => !Number.isFinite(value))) return null;
  if (region.coordinate_space === "normalized") {
    return { x0: box[0], y0: box[1], x1: box[2], y1: box[3] };
  }
  const width = Number(region.page_width) || page.pdfWidth;
  const height = Number(region.page_height) || page.pdfHeight;
  if (!(width > 0 && height > 0)) return null;
  return { x0: box[0] / width, y0: box[1] / height, x1: box[2] / width, y1: box[3] / height };
}

function extractChars(items, viewport) {
  const chars = [];
  for (const item of items) {
    const text = String(item.str || "");
    if (!text) continue;
    const tx = Util.transform(viewport.transform, item.transform);
    const rawFontSize = Math.hypot(tx[2], tx[3]);
    const fontSize = Math.min(Math.max(8, rawFontSize), Math.max(24, viewport.height * 0.2));
    const height = fontSize * 1.28;
    const unitCount = Array.from(text).length || 1;
    const rawWidth = item.width * viewport.scale;
    const maxReasonableWidth = Math.max(fontSize * unitCount * 3.5, fontSize * 6);
    const width = Math.max(
      Number.isFinite(rawWidth) && rawWidth > 0 ? Math.min(rawWidth, maxReasonableWidth) : fontSize * 0.4,
      fontSize * 0.4
    );
    const x = tx[4];
    const y = tx[5] - fontSize;
    weightedTextUnits(text, width).forEach((unit) => {
      chars.push({
        ch: unit.ch,
        x: x + unit.offset,
        y,
        width: unit.width,
        height,
      });
    });
  }
  return chars;
}

function assignMarksAcrossPages(
  pages,
  items,
  mode,
  peerText = "",
  itemLayout = {}
) {
  const layoutMarks = marksFromPdfLayout(pages, items, itemLayout, mode);
  const laidOutIds = new Set(
    layoutMarks.flat().map((mark) => String(mark.id || ""))
  );
  const fallbackItems = (items || []).filter(
    (item) => !laidOutIds.has(String(item.id || ""))
  );
  const applied = appliedItems(fallbackItems);
  if (!applied.length) {
    return (pages || []).map((_, pageIndex) => [...(layoutMarks[pageIndex] || [])]);
  }
  const indexedPages = (pages || []).map(enrichPageTextIndex);
  const pageChars = indexedPages.map((page) => page.usableChars || []);
  const haystacks = indexedPages.map((page) => page.haystack || "");
  const pageRanges =
    mode === "redacted"
      ? pairAcrossHaystacks(haystacks, applied, (item) => compactQuery(item.redacted_text))
      : mode === "live-redacted"
        ? pairAcrossHaystacks(haystacks, applied, (item) => compactQuery(item.original_text))
      : mode === "restored"
        ? pairAcrossHaystacks(haystacks, applied, (item) => compactQuery(item.original_text))
        : peerText
          ? pairAppliedAcrossHaystacks(haystacks, peerText, applied, compactQuery)
          // The source page shows the original text whatever the output mode writes.
          : pairAcrossHaystacks(haystacks, applied, (item) => compactQuery(item.original_text));
  return pageRanges.map((ranges, pageIndex) => {
    const usable = pageChars[pageIndex] || [];
    const marks = [...(layoutMarks[pageIndex] || [])];
    for (const range of ranges) {
      const boxes = mergeRects(usable.slice(range.start, range.end));
      boxes.forEach((box) => {
        marks.push({
          id: range.item.id,
          type: range.item.entity_type,
          title:
            mode === "redacted" || mode === "live-redacted"
              ? range.item.original_text
              : range.item.redacted_text,
          originalText: range.item.original_text,
          redactedText: range.item.redacted_text,
          ...box,
        });
      });
    }
    return marks;
  });
}

function mergeRects(chars) {
  return mergeTextCharsToRects(chars);
}

function clamp(value, min, max) {
  return Math.min(max, Math.max(min, value));
}

function usePdfLayerScrollSync(rootRef, scrollMetrics) {
  const scrollMetricsRef = useRef(scrollMetrics);
  scrollMetricsRef.current = scrollMetrics;

  useEffect(() => {
    const root = rootRef.current;
    if (!root) return undefined;
    let nodes = [];
    let applying = false;
    let frame = 0;

    const handleScroll = (event) => {
      if (applying || nodes.length <= 1) return;
      const target = event.currentTarget;
      if ((target.scrollHeight || 0) <= 0 || target.closest?.(".pdf-preview-layer.is-standby")) return;
      const metrics = readScrollMetrics(target);
      applying = true;
      nodes.forEach((node) => {
        if (node !== target) applyScrollMetrics(node, metrics);
      });
      window.cancelAnimationFrame(frame);
      frame = window.requestAnimationFrame(() => {
        applying = false;
      });
    };

    const bind = () => {
      const next = [...root.querySelectorAll(".xlsx-pdf-pages")];
      const sameNodes =
        next.length === nodes.length
        && next.every((node, index) => node === nodes[index]);
      if (!sameNodes) {
        nodes.forEach((node) =>
          node.removeEventListener("scroll", handleScroll)
        );
        nodes = next;
        nodes.forEach((node) =>
          node.addEventListener("scroll", handleScroll, { passive: true })
        );
      }
      if (nodes.length > 1) {
        const activeNode = nodes.find((node) => !node.closest?.(".pdf-preview-layer.is-standby") && (node.scrollHeight || 0) > 0);
        const metrics = activeNode && (activeNode.scrollTop > 0 || !scrollMetricsRef.current)
          ? readScrollMetrics(activeNode)
          : scrollMetricsRef.current;
        if (metrics) {
          nodes.forEach((node) => {
            if (node !== activeNode) applyScrollMetrics(node, metrics);
          });
        }
      }
    };

    const observer = new MutationObserver(bind);
    observer.observe(root, { childList: true, subtree: true, attributes: true, attributeFilter: ["hidden", "class"] });
    bind();
    return () => {
      observer.disconnect();
      window.cancelAnimationFrame(frame);
      nodes.forEach((node) =>
        node.removeEventListener("scroll", handleScroll)
      );
    };
  }, [rootRef]);
}

function PdfPageSkeleton({ count }) {
  const pages = Math.min(Math.max(Number(count) || 1, 1), 3);
  return (
    <div className="pdf-skeleton" role="status" aria-label="正在载入原件">
      {Array.from({ length: pages }, (_, index) => (
        <div key={index} className="pdf-skeleton-page">
          <div className="pdf-page-skeleton-lines" aria-hidden="true">
            <i className="is-title" />
            <i className="is-sub" />
            <i />
            <i />
            <i className="is-short" />
            <i className="is-gap" />
            <i />
            <i />
            <i className="is-med" />
          </div>
        </div>
      ))}
    </div>
  );
}

function base64ToUint8(base64) {
  const binary = atob(base64);
  const bytes = new Uint8Array(binary.length);
  for (let index = 0; index < binary.length; index += 1) bytes[index] = binary.charCodeAt(index);
  return bytes;
}
