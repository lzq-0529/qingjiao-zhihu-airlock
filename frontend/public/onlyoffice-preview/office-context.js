// The native Office document is rendered in a same-origin nested iframe.
// Keep SDK lookup in one place instead of depending on its minified internals.
export function getOfficeEditorContext(host) {
  if (!host) return null;
  const pending = [...(host.querySelectorAll?.("iframe") || [])];
  const seen = new Set();
  while (pending.length && seen.size < 24) {
    const frame = pending.shift();
    try {
      const win = frame.contentWindow;
      if (!win || seen.has(win)) continue;
      seen.add(win);
      const application = win.DE || win.SSE || win.PE;
      const viewport = application?.getController?.("Viewport");
      const api = viewport?.api || win.Asc?.editor || win.editor;
      if (api && (typeof api.asc_findText === "function" || typeof api.asc_registerCallback === "function")) {
        return { api, window: win };
      }
      pending.push(...(win.document?.querySelectorAll?.("iframe") || []));
    } catch {
      // Unrelated/cross-origin frames must never break the preview bridge.
    }
  }
  return null;
}
