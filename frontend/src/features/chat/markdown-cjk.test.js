import test from "node:test";
import assert from "node:assert/strict";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { remarkCjkStrong } from "./markdown-cjk.js";

function render(text) {
  return renderToStaticMarkup(
    createElement(ReactMarkdown, { remarkPlugins: [remarkGfm, remarkCjkStrong] }, text)
  );
}

test("bold closing on CJK punctuation before a letter renders", () => {
  assert.equal(
    render("**结论：共 10 处。**以下保持占位符原样。"),
    "<p><strong>结论：共 10 处。</strong>以下保持占位符原样。</p>"
  );
});

test("bold opening on a CJK quote after a letter renders", () => {
  assert.equal(
    render("负责人为**「{{人名_0001}}」**。"),
    "<p>负责人为<strong>「{{人名_0001}}」</strong>。</p>"
  );
});

test("ordinary bold and code spans are left to CommonMark", () => {
  assert.equal(render("普通 **粗体** 文本"), "<p>普通 <strong>粗体</strong> 文本</p>");
  assert.equal(render("`**不是粗体。**后文`"), "<p><code>**不是粗体。**后文</code></p>");
});
