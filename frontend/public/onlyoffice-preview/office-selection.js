import { getOfficeEditorContext } from "./office-context.js";

const normalize = value => String(value || "").replace(/\r\n?|\v/g, "\n");
const contextLength = 64;
const EDGE_SYMBOL_RE = /^[\s\u00ad\u200b-\u200f\u2022\u2023\u2043\u2219\u25a0-\u25ff\u2600-\u27bf\ue000-\uf8ff\ufeff]+|[\s\u00ad\u200b-\u200f\u2022\u2023\u2043\u2219\u25a0-\u25ff\u2600-\u27bf\ue000-\uf8ff\ufeff]+$/g;

// The SDK exposes a selected range and its paragraphs, including those inside
// tables and headers. Read text on either side so the parent can match the
// selected occurrence against the extracted document.
function selectionContext(api, text) {
  const range = api.GetDocument?.()?.GetRangeBySelect?.();
  if (!range) return {};
  const paragraphs = range.GetAllParagraphs();
  if (!paragraphs.length) return {};
  const options = { Numbering: false };
  const first = paragraphs[0], last = paragraphs[paragraphs.length - 1];
  const paragraphText = paragraphs.map(p => normalize(p.GetText(options))).join("\n");
  let needle = text;
  let index = paragraphText.indexOf(needle);
  if (index < 0) {
    const trimmed = text.replace(EDGE_SYMBOL_RE, "");
    if (trimmed) {
      needle = trimmed;
      index = paragraphText.indexOf(needle);
    }
  }
  if (index < 0) return {};
  if (paragraphText.indexOf(needle, index + 1) >= 0) {
    // The same words can occur twice in a paragraph. Measuring the range
    // from its first character gives the actual end of the selected occurrence.
    const prefix = normalize(range.ExpandTo(first.GetRange(0, 0))?.GetText(options)).trimEnd();
    if (!prefix.endsWith(needle) || !paragraphText.startsWith(prefix)) return {};
    index = prefix.length - needle.length;
  }
  let before = paragraphText.slice(0, index);
  let after = paragraphText.slice(index + needle.length);
  const beforeInParagraph = before.slice(-contextLength);
  const afterInParagraph = after.slice(0, contextLength);
  if (before.length < contextLength) {
    const previous = first.GetPrevious?.()?.GetText?.(options);
    if (previous) before = normalize(previous) + "\n" + before;
  }
  if (after.length < contextLength) {
    const next = last.GetNext?.()?.GetText?.(options);
    if (next) after += "\n" + normalize(next);
  }
  return { before: before.slice(-contextLength), after: after.slice(0, contextLength), beforeInParagraph, afterInParagraph };
}

function framePoint(win, outer, x, y) {
  while (win !== outer) {
    const frame = win.frameElement;
    if (!frame || !frame.offsetWidth || !frame.offsetHeight) return null;
    const rect = frame.getBoundingClientRect();
    x = rect.left + (frame.clientLeft + x) * rect.width / frame.offsetWidth;
    y = rect.top + (frame.clientTop + y) * rect.height / frame.offsetHeight;
    win = win.parent;
  }
  return { x, y };
}

export function attachWordSelection({ host, onSelection }) {
  const outer = host.ownerDocument.defaultView;
  let retry, frame, disposeListeners, pointer, reported = "";
  function cancelRead() {
    if (frame != null) outer.cancelAnimationFrame(frame);
    frame = null;
  }
  function clear() {
    cancelRead();
    pointer = null;
    if (reported) {
      reported = "";
      onSelection({ text: "" });
    }
  }

  function connect() {
    const context = getOfficeEditorContext(host);
    if (!context) {
      retry = outer.setTimeout(connect, 100);
      return;
    }
    const { api, window: win } = context;
    function readText() {
      return normalize(api.asc_GetSelectedText?.()).trim();
    }
    function publish(pointerPoint) {
      cancelRead();
      frame = outer.requestAnimationFrame(() => {
        frame = null;
        const text = readText();
        if (!text) { clear(); return; }
        // Never enumerate every paragraph or allocate an array of code points
        // for Ctrl+A in a long file. A code point takes at most two UTF-16 units.
        if (text.length > 400 || Array.from(text).length > 200) {
          reported = "";
          onSelection({ text: "", reason: "too-long" });
          return;
        }
        const bounds = api.asc_GetSelectionBounds?.();
        const points = bounds?.filter(p => p && Number.isFinite(p[0]) && Number.isFinite(p[1]));
        const end = points?.[points.length - 1];
        const local = pointerPoint || (end && { x: end[0], y: end[1] });
        if (!local) { clear(); return; }
        const point = framePoint(win, outer, local.x, local.y);
        if (!point) { clear(); return; }
        let contextText = {};
        try { contextText = selectionContext(api, text); } catch { /* Some SDK ranges have no paragraph context. */ }
        reported = text;
        onSelection({ text, ...point, ...contextText });
      });
    }
    function inDocument(event) {
      return event.isTrusted && event.target?.closest?.("#id_main_view, #area_id_main");
    }
    function down(event) {
      clear();
      if (inDocument(event) && event.isPrimary && event.button === 0) {
        pointer = { id: event.pointerId, x: event.clientX, y: event.clientY };
      }
    }
    function up(event) {
      const start = pointer;
      pointer = null;
      if (!event.isTrusted || !start || event.pointerId !== start.id) return;
      if (event.shiftKey || Math.hypot(event.clientX - start.x, event.clientY - start.y) >= 2) {
        publish({ x: event.clientX, y: event.clientY });
      }
    }
    function click(event) {
      if (inDocument(event) && event.detail > 1) publish({ x: event.clientX, y: event.clientY });
    }
    const navKey = /^(?:Arrow(?:Left|Right|Up|Down)|Home|End|PageUp|PageDown)$/;
    function keydown(event) {
      if (event.isTrusted && (event.key === "Escape" || navKey.test(event.key))) clear();
    }
    function keyup(event) {
      if (!inDocument(event)) return;
      const extendsRange = event.shiftKey && navKey.test(event.key);
      const selectsAll = (event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "a";
      if (extendsRange || selectsAll) publish();
    }
    function selectionCancelled() {
      // A range read may temporarily change the SDK selection and restore it in
      // the same turn. Only dismiss a selection that is actually gone.
      if (!reported || frame != null) return;
      frame = outer.requestAnimationFrame(() => {
        frame = null;
        if (reported && readText() !== reported) clear();
      });
    }
    const listeners = { pointerdown: down, pointerup: up, pointercancel: clear, click, keydown, keyup, wheel: clear };
    for (const [event, listener] of Object.entries(listeners)) win.addEventListener(event, listener, true);
    api.asc_registerCallback?.("asc_onSelectionCancel", selectionCancelled);
    disposeListeners = () => {
      for (const [event, listener] of Object.entries(listeners)) win.removeEventListener(event, listener, true);
      api.asc_unregisterCallback?.("asc_onSelectionCancel", selectionCancelled);
    };
  }
  connect();
  return {
    clear,
    dispose() {
      outer.clearTimeout(retry);
      cancelRead();
      disposeListeners?.();
    },
  };
}
