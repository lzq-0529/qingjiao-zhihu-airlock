import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

test("upload dialog wraps scrollable body in upload-dialog-content between fixed head and actions", () => {
  const jsx = readFileSync(new URL("../../pages/redact-workbench.jsx", import.meta.url), "utf8");
  const headIdx = jsx.indexOf('<div className="upload-dialog-head">');
  const contentIdx = jsx.indexOf('<div className="upload-dialog-content">', headIdx);
  const dropIdx = jsx.indexOf('className={`upload-dropzone', contentIdx);
  const actionsIdx = jsx.indexOf('<div className="upload-actions">', dropIdx);
  assert.ok(headIdx > 0, "upload-dialog-head missing");
  assert.ok(contentIdx > headIdx, "upload-dialog-content must follow upload-dialog-head");
  assert.ok(dropIdx > contentIdx, "upload-dropzone must live inside upload-dialog-content");
  assert.ok(actionsIdx > dropIdx, "upload-actions must follow upload-dialog-content");
});

test("upload dialog CSS keeps upload-dialog-content and upload-file-list scrollable while actions stay pinned", () => {
  const styles = readFileSync(new URL("../../styles.css", import.meta.url), "utf8");
  assert.match(styles, /\.upload-dialog-content\s*\{[^}]*flex:\s*1 1 auto;[^}]*overflow-y:\s*auto;/);
  assert.match(styles, /\.upload-dialog-content \.upload-pdf-mode[\s\S]*?flex-shrink:\s*0;/);
  assert.match(styles, /\.upload-file-list\s*\{[^}]*max-height:\s*\d+px;[^}]*overflow-y:\s*auto;/);
});
