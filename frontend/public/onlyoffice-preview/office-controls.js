const STYLE_ID = "szzz-office-controls-style";
const CONTROL_ATTRIBUTE = "data-szzz-office-control";
const SYMBOL_CLASS = "szzz-office-control-symbol";

const IS_EN = typeof document !== "undefined" && /^en\b/i.test(document.documentElement?.lang || "");
const CONTROLS = [
  { id: "btn-zoom-topage", label: IS_EN ? "Fit page" : "适合整页", path: "M6 3h12v18H6z M9 7h6 M9 17h6" },
  { id: "btn-zoom-towidth", label: IS_EN ? "Fit width" : "适合宽度", path: "M3 5v14 M21 5v14 M4 12h16 M8 8l-4 4 4 4 M16 8l4 4-4 4" },
  { id: "btn-zoom-down", label: IS_EN ? "Zoom out" : "缩小", text: "−" },
  { id: "btn-zoom-up", label: IS_EN ? "Zoom in" : "放大", text: "+" },
];

// Keep OnlyOffice's buttons and their handlers. Draw the embedded viewer's four
// zoom symbols locally so they remain legible without the downloaded editor's
// sprite, icon font or theme-specific icon replacement.
const CSS = `
.statusbar button[${CONTROL_ATTRIBUTE}] {
  display: inline-flex !important;
  align-items: center !important;
  justify-content: center !important;
  width: 26px !important;
  min-width: 26px !important;
  height: 22px !important;
  padding: 0 !important;
  color: var(--text-normal, #444) !important;
  background-image: none !important;
  vertical-align: top !important;
}
.statusbar button[${CONTROL_ATTRIBUTE}] > .icon {
  display: none !important;
}
.statusbar button[${CONTROL_ATTRIBUTE}] > .${SYMBOL_CLASS} {
  display: inline-flex !important;
  align-items: center;
  justify-content: center;
  width: 20px;
  height: 20px;
  pointer-events: none;
  font: 22px/20px Arial, sans-serif;
  font-style: normal;
  background: none !important;
  color: inherit;
}
.statusbar .${SYMBOL_CLASS} > svg {
  display: block;
  width: 18px;
  height: 18px;
  fill: none;
  stroke: currentColor;
  stroke-width: 1.5;
  stroke-linecap: round;
  stroke-linejoin: round;
}
.statusbar button[${CONTROL_ATTRIBUTE}]:focus-visible {
  outline: 2px solid #1677ff !important;
  outline-offset: -2px;
}
`;

function controlSymbol(doc, control) {
  const symbol = doc.createElement("span");
  symbol.className = SYMBOL_CLASS;
  symbol.setAttribute("aria-hidden", "true");
  if (control.text) {
    symbol.textContent = control.text;
  } else {
    const svg = doc.createElementNS("http://www.w3.org/2000/svg", "svg");
    svg.setAttribute("viewBox", "0 0 24 24");
    const path = doc.createElementNS("http://www.w3.org/2000/svg", "path");
    path.setAttribute("d", control.path);
    svg.appendChild(path);
    symbol.appendChild(svg);
  }
  return symbol;
}

/** Improve the native Office zoom controls without replacing their actions. */
export function attachOfficeControls({ host, documentType } = {}) {
  if (!host || (documentType && documentType !== "word")) return () => {};
  let disposed = false;
  const docs = new Map();
  const buttons = new Map();
  const eventTarget = host.ownerDocument?.defaultView;

  function decorate(doc) {
    for (const control of CONTROLS) {
      const button = doc.getElementById(control.id);
      if (!button || !button.closest(".statusbar")) continue;
      if (!docs.get(doc)?.style) {
        const style = doc.createElement("style");
        style.id = STYLE_ID;
        style.textContent = CSS;
        (doc.head || doc.documentElement).appendChild(style);
        docs.get(doc).style = style;
      }
      if (!buttons.has(button)) {
        buttons.set(button, {
          title: button.getAttribute("title"),
          label: button.getAttribute("aria-label"),
          marker: button.getAttribute(CONTROL_ATTRIBUTE),
        });
      }
      if (button.getAttribute(CONTROL_ATTRIBUTE) !== control.id) button.setAttribute(CONTROL_ATTRIBUTE, control.id);
      if (button.getAttribute("aria-label") !== control.label) button.setAttribute("aria-label", control.label);
      if (button.getAttribute("title") !== control.label) button.setAttribute("title", control.label);
      if (!button.querySelector(`.${SYMBOL_CLASS}`)) button.appendChild(controlSymbol(doc, control));
    }
  }

  function watch(doc, depth = 0) {
    if (!doc || disposed || depth > 3) return;
    if (!docs.has(doc)) {
      const observer = doc.defaultView?.MutationObserver
        ? new doc.defaultView.MutationObserver(() => scan()) : null;
      docs.set(doc, { observer, style: null });
      if (doc.documentElement) observer?.observe(doc.documentElement, { childList: true, subtree: true });
    }
    decorate(doc);
    for (const frame of doc.querySelectorAll("iframe")) {
      try { watch(frame.contentDocument, depth + 1); } catch { /* Cross-origin frames are unrelated. */ }
    }
  }

  function scan() {
    if (disposed) return;
    // DocsAPI replaces its placeholder with an iframe. Accept that iframe or a
    // stable ancestor supplied before the editor has been inserted.
    const frames = host.tagName === "IFRAME" ? [host] : host.querySelectorAll("iframe");
    for (const frame of frames) {
      try { watch(frame.contentDocument); } catch { /* Wait for same-origin editor navigation. */ }
    }
  }

  const hostObserver = eventTarget?.MutationObserver ? new eventTarget.MutationObserver(scan) : null;
  hostObserver?.observe(host, { childList: true, subtree: true });
  host.addEventListener("load", scan, true);
  const timer = eventTarget?.setInterval(scan, 1000);
  scan();

  return () => {
    disposed = true;
    hostObserver?.disconnect();
    host.removeEventListener("load", scan, true);
    if (timer != null) eventTarget.clearInterval(timer);
    for (const { observer, style } of docs.values()) {
      observer?.disconnect();
      style?.remove();
    }
    for (const [button, original] of buttons) {
      for (const [attribute, value] of [["title", original.title], ["aria-label", original.label], [CONTROL_ATTRIBUTE, original.marker]]) {
        if (value == null) button.removeAttribute(attribute);
        else button.setAttribute(attribute, value);
      }
      button.querySelector(`.${SYMBOL_CLASS}`)?.remove();
    }
    docs.clear();
    buttons.clear();
  };
}
