import React, { useEffect, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";

const HOVER_DELAY_MS = 260;
const VIEWPORT_PAD = 8;
const GAP = 6;

function findTitledElement(node) {
  let current = node instanceof Element ? node : null;
  while (current && current !== document.body && current !== document.documentElement) {
    if (current.tagName === "IFRAME" || current.tagName === "SVG") return null;
    const raw = current.getAttribute("data-ui-tooltip") ?? current.getAttribute("title");
    if (raw && raw.trim()) return current;
    current = current.parentElement;
  }
  return null;
}

function stashTitle(el) {
  if (!el) return "";
  const live = el.getAttribute("title");
  if (live !== null) {
    el.setAttribute("data-ui-tooltip", live);
    el.removeAttribute("title");
    const trimmed = live.trim();
    if (
      trimmed &&
      (!el.hasAttribute("aria-label") || el.getAttribute("data-ui-auto-aria") === "1") &&
      !el.hasAttribute("aria-labelledby") &&
      !(el.textContent || "").trim()
    ) {
      el.setAttribute("aria-label", trimmed);
      el.setAttribute("data-ui-auto-aria", "1");
    }
    return trimmed;
  }
  return (el.getAttribute("data-ui-tooltip") || "").trim();
}

function restoreTitle(el) {
  if (!el) return;
  const stashed = el.getAttribute("data-ui-tooltip");
  if (stashed !== null) {
    if (!el.hasAttribute("title")) {
      el.setAttribute("title", stashed);
    }
    el.removeAttribute("data-ui-tooltip");
  }
  if (el.getAttribute("data-ui-auto-aria") === "1") {
    el.removeAttribute("data-ui-auto-aria");
    el.removeAttribute("aria-label");
  }
}

function isRedundantLabel(el, text) {
  const visible = (el.textContent || "").trim();
  if (!visible || visible !== text) return false;
  return el.scrollWidth <= el.clientWidth + 1 && el.scrollHeight <= el.clientHeight + 1;
}

export function TooltipLayer() {
  const [tip, setTip] = useState(null);
  const [coords, setCoords] = useState(null);
  const tipRef = useRef(null);
  const activeElRef = useRef(null);
  const stashedElsRef = useRef(new Set());
  const timerRef = useRef(0);
  const lastScrollAtRef = useRef(0);

  useEffect(() => {
    function clearTimer() {
      if (timerRef.current) {
        window.clearTimeout(timerRef.current);
        timerRef.current = 0;
      }
    }

    function stashTracked(el) {
      if (!el) return "";
      stashedElsRef.current.add(el);
      return stashTitle(el);
    }

    function restoreTracked(el) {
      if (!el) return;
      restoreTitle(el);
      stashedElsRef.current.delete(el);
    }

    function hide() {
      if (!timerRef.current && !activeElRef.current && stashedElsRef.current.size === 0) {
        return;
      }
      clearTimer();
      if (activeElRef.current) {
        restoreTracked(activeElRef.current);
        activeElRef.current = null;
      }
      if (stashedElsRef.current.size > 0) {
        stashedElsRef.current.forEach((el) => restoreTitle(el));
        stashedElsRef.current.clear();
      }
      setTip((prev) => (prev === null ? prev : null));
      setCoords((prev) => (prev === null ? prev : null));
    }

    function onScrollOrWheel() {
      lastScrollAtRef.current = typeof performance !== "undefined" ? performance.now() : Date.now();
      hide();
    }

    function onPointerOver(event) {
      if (event.pointerType === "touch") return;
      const now = typeof performance !== "undefined" ? performance.now() : Date.now();
      if (now - lastScrollAtRef.current < 150) return;
      const target = findTitledElement(event.target);
      if (!target) {
        if (activeElRef.current) hide();
        return;
      }
      const text = stashTracked(target);
      if (!text || isRedundantLabel(target, text)) {
        if (activeElRef.current && activeElRef.current !== target) {
          restoreTracked(activeElRef.current);
        }
        activeElRef.current = target;
        clearTimer();
        setTip((prev) => (prev === null ? prev : null));
        setCoords((prev) => (prev === null ? prev : null));
        return;
      }
      if (activeElRef.current === target) return;
      if (activeElRef.current) restoreTracked(activeElRef.current);
      activeElRef.current = target;
      clearTimer();
      setTip((prev) => (prev === null ? prev : null));
      setCoords((prev) => (prev === null ? prev : null));
      timerRef.current = window.setTimeout(() => {
        if (!activeElRef.current || !activeElRef.current.isConnected) return;
        const latest = stashTracked(activeElRef.current);
        if (!latest) return;
        const rect = activeElRef.current.getBoundingClientRect();
        if (rect.width === 0 && rect.height === 0) return;
        setTip({ text: latest, rect });
      }, HOVER_DELAY_MS);
    }

    function onPointerOut(event) {
      const current = activeElRef.current;
      if (!current) return;
      const next = event.relatedTarget;
      if (next instanceof Node && current.contains(next)) return;
      hide();
    }

    function onPointerMove() {
      if (activeElRef.current?.hasAttribute("title")) {
        stashTracked(activeElRef.current);
      }
    }

    window.addEventListener("pointerover", onPointerOver, true);
    window.addEventListener("pointerout", onPointerOut, true);
    window.addEventListener("pointermove", onPointerMove, { passive: true, capture: true });
    window.addEventListener("pointerdown", hide, true);
    window.addEventListener("wheel", onScrollOrWheel, { passive: true, capture: true });
    window.addEventListener("scroll", onScrollOrWheel, { passive: true, capture: true });
    window.addEventListener("keydown", hide, true);
    window.addEventListener("blur", hide);
    return () => {
      hide();
      window.removeEventListener("pointerover", onPointerOver, true);
      window.removeEventListener("pointerout", onPointerOut, true);
      window.removeEventListener("pointermove", onPointerMove, true);
      window.removeEventListener("pointerdown", hide, true);
      window.removeEventListener("wheel", onScrollOrWheel, true);
      window.removeEventListener("scroll", onScrollOrWheel, true);
      window.removeEventListener("keydown", hide, true);
      window.removeEventListener("blur", hide);
    };
  }, []);

  useLayoutEffect(() => {
    if (!tip || !tipRef.current) return;
    const node = tipRef.current;
    const { width, height } = node.getBoundingClientRect();
    const { rect } = tip;
    const vw = window.innerWidth;
    const vh = window.innerHeight;
    let placement = "top";
    let top = rect.top - height - GAP;
    if (top < VIEWPORT_PAD && rect.bottom + height + GAP <= vh - VIEWPORT_PAD) {
      placement = "bottom";
      top = rect.bottom + GAP;
    } else {
      top = Math.max(VIEWPORT_PAD, Math.min(top, vh - height - VIEWPORT_PAD));
    }
    const center = rect.left + rect.width / 2;
    const left = Math.max(
      VIEWPORT_PAD,
      Math.min(center - width / 2, vw - width - VIEWPORT_PAD)
    );
    setCoords({ top: Math.round(top), left: Math.round(left), placement });
  }, [tip]);

  if (!tip || typeof document === "undefined") return null;

  return createPortal(
    <div
      ref={tipRef}
      role="tooltip"
      className={`ui-tooltip${coords ? ` is-ready is-${coords.placement}` : ""}`}
      style={
        coords
          ? { top: `${coords.top}px`, left: `${coords.left}px` }
          : { top: "-9999px", left: "-9999px" }
      }
    >
      {tip.text}
    </div>,
    document.body
  );
}
