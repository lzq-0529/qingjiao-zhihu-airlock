import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createPdfPageCache, enrichPageTextIndex, pdfCacheKey } from "./pdf-page-cache.js";
import { syncOfficeCacheKey } from "../office/office-runtime.js";

test("pdfCacheKey distinguishes links and base64 payloads deterministically", () => {
  assert.equal(pdfCacheKey(""), "");
  assert.equal(pdfCacheKey("/api/documents/d1/blob/originalBase64?v=1"), "/api/documents/d1/blob/originalBase64?v=1");
  const a = "JVBERi0xLjQK" + "A".repeat(5000) + "1111";
  const b = "JVBERi0xLjQK" + "A".repeat(5000) + "2222";
  assert.equal(pdfCacheKey(a), pdfCacheKey(a));
  assert.notEqual(pdfCacheKey(a), pdfCacheKey(b));
});

test("pdfCacheKey and syncOfficeCacheKey distinguish same-length payloads that differ only between coarse sample steps", () => {
  // Construct two 200KB base64 strings with identical prefix, suffix, length, and 100-byte intervals,
  // differing only at a single interior byte (offset 1003).
  const base = "A".repeat(200_000);
  const mutated = base.slice(0, 1003) + "B" + base.slice(1004);
  assert.equal(base.length, mutated.length);
  assert.notEqual(pdfCacheKey(base), pdfCacheKey(mutated));
  assert.notEqual(syncOfficeCacheKey("doc.docx", base), syncOfficeCacheKey("doc.docx", mutated));
});

test("createPdfPageCache never returns incomplete page lists from getPages", () => {
  const cache = createPdfPageCache(4);
  cache.setPages("docPartial", [{ key: "1", chars: [{ ch: "A" }] }], { complete: false });
  assert.equal(cache.getPages("docPartial"), null, "incomplete progressive load must not be served as a complete document");

  cache.setPages("docPartial", [{ key: "1", chars: [{ ch: "A" }] }, { key: "2", chars: [{ ch: "B" }] }], { complete: true });
  assert.equal(cache.getPages("docPartial")?.length, 2);
});

test("viewer components enforce per-document isolation keys and guards against cross-file page bleed", () => {
  const pdfPreviewSrc = readFileSync(new URL("./pdf-preview.jsx", import.meta.url), "utf8");
  const officePreviewSrc = readFileSync(new URL("../office/office-preview.jsx", import.meta.url), "utf8");
  const workbenchSrc = readFileSync(new URL("../../../pages/redact-workbench.jsx", import.meta.url), "utf8");

  // 1. PdfPage must be keyed by both pdfCacheKey(source) and page.key, and must clear stale image when uncached.
  assert.match(
    pdfPreviewSrc,
    /key=\{`\$\{pdfCacheKey\(source\)\}:\$\{page\.key\}`\}/,
    "PdfPage must include pdfCacheKey(source) in its React key so switching documents never reuses page slots"
  );
  assert.match(
    pdfPreviewSrc,
    /setImage\(""\);\s*setRenderError\(""\);/,
    "PdfPage must reset image state immediately when the new source page is not in cache"
  );

  // 2. ocrPages effect must guard against incomplete page loads and empty {} OCR entries.
  assert.match(
    pdfPreviewSrc,
    /completeSourceRef\.current !== sourceKey/,
    "ocrPages effect must not write partial page arrays into sharedPdfPageCache before all pages finish loading"
  );
  assert.match(
    pdfPreviewSrc,
    /function hasOcrPageContent\(entry\)/,
    "ocrPages effect must ignore empty {} entries so non-OCR pages do not trigger false cache overwrites"
  );

  // A same-name replacement can have different content. Discard the old PDF
  // before the browser paints, and scope retained editors to exact input bytes.
  assert.match(officePreviewSrc, /converted\?\.input === input \? converted : null/);
  assert.match(officePreviewSrc, /const pdf = link \? fileBase64 : current\?\.pdf/);
  assert.match(officePreviewSrc, /useMemo\(\(\) => \(\{ ready: false \}\), \[artifact, name\]\)/);
  assert.match(workbenchSrc, /JSON.stringify\(\[activeDoc.id, activeDoc.sourceVersion, activeDoc.sourceEpoch\]\)/);
  assert.match(workbenchSrc, /readerKey \+ "-result-" \+ \(officePane \? officeReviewRevision/);

  // 4. TypedDocumentView in redact-workbench.jsx must be keyed by activeDoc.id in both source and result panes.
  const keyedViews = workbenchSrc.match(/<TypedDocumentView\s+key=\{activeDoc\.id\}/g) || [];
  assert.equal(
    keyedViews.length,
    2,
    "Both source and result TypedDocumentView instances must carry key={activeDoc.id}"
  );

  // 5. exportRedacted must bind targetDocId before awaiting network calls.
  assert.match(
    workbenchSrc,
    /async function exportRedacted\(options\)\s*\{\s*const targetDocId = activeDoc\.id;/,
    "exportRedacted must capture targetDocId up front so slow exports never mutate a newly selected document"
  );
});

test("enrichPageTextIndex precomputes usableChars and haystack once per chars array", () => {
  const chars = [
    { ch: "甲", x: 0, y: 0, width: 10, height: 10 },
    { ch: " ", x: 10, y: 0, width: 5, height: 10 },
    { ch: "方", x: 15, y: 0, width: 10, height: 10 },
  ];
  const first = enrichPageTextIndex({ key: "1", width: 100, height: 200, chars });
  assert.equal(first.haystack, "甲方");
  assert.equal(first.usableChars.length, 2);
  const second = enrichPageTextIndex(first);
  assert.equal(second, first);
});

test("createPdfPageCache retains pages and blob URLs and revokes only on LRU eviction", () => {
  const revoked = [];
  const cache = createPdfPageCache(2, { revokeUrl: (url) => revoked.push(url) });

  cache.setPages("docA", [{ key: "1", chars: [{ ch: "A" }] }]);
  cache.setImage("docA", "1", "blob:docA-p1");
  cache.setPages("docB", [{ key: "1", chars: [{ ch: "B" }] }]);
  cache.setImage("docB", "1", "blob:docB-p1");

  // Touch docA so docB becomes LRU
  assert.equal(cache.getPages("docA")?.[0]?.haystack, "A");
  assert.equal(cache.getImage("docA", "1"), "blob:docA-p1");

  // Adding docC evicts docB and revokes its blob URL
  cache.setPages("docC", [{ key: "1", chars: [{ ch: "C" }] }]);
  cache.setImage("docC", "1", "blob:docC-p1");

  assert.equal(cache.getPages("docB"), null);
  assert.deepEqual(revoked, ["blob:docB-p1"]);
  assert.equal(cache.getImage("docA", "1"), "blob:docA-p1");
  assert.equal(cache.getImage("docC", "1"), "blob:docC-p1");
});
