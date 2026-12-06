import { createOfficeNavigation } from "./office-navigation.js?v=word-selection-20261124";

function boundsOf(api) {
  let points;
  try { points = api.asc_GetSelectionBounds?.(); } catch { return null; }
  if (!Array.isArray(points) || points.length < 2
    || !points.every((point) => Array.isArray(point) && Number.isFinite(point[0]) && Number.isFinite(point[1]))) return null;
  return {
    left: Math.min(...points.map((point) => point[0])),
    top: Math.min(...points.map((point) => point[1])),
    bottom: Math.max(...points.map((point) => point[1])),
  };
}

function read(api, name, fallback) {
  try { return api[name]?.() ?? fallback; } catch { return fallback; }
}

function viewportOf(win) {
  return (win?.document?.querySelector?.("#id_main")
    || win?.document?.querySelector?.("#editor_sdk"))?.getBoundingClientRect?.();
}

function zoomOf(win) {
  const caption = win?.document?.querySelector?.("#label-zoom")?.textContent || "";
  const match = caption.match(/(\d+(?:[.,]\d+)?)\s*%/);
  const value = match ? Number(match[1].replace(",", ".")) : null;
  return Number.isFinite(value) && value > 0 ? value : null;
}

// The SDK has public absolute-scroll methods but no scroll-position getter.
// A cursor/selection has viewport-relative bounds even when it is off screen.
// Measure the same bounds at zero and restore immediately, without painting an
// intermediate frame or changing the document's selection/cursor.
export function captureOfficeView(context, { anchor = null, nextAnchor = anchor } = {}) {
  const api = context?.api;
  if (!api) return null;
  const state = {
    zoom: zoomOf(context.window),
    page: read(api, "GetCurrentVisiblePage", 0),
    pageCount: read(api, "getCountPages", 0),
    documentHeight: read(api, "GetDocHeightPx", 0),
  };
  const before = boundsOf(api);
  const rect = viewportOf(context.window);
  const text = String(read(api, "asc_GetSelectedText", "")).trim();
  if (before && rect && anchor?.text && nextAnchor?.text
    && (!anchor.id || anchor.id === nextAnchor.id) && text === String(anchor.text).trim()
    && before.bottom >= rect.top && before.top <= rect.top + rect.height) {
    state.anchor = {
      text: String(nextAnchor.text), occurrence: Math.max(0, Number(nextAnchor.occurrence) || 0),
      offsetY: before.top - rect.top,
    };
  }
  if (!before || typeof api.ViewScrollToY !== "function") return state;
  api.ViewScrollToY(0);
  const zeroY = boundsOf(api);
  if (!zeroY) { api.goToPage?.(state.page); return state; }
  state.scrollY = Math.max(0, zeroY.top - before.top);
  api.ViewScrollToY(state.scrollY);
  if (typeof api.ViewScrollToX === "function") {
    api.ViewScrollToX(0);
    const zeroX = boundsOf(api);
    if (zeroX) {
      state.scrollX = Math.max(0, zeroX.left - before.left);
      api.ViewScrollToX(state.scrollX);
    }
  }
  return state;
}

function afterLayout(win, signal) {
  return new Promise((resolve) => {
    if (signal?.aborted) { resolve(false); return; }
    let frame = null, timer = null, finished = false;
    const finish = () => {
      if (finished) return;
      finished = true;
      if (frame !== null) win.cancelAnimationFrame?.(frame);
      win.clearTimeout(timer);
      signal?.removeEventListener("abort", finish);
      resolve(!signal?.aborted);
    };
    signal?.addEventListener("abort", finish, { once: true });
    frame = win.requestAnimationFrame?.(finish) ?? null;
    // A minimized/background editor can throttle animation frames.
    if (!finished) timer = win.setTimeout(finish, 80);
  });
}

function restoreAnchor(context, anchor, signal) {
  return new Promise((resolve) => {
    let navigation = null;
    const finish = (result) => {
      signal?.removeEventListener("abort", abort);
      navigation?.dispose();
      resolve(Boolean(result?.found) && !signal?.aborted);
    };
    const abort = () => finish(null);
    if (signal?.aborted) { resolve(false); return; }
    navigation = createOfficeNavigation({ getContext: () => context, onResult: finish, timeoutMs: 1000 });
    signal?.addEventListener("abort", abort, { once: true });
    navigation.navigate({ text: anchor.text, occurrence: anchor.occurrence });
  });
}

export async function restoreOfficeView(context, state, { signal, viewportOnly = false } = {}) {
  const api = context?.api, win = context?.window;
  if (!api || !win || !state || signal?.aborted) return false;
  if (!viewportOnly) {
    if (Number.isFinite(state.zoom) && typeof api.zoom === "function") api.zoom(state.zoom);
  }
  if (!(await afterLayout(win, signal)) || !(await afterLayout(win, signal))) return false;
  const height = read(api, "GetDocHeightPx", 0);
  const changedLayout = height > 0 && state.documentHeight > 0
    && Math.abs(height / state.documentHeight - 1) > 0.01;
  const restoreScroll = () => {
    if (signal?.aborted) return;
    if (Number.isFinite(state.scrollX)) api.ViewScrollToX?.(state.scrollX);
    if (Number.isFinite(state.scrollY)) {
      api.ViewScrollToY?.(changedLayout ? state.scrollY * height / state.documentHeight : state.scrollY);
    } else if (Number.isInteger(state.page)) {
      api.goToPage?.(Math.min(Math.max(0, state.page), Math.max(0, (api.getCountPages?.() || 1) - 1)));
    }
  };
  restoreScroll();
  let anchorScroll = null;
  if (!viewportOnly && changedLayout && state.anchor && await restoreAnchor(context, state.anchor, signal)) {
    const selected = boundsOf(api), rect = viewportOf(win);
    const current = captureOfficeView(context);
    if (selected && rect && Number.isFinite(current?.scrollY) && !signal?.aborted) {
      anchorScroll = Math.max(0, current.scrollY + selected.top - rect.top - state.anchor.offsetY);
      api.ViewScrollToY?.(anchorScroll);
      if (Number.isFinite(state.scrollX)) api.ViewScrollToX?.(state.scrollX);
    }
  }
  if (signal?.aborted) return false;
  if (!(await afterLayout(win, signal))) return false;
  // When the selected text was removed from the redacted draft, its old token
  // no longer exists; keep the saved reading position rather than searching a
  // different entity or returning to page one.
  if (anchorScroll !== null) api.ViewScrollToY?.(anchorScroll);
  else restoreScroll();
  return true;
}

// Word can finish its font layout after the embedded interface's first ready
// notification. That second ready can move a selected result back to page one.
export function watchWordLayout(context, { navigate, cancelNavigation, restore = restoreOfficeView, capture = captureOfficeView }) {
  if (!context) return null;
  const { api, window: win } = context;
  let target = null, view = null, revision = 0, recovery = null;
  let userMoved = false;
  const gestures = ["pointerdown", "wheel", "keydown", "touchstart"];
  function clear() {
    revision++;
    recovery?.abort();
    recovery = null;
    target = view = null;
    userMoved = false;
  }
  function userInput() {
    if (target) cancelNavigation?.();
    clear();
    userMoved = true;
  }
  function rememberTarget(value) {
    clear();
    target = value;
  }
  function rememberView(value) {
    clear();
    view = value;
  }
  function focused(result) {
    if (result.found && target?.id === result.id) view = capture(context);
  }
  function ready() {
    // At this point Word has cleared the cursor, but still shows the actual
    // reading position. It scrolls to the new cursor after callbacks return.
    // Sample only now, so a wheel gesture can finish scrolling naturally.
    if (userMoved && !view) view = capture(context);
    if (!target && !view) return;
    const current = ++revision;
    recovery?.abort();
    const controller = recovery = new AbortController();
    // The SDK is still updating the cursor inside this callback. Interactions
    // in the meantime always win over the saved position.
    win.queueMicrotask(() => {
      if (revision !== current || controller.signal.aborted) return;
      if (target) navigate(target, controller.signal);
      else if (view) void restore(context, view, { signal: controller.signal, viewportOnly: userMoved }).catch(() => {});
    });
  }
  for (const event of gestures) win.addEventListener(event, userInput, true);
  api.asc_registerCallback?.("asc_onDocumentContentReady", ready);
  return {
    rememberTarget, rememberView, focused,
    captureForReload(live) {
      // The old SDK can reset before the parent starts opening the new bytes.
      // A cancelled field must not be searched in the replacement document.
      return view && live && live.page !== view.page ? { ...view, anchor: undefined } : live;
    },
    dispose() {
      clear();
      api.asc_unregisterCallback?.("asc_onDocumentContentReady", ready);
      for (const event of gestures) win.removeEventListener(event, userInput, true);
    },
  };
}
