import test from "node:test";
import assert from "node:assert/strict";
import { applyScrollMetrics, readScrollMetrics } from "./scroll-sync.js";

test("readScrollMetrics uses ratios so different pane sizes stay aligned", () => {
  const metrics = readScrollMetrics({
    scrollLeft: 40,
    scrollTop: 150,
    scrollWidth: 200,
    clientWidth: 100,
    scrollHeight: 400,
    clientHeight: 100,
  });
  assert.equal(metrics.scrollRatioX, 0.4);
  assert.equal(metrics.scrollRatioY, 0.5);
});

test("applyScrollMetrics maps the same ratio onto another pane", () => {
  const node = {
    scrollLeft: 0,
    scrollTop: 0,
    scrollWidth: 300,
    clientWidth: 100,
    scrollHeight: 800,
    clientHeight: 200,
  };
  assert.equal(applyScrollMetrics(node, { scrollRatioX: 0.4, scrollRatioY: 0.5 }), true);
  assert.equal(node.scrollLeft, 80);
  assert.equal(node.scrollTop, 300);
});

test("page-numbered scrollers keep the exact page and intra-page offset across views", () => {
  const makeScroller = (pageHeight, gap = 20, count = 10, scrollTop = 0) => {
    const pages = Array.from({ length: count }, (_, idx) => ({
      dataset: { pageNumber: String(idx + 1) },
      offsetTop: idx * (pageHeight + gap),
      offsetHeight: pageHeight,
    }));
    return {
      scrollLeft: 0,
      scrollTop,
      scrollWidth: 600,
      clientWidth: 600,
      scrollHeight: count * (pageHeight + gap),
      clientHeight: 500,
      offsetTop: 0,
      querySelectorAll(selector) {
        return selector === "[data-page-number]" ? pages : [];
      },
    };
  };

  // Source view scrolled to 25% into page 5 (index 4).
  const source = makeScroller(800, 20, 10, 4 * 820 + 200);
  const metrics = readScrollMetrics(source);
  assert.equal(metrics.page, 5);
  assert.equal(metrics.totalPages, 10);
  assert.equal(metrics.pageOffsetRatio, 0.25);

  // Redacted view where pages are slightly taller (900px each) still lands at 25% into page 5.
  const redacted = makeScroller(900, 20, 10, 0);
  assert.equal(applyScrollMetrics(redacted, metrics), true);
  assert.equal(redacted.scrollTop, 4 * 920 + 225);
  assert.equal(readScrollMetrics(redacted).page, 5);
});

test("applyScrollMetrics waits when target page has not been rendered yet", () => {
  const partialPages = [1, 2].map((num, idx) => ({
    dataset: { pageNumber: String(num) },
    offsetTop: idx * 800,
    offsetHeight: 780,
  }));
  const loadingNode = {
    scrollLeft: 0,
    scrollTop: 0,
    scrollWidth: 600,
    clientWidth: 600,
    scrollHeight: 1600,
    clientHeight: 500,
    offsetTop: 0,
    querySelectorAll(selector) {
      return selector === "[data-page-number]" ? partialPages : [];
    },
  };
  assert.equal(applyScrollMetrics(loadingNode, { page: 5, pageOffsetRatio: 0.2, scrollRatioY: 0.5 }), false);
  assert.equal(loadingNode.scrollTop, 0);
});
