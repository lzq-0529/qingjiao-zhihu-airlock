// Search through the public SDK, then select the exact result ID. Browser DOM
// scrolling cannot reach text drawn inside the embedded Office canvas.
export function centerOfficeSelection(api, editorWindow) {
  if (typeof api.ViewScrollToY !== "function" || typeof api.asc_GetSelectionBounds !== "function") return false;
  const viewport = editorWindow?.document?.querySelector?.("#id_main")
    || editorWindow?.document?.querySelector?.("#editor_sdk");
  const rect = viewport?.getBoundingClientRect?.();
  if (!rect || !Number.isFinite(rect.top) || !Number.isFinite(rect.height) || rect.height <= 0) return false;
  const selectionCenter = () => {
    const points = api.asc_GetSelectionBounds();
    if (!Array.isArray(points) || points.length < 2 || !points.every((point) => Array.isArray(point) && Number.isFinite(point[1]))) return null;
    const top = Math.min(...points.map((point) => point[1]));
    const bottom = Math.max(...points.map((point) => point[1]));
    return bottom > top ? (top + bottom) / 2 : null;
  };
  if (selectionCenter() === null) return false;
  // The SDK exposes absolute scrolling and viewport-relative selection bounds,
  // but no public scroll-position getter. Measure at zero, then center within
  // the same task so no intermediate position is painted. Scrolling preserves
  // the exact SDK selection, including a repeated hit selected before.
  api.ViewScrollToY(0);
  const absoluteCenter = selectionCenter();
  if (absoluteCenter === null) return false;
  api.ViewScrollToY(Math.max(0, absoluteCenter - rect.top - rect.height / 2));
  return true;
}

export function createOfficeNavigation({ getContext, onResult = () => {}, retryMs = 100, timeoutMs = 15000 } = {}) {
  let disposed = false;
  let generation = 0;
  let retryTimer = null;
  let searchTimer = null;
  let animationFrame = null;
  let animationWindow = null;
  let removeCallbacks = () => {};

  function clear() {
    clearTimeout(retryTimer);
    clearTimeout(searchTimer);
    if (animationFrame !== null) animationWindow?.cancelAnimationFrame?.(animationFrame);
    animationFrame = animationWindow = null;
    retryTimer = searchTimer = null;
    removeCallbacks();
    removeCallbacks = () => {};
  }

  function navigate(payload) {
    if (disposed) return;
    const request = ++generation;
    clear();
    const text = typeof payload?.text === "string" ? payload.text.trim() : "";
    if (!text) return;
    const occurrence = Math.max(0, Math.floor(Number(payload.occurrence) || 0));
    const deadline = Date.now() + timeoutMs;
    const complete = (found, reason = "") => {
      if (disposed || request !== generation) return;
      clear();
      onResult({ id: payload.id || "", found, reason });
    };

    function run() {
      if (disposed || request !== generation) return;
      const context = getContext?.();
      const api = context?.api;
      const Settings = context?.window?.AscCommon?.CSearchSettings;
      if (!api || typeof api.asc_findText !== "function" || !Settings) {
        if (Date.now() >= deadline) complete(false, "not-ready");
        else retryTimer = setTimeout(run, retryMs);
        return;
      }
      const ids = [];
      const callbacks = [];
      let searching = false;
      let selectionScheduled = false;
      const listen = (event, callback) => {
        api.asc_registerCallback(event, callback);
        callbacks.push([event, callback]);
      };
      removeCallbacks = () => {
        callbacks.splice(0).forEach(([event, callback]) => api.asc_unregisterCallback?.(event, callback));
      };
      const select = () => {
        if (selectionScheduled) return true;
        if (disposed || request !== generation || ids.length <= occurrence) return false;
        const resultId = ids[occurrence];
        api.asc_SelectSearchElement(resultId);
        // Reselecting the same search hit can leave the viewport where the user
        // manually scrolled, because the SDK cursor itself did not change.
        // Move the viewport to the selected page, then restore its exact range.
        const centered = centerOfficeSelection(api, context.window);
        if (!centered) {
          const selectedPage = api.getCurrentPage?.();
          const visiblePage = api.GetCurrentVisiblePage?.();
          if (Number.isInteger(selectedPage) && selectedPage >= 0 && Number.isInteger(visiblePage)
            && selectedPage !== visiblePage && typeof api.goToPage === "function") {
            api.goToPage(selectedPage);
            api.asc_SelectSearchElement(resultId);
          }
        }
        selectionScheduled = true;
        removeCallbacks();
        if (centered && typeof context.window.requestAnimationFrame === "function") {
          // The SDK finishes wheel/zoom layout on animation frames. Reconfirm
          // the new selection after that layout so queued scrolling cannot
          // replace the user's later result click.
          animationWindow = context.window;
          animationFrame = animationWindow.requestAnimationFrame(() => {
            if (disposed || request !== generation) return;
            animationFrame = animationWindow.requestAnimationFrame(() => {
              if (disposed || request !== generation) return;
              centerOfficeSelection(api, context.window);
              complete(true);
            });
          });
        } else complete(true);
        return true;
      };
      try {
        if (typeof api.asc_registerCallback !== "function" || typeof api.asc_StartTextAroundSearch !== "function"
          || typeof api.asc_SelectSearchElement !== "function") {
          complete(false, "unsupported");
          return;
        }
        listen("asc_onGetTextAroundSearchPack", (pack) => {
          if (!searching || disposed || request !== generation || !Array.isArray(pack)) return;
          for (const entry of pack) {
            if (Array.isArray(entry) && entry[0] !== undefined && !ids.includes(entry[0])) ids.push(entry[0]);
          }
          select();
        });
        listen("asc_onEndTextAroundSearch", () => {
          if (!searching) return; // Changing the query may finish the previous SDK search.
          if (!select()) complete(false, "not-found");
        });
        const settings = new Settings();
        settings.put_Text(text);
        settings.put_MatchCase(true);
        settings.put_WholeWords(false);
        api.asc_endFindText?.(); // Rebuild results after zoom or a repeated query.
        const count = api.asc_findText(settings, true);
        if (!count) {
          complete(false, "not-found");
          return;
        }
        api.asc_selectSearchingResults?.(true);
        searching = true;
        searchTimer = setTimeout(() => complete(false, "search-timeout"), Math.max(1, deadline - Date.now()));
        api.asc_StartTextAroundSearch();
      } catch {
        complete(false, "search-error");
      }
    }
    run();
  }

  function cancel() {
    generation += 1;
    clear();
  }

  return {
    navigate,
    cancel,
    dispose() {
      disposed = true;
      cancel();
    },
  };
}
