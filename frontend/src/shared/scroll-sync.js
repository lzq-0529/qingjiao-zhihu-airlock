import { useEffect, useRef } from "react";

const INNER_SCROLLERS = ".xlsx-scroll, .xlsx-pdf-pages, .image-preview-shell, .office-preview-fallback";

function elementPageOffset(node, pageEl) {
  if (typeof pageEl?.getBoundingClientRect === "function" && typeof node?.getBoundingClientRect === "function") {
    const pageRect = pageEl.getBoundingClientRect();
    const nodeRect = node.getBoundingClientRect();
    if (pageRect.height > 0 || nodeRect.height > 0) {
      return {
        top: pageRect.top - nodeRect.top + (node.scrollTop || 0),
        height: pageRect.height || pageEl.offsetHeight || 0,
      };
    }
  }
  return {
    top: (pageEl?.offsetTop || 0) - (node?.offsetTop || 0),
    height: pageEl?.offsetHeight || 0,
  };
}

export function readPageMetrics(node) {
  if (!node || typeof node.querySelectorAll !== "function") return null;
  const pages = [...node.querySelectorAll("[data-page-number]")];
  if (!pages.length) return null;
  const clientHeight = node.clientHeight || 0;
  const scrollTop = node.scrollTop || 0;
  const anchor = scrollTop + Math.min(64, Math.max(16, clientHeight * 0.15));
  let chosen = pages[0];
  let chosenBox = elementPageOffset(node, chosen);
  for (const pageEl of pages) {
    const box = elementPageOffset(node, pageEl);
    if (box.height <= 0) continue;
    if (box.top <= anchor + 2) {
      chosen = pageEl;
      chosenBox = box;
    } else {
      break;
    }
  }
  const page = Number(chosen?.dataset?.pageNumber) || pages.indexOf(chosen) + 1;
  const pageOffsetRatio =
    chosenBox.height > 0
      ? Math.max(0, Math.min(1, (scrollTop - chosenBox.top) / chosenBox.height))
      : 0;
  return {
    page,
    totalPages: pages.length,
    pageOffsetRatio,
  };
}

export function readScrollMetrics(node) {
  if (!node) return { scrollLeft: 0, scrollTop: 0, scrollRatioX: 0, scrollRatioY: 0 };
  const maxX = Math.max(1, node.scrollWidth - node.clientWidth);
  const maxY = Math.max(1, node.scrollHeight - node.clientHeight);
  const pageInfo = readPageMetrics(node);
  return {
    scrollLeft: node.scrollLeft,
    scrollTop: node.scrollTop,
    scrollRatioX: node.scrollLeft / maxX,
    scrollRatioY: node.scrollTop / maxY,
    ...(pageInfo || {}),
  };
}

export function applyScrollMetrics(node, scroll) {
  if (!node || !scroll) return false;
  if ((node.scrollHeight || 0) <= 0 && (node.clientHeight || 0) <= 0) return false;
  const maxX = Math.max(0, node.scrollWidth - node.clientWidth);
  const maxY = Math.max(0, node.scrollHeight - node.clientHeight);
  const rawLeft = Number.isFinite(scroll.scrollRatioX) ? scroll.scrollRatioX * maxX : scroll.scrollLeft || 0;
  const nextLeft = Math.min(maxX, Math.max(0, rawLeft));
  const rawTop = Number.isFinite(scroll.scrollRatioY) ? scroll.scrollRatioY * maxY : scroll.scrollTop || 0;
  let nextTop = Math.min(maxY, Math.max(0, rawTop));

  if (Number.isFinite(scroll.page) && scroll.page >= 1 && typeof node.querySelectorAll === "function") {
    const pages = [...node.querySelectorAll("[data-page-number]")];
    if (pages.length > 0) {
      const target = pages.find((el) => Number(el?.dataset?.pageNumber) === Number(scroll.page));
      if (!target) {
        // Multi-page view is still progressively rendering earlier pages; wait until the target page mounts.
        if (scroll.page > pages.length) return false;
      } else {
        const box = elementPageOffset(node, target);
        if (box.height <= 0) return false;
        const offset = Number.isFinite(scroll.pageOffsetRatio) ? scroll.pageOffsetRatio * box.height : 0;
        nextTop = Math.min(maxY, Math.max(0, box.top + offset));
      }
    }
  }

  if (Math.abs(node.scrollLeft - nextLeft) < 2 && Math.abs(node.scrollTop - nextTop) < 2) return false;
  node.scrollLeft = nextLeft;
  node.scrollTop = nextTop;
  return true;
}

function pickScroller(scope) {
  if (!scope) return null;
  const root = scope.nodeType === 9 ? scope.documentElement : scope;
  const nodes = [root];
  if (scope.nodeType === 9) {
    nodes.push(scope.scrollingElement, scope.documentElement, scope.body);
  }
  try {
    nodes.push(...scope.querySelectorAll("*"));
  } catch {
    /* ignore */
  }
  let best = null;
  let bestScore = 0;
  nodes.forEach((el) => {
    if (!el || el.nodeType !== 1) return;
    if (!canOverflow(el) && el !== scope.scrollingElement) return;
    const score = el.scrollHeight - el.clientHeight + (el.scrollWidth - el.clientWidth);
    if (score > bestScore) {
      best = el;
      bestScore = score;
    }
  });
  scope.querySelectorAll?.("iframe").forEach((frame) => {
    try {
      const inner = pickScroller(frame.contentDocument);
      if (!inner) return;
      const score = inner.scrollHeight - inner.clientHeight + (inner.scrollWidth - inner.clientWidth);
      if (score > bestScore) {
        best = inner;
        bestScore = score;
      }
    } catch {
      /* cross-origin */
    }
  });
  if (bestScore > 8) return best;
  return scope.nodeType === 9 ? scope.scrollingElement || scope.documentElement || null : null;
}

function canOverflow(node) {
  if (!node || node.nodeType !== 1) return false;
  try {
    const style = getComputedStyle(node);
    return style.overflowY === "auto" || style.overflowY === "scroll" || style.overflowX === "auto" || style.overflowX === "scroll";
  } catch {
    return false;
  }
}

export function resolveScroller(root) {
  if (!root) return null;
  if (root.tagName === "TEXTAREA") return root;
  if (root.tagName === "IFRAME") {
    try {
      return pickScroller(root.contentDocument);
    } catch {
      return null;
    }
  }

  const innerCandidates = root.querySelectorAll?.(INNER_SCROLLERS) || [];
  const inner =
    (root.matches?.(INNER_SCROLLERS) ? root : null) ||
    [...innerCandidates].find(
      (node) => !node.closest?.(".pdf-preview-layer.is-standby")
    ) ||
    innerCandidates[0] ||
    (root.matches?.("textarea") ? root : root.querySelector?.("textarea"));
  if (inner) return inner;

  const office = root.querySelector?.(".office-preview-frame");
  if (office) return resolveScroller(office);

  // Word/PDF canvas and plain text live inside the pane, which is the real scrollbar.
  if (root.querySelector?.(".word-canvas, .pdf-canvas") || root.classList?.contains("typed-preview")) {
    return root;
  }
  if (canOverflow(root)) return root;
  return pickScroller(root);
}

function firstScroller(refs) {
  for (const ref of refs) {
    const node = resolveScroller(ref?.current);
    if (node) return node;
  }
  return null;
}

export function usePaneScrollSync(leftRefs, rightRefs, scroll, onScroll, refreshKey) {
  const applyingRef = useRef(false);
  const scrollRef = useRef(scroll);
  const onScrollRef = useRef(onScroll);
  const lastUserScrollAtRef = useRef(0);
  const lastUserTargetRef = useRef(null);
  scrollRef.current = scroll;
  onScrollRef.current = onScroll;

  useEffect(() => {
    let frames = [];
    let nodes = [];
    let timer = 0;
    let scrollRaf = 0;
    let settleTimer = 0;
    let pendingTarget = null;
    const syncedHeights = new WeakMap();
    const observer = new MutationObserver(() => bind());

    function flushScroll() {
      scrollRaf = 0;
      const target = pendingTarget;
      pendingTarget = null;
      if (!target || applyingRef.current) return;
      if ((target.scrollHeight || 0) <= 0 || (target.clientHeight || 0) <= 0) return;
      if (scrollRef.current?.page > 1 && typeof target.querySelectorAll === "function") {
        const pages = target.querySelectorAll("[data-page-number]");
        if (pages.length > 0 && pages.length < scrollRef.current.page) return;
      }
      const prevPage = scrollRef.current?.page || 1;
      const metrics = readScrollMetrics(target);
      scrollRef.current = metrics;
      syncedHeights.set(target, target.scrollHeight);

      const otherNodes = nodes.filter((node) => node !== target);
      if (otherNodes.length > 0) {
        applyingRef.current = true;
        otherNodes.forEach((node) => {
          applyScrollMetrics(node, metrics);
          syncedHeights.set(node, node.scrollHeight);
        });
        frames.push(
          window.requestAnimationFrame(() => {
            applyingRef.current = false;
          })
        );
      }

      // Only notify parent React state immediately if the page number changed;
      // otherwise debounce until scrolling settles so scrolling runs at native 60/120fps.
      if (metrics.page && metrics.page !== prevPage) {
        window.clearTimeout(settleTimer);
        settleTimer = 0;
        onScrollRef.current?.(metrics);
      } else {
        window.clearTimeout(settleTimer);
        settleTimer = window.setTimeout(() => {
          settleTimer = 0;
          onScrollRef.current?.(scrollRef.current);
        }, 160);
      }
    }

    function handleScroll(event) {
      if (applyingRef.current) return;
      const target = event.currentTarget;
      lastUserScrollAtRef.current = typeof performance !== "undefined" ? performance.now() : Date.now();
      lastUserTargetRef.current = target;
      pendingTarget = target;
      if (!scrollRaf) {
        scrollRaf = window.requestAnimationFrame(flushScroll);
      }
    }

    function unbind() {
      nodes.forEach((node) => node.removeEventListener("scroll", handleScroll));
      nodes = [];
    }

    function bind() {
      const next = [firstScroller(leftRefs), firstScroller(rightRefs)].filter(Boolean);
      if (!next.length) return false;
      const sameNodes = next.length === nodes.length && next.every((node, index) => node === nodes[index]);
      const heightChanged = next.some((node) => (node.scrollHeight || 0) > 0 && syncedHeights.get(node) !== node.scrollHeight);
      if (sameNodes && !heightChanged) {
        if (timer && next.every((node) => (node.scrollHeight || 0) > 0)) {
          window.clearInterval(timer);
          timer = 0;
        }
        return next.length >= 2;
      }
      if (!sameNodes) {
        unbind();
        nodes = next;
        nodes.forEach((node) => node.addEventListener("scroll", handleScroll, { passive: true }));
      }
      const now = typeof performance !== "undefined" ? performance.now() : Date.now();
      const userScrolling = now - lastUserScrollAtRef.current < 250;
      applyingRef.current = true;
      nodes.forEach((node) => {
        if (userScrolling && node === lastUserTargetRef.current) {
          syncedHeights.set(node, node.scrollHeight);
          return;
        }
        if (applyScrollMetrics(node, scrollRef.current) || (node.scrollHeight || 0) > 0) {
          syncedHeights.set(node, node.scrollHeight);
        }
      });
      frames.push(
        window.requestAnimationFrame(() => {
          applyingRef.current = false;
        })
      );
      if (timer && nodes.every((node) => (node.scrollHeight || 0) > 0)) {
        window.clearInterval(timer);
        timer = 0;
      }
      return nodes.length >= 2;
    }

    function watchRoots() {
      observer.disconnect();
      [...leftRefs, ...rightRefs].forEach((ref) => {
        if (ref?.current) observer.observe(ref.current, { childList: true, subtree: true });
      });
    }

    bind();
    watchRoots();
    timer = window.setInterval(() => {
      bind();
    }, 250);

    return () => {
      if (timer) window.clearInterval(timer);
      if (scrollRaf) window.cancelAnimationFrame(scrollRaf);
      if (settleTimer) window.clearTimeout(settleTimer);
      observer.disconnect();
      frames.forEach((id) => window.cancelAnimationFrame(id));
      unbind();
    };
  }, [refreshKey]);

  useEffect(() => {
    const now = typeof performance !== "undefined" ? performance.now() : Date.now();
    if (now - lastUserScrollAtRef.current < 250) return undefined;
    const nodes = [firstScroller(leftRefs), firstScroller(rightRefs)].filter(Boolean);
    if (!nodes.length || !scroll) return undefined;
    applyingRef.current = true;
    nodes.forEach((node) => applyScrollMetrics(node, scroll));
    const timer = window.requestAnimationFrame(() => {
      applyingRef.current = false;
    });
    return () => window.cancelAnimationFrame(timer);
  }, [scroll?.scrollRatioX, scroll?.scrollRatioY, scroll?.page, scroll?.pageOffsetRatio]);
}
