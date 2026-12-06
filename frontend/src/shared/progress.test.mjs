import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { transformSync } from "esbuild";
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";

const require = createRequire(import.meta.url);
const module = { exports: {} };
const source = readFileSync(new URL("./progress.jsx", import.meta.url), "utf8");
const { code } = transformSync(source, { loader: "jsx", format: "cjs" });
new Function("require", "module", "exports", code)(require, module, module.exports);
const { RedactProgress } = module.exports;
const render = (props) => renderToStaticMarkup(React.createElement(RedactProgress, props));

test("unknown progress shows activity without invented stages or percentages", () => {
  const html = render({ kind: "pdf", live: true });
  assert.match(html, /正在处理 PDF/);
  assert.match(html, /is-idle/);
  assert.doesNotMatch(html, /<small>|width:|正在识别敏感字段|正在按映射表/);
});

test("the final page and saving messages stay visible without a completed bar", () => {
  for (const detail of ["正在应用脱敏：已完成 23/24 页", "页面脱敏已完成，共 24 页；正在生成文件", "正在保存脱敏结果…"]) {
    const html = render({ kind: "pdf", live: true, detail });
    assert.ok(html.includes(detail));
    assert.doesNotMatch(html, /100%|<small>/);
    assert.match(html, /aria-atomic="true"/);
  }
});

test("a still-mounted waiting overlay never claims 100 percent", () => {
  assert.match(render({ percent: 100, live: true }), /当前阶段 99%/);
  assert.match(render({ percent: 0 }), /当前阶段 0%/);
  assert.doesNotMatch(render({ percent: NaN }), /NaN|<small>/);
  assert.doesNotMatch(render({ percent: Infinity }), /Infinity|<small>/);
});

test("preview generation keeps its actual title instead of claiming source preview", () => {
  const html = render({ kind: "pdf", title: "正在生成还原预览" });
  assert.match(html, /正在生成还原预览/);
  assert.doesNotMatch(html, /正在生成原件预览|<small>/);
});

test("task cancellation is available inside the waiting card only when supported", () => {
  assert.match(render({ onCancel: () => {} }), /class="job-cancel"/);
  assert.doesNotMatch(render({}), /class="job-cancel"/);
});

test("running and paused tones expose semantic progress classes without inline buttons", () => {
  const runningHtml = render({ kind: "pdf", tone: "running", title: "正在重新脱敏…" });
  assert.match(runningHtml, /redact-progress tone-running/);
  assert.doesNotMatch(runningHtml, /class="job-cancel"/);
  const pausedHtml = render({ kind: "pdf", tone: "paused", title: "脱敏已暂停" });
  assert.match(pausedHtml, /redact-progress tone-paused/);
  assert.match(pausedHtml, /redact-progress-spin is-paused/);
  assert.match(pausedHtml, /class="is-paused"/);
});
