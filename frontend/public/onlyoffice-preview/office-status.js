import { getOfficeEditorContext } from "./office-context.js";

function nonNegativeInteger(value) {
  return Number.isFinite(value) && value >= 0 ? Math.floor(value) : null;
}

function statisticCount(value) {
  return Number.isSafeInteger(value) && value >= 0 ? value : null;
}

// OnlyOffice sends partial statistics while walking the document. Keep the last
// valid value of each field; -1 means the field has not been calculated.
export function mergeOfficeStatistics(previous, info) {
  const next = { ...previous };
  for (const [field, getter] of Object.entries({
    words: "get_WordsCount",
    characters: "get_SymbolsCount",
    charactersWithSpaces: "get_SymbolsWSCount",
  })) {
    const value = statisticCount(info?.[getter]?.());
    if (value !== null) next[field] = value;
  }
  return next;
}

export function officeStatisticsText(statistics) {
  const isEn = typeof document !== "undefined" && /^en\b/i.test(document.documentElement?.lang || "");
  const label = isEn ? "Characters (no spaces)" : "字符数（不计空格）";
  const count = statisticCount(statistics?.characters) ?? "—";
  const charactersWithSpaces = statisticCount(statistics?.charactersWithSpaces);
  const words = statisticCount(statistics?.words);
  const colon = isEn ? ": " : "：";
  const details = [`${label}${colon}${count}`];
  if (charactersWithSpaces !== null) {
    details.push(`${isEn ? "Characters (with spaces)" : "字符数（计空格）"}${colon}${charactersWithSpaces}`);
  }
  if (words !== null) details.push(`${isEn ? "Words" : "单词"}${colon}${words}`);
  return { caption: `${label} ${count}`, hint: details.join(isEn ? "; " : "；") };
}

function statusView(context) {
  const controller = context.window.DE?.getController?.("Statusbar");
  return controller?.getView?.("Statusbar") || controller?.statusbar || null;
}

// This bridge lives beside the embed, not in downloaded vendor code. It can be
// removed with the editor and survives an SDK asset refresh without re-patching.
export function attachOfficeStatus({ host, documentType }) {
  if (documentType !== "word" || !host) return () => {};
  const ownerWindow = host.ownerDocument.defaultView;
  let disposed = false;
  let context = null;
  let view = null;
  let visiblePage = null;
  let statistics = {};
  let statisticsRequested = false;
  let interval = null;
  const callbacks = [];

  const renderPage = () => {
    if (disposed || !context || !view) return;
    const total = nonNegativeInteger(context.api.getCountPages?.());
    if (!total) return;
    let measuredPage = null;
    try {
      measuredPage = nonNegativeInteger(context.api.GetCurrentVisiblePage?.());
    } catch {
      // The first layout can briefly have no drawing pages yet.
    }
    const page = measuredPage ?? visiblePage ?? nonNegativeInteger(context.api.getCurrentPage?.());
    if (page === null) return;
    // asc_onCurrentPage describes the cursor, which can stay on page one while
    // a read-only document scrolls. The visible-page event describes the view.
    view.pages?.set({ current: Math.min(total, page + 1), count: total });
  };

  const renderStatistics = () => {
    if (disposed || !view?.btnDocInfo) return;
    const text = officeStatisticsText(statistics);
    view.btnDocInfo.setCaption(text.caption);
    view.btnDocInfo.updateHint?.(text.hint);
  };

  const register = (name, callback) => {
    context.api.asc_registerCallback(name, callback);
    callbacks.push([name, callback]);
  };

  const connect = () => {
    if (disposed) return;
    try {
      if (!context) {
        const candidate = getOfficeEditorContext(host);
        const candidateView = candidate && statusView(candidate);
        if (!candidateView?.pages || !candidateView?.btnDocInfo) return;
        context = candidate;
        view = candidateView;
        renderStatistics();
        register("asc_onCurrentVisiblePage", (page) => {
          const next = nonNegativeInteger(page);
          if (next === null) return;
          visiblePage = next;
          renderPage();
        });
        // The SDK's visible-page callback is limited to its reader modes. A
        // custom read-only embed still exposes the visible-page getter and the
        // document-place callback, including canvas/custom-scrollbar scrolling.
        register("asc_onDocumentPlaceChanged", renderPage);
        context.api.asc_SetDocumentPlaceChangedEnabled?.(true);
        // Native callbacks can run after the visible-page callback; restore the
        // viewport page after those synchronous cursor-driven updates finish.
        register("asc_onCurrentPage", () => ownerWindow.queueMicrotask(renderPage));
        register("asc_onCountPages", () => {
          renderPage();
          renderStatistics();
        });
        register("asc_onDocInfo", (info) => {
          statistics = mergeOfficeStatistics(statistics, info);
          renderStatistics();
        });
      }
      renderPage();
      if (!statisticsRequested && context.api.getCountPages?.() > 0) {
        context.api.startGetDocInfo?.();
        statisticsRequested = true;
      }
      if (statisticsRequested) {
        ownerWindow.clearInterval(interval);
        interval = null;
      }
    } catch {
      // The iframe and SDK finish initializing separately. Retry during their
      // short transition rather than turning a readable document into an error.
    }
  };

  interval = ownerWindow.setInterval(connect, 200);
  connect();
  return () => {
    disposed = true;
    ownerWindow.clearInterval(interval);
    for (const [name, callback] of callbacks) {
      context?.api.asc_unregisterCallback?.(name, callback);
    }
  };
}
