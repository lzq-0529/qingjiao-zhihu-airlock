import test from "node:test";
import assert from "node:assert/strict";

import { hasPdfItemLayout, marksFromPdfLayout, pdfLayoutCoversItems } from "./pdf-item-layout.js";

test("blackout PDFs keep selectable marks without any searchable text", () => {
  const pages = [
    { width: 600, height: 800, chars: [] },
    { width: 600, height: 800, chars: [] },
  ];
  const items = [
    {
      id: "ORGANIZATION_0001",
      entity_type: "ORGANIZATION",
      original_text: "中信信托",
      redacted_text: "{{机构_0001}}",
    },
  ];
  const layout = {
    ORGANIZATION_0001: [
      {
        page: 2,
        bbox: [0.1, 0.2, 0.3, 0.25],
        coordinate_space: "normalized",
      },
    ],
  };

  const marks = marksFromPdfLayout(pages, items, layout, "redacted");

  assert.equal(marks[0].length, 0);
  assert.equal(marks[1].length, 1);
  assert.equal(marks[1][0].id, "ORGANIZATION_0001");
  assert.equal(marks[1][0].title, "中信信托");
  assert.equal(marks[1][0].originalText, "中信信托");
  assert.equal(marks[1][0].redactedText, "{{机构_0001}}");
  assert.deepEqual(
    {
      x: Math.round(marks[1][0].x),
      y: Math.round(marks[1][0].y),
      width: Math.round(marks[1][0].width),
      height: Math.round(marks[1][0].height),
    },
    { x: 58, y: 159, width: 124, height: 42 }
  );
});

test("live redaction marks are positioned against original PDF pages", () => {
  const pages = [{ width: 100, height: 100, chars: [] }];
  const items = [
    {
      id: "PHONE_0001",
      entity_type: "PHONE",
      original_text: "13800138000",
      redacted_text: "{{电话_0001}}",
    },
  ];
  const layout = {
    PHONE_0001: [{ page: 1, bbox: [0.1, 0.1, 0.4, 0.2] }],
  };

  const marks = marksFromPdfLayout(pages, items, layout, "live-redacted");

  assert.equal(marks[0][0].title, "13800138000");
  assert.equal(marks[0][0].originalText, "13800138000");
  assert.equal(marks[0][0].redactedText, "{{电话_0001}}");
});

test("layout ignores removed items so deselection removes its click target", () => {
  const pages = [{ width: 100, height: 100, chars: [] }];
  const layout = {
    removed: [{ page: 1, bbox: [0, 0, 0.2, 0.2] }],
  };

  assert.deepEqual(marksFromPdfLayout(pages, [], layout, "source"), [[]]);
});

test("legacy PDF maps without coordinates are detected for one-time regeneration", () => {
  const items = [{ id: "PHONE_0001" }];

  assert.equal(hasPdfItemLayout(items, {}), false);
  assert.equal(
    hasPdfItemLayout(items, {
      PHONE_0001: [{ page: 1, bbox: [0.1, 0.1, 0.2, 0.2] }],
    }),
    true
  );
});

test("incomplete pdf_layout is not treated as covering all fields", () => {
  const items = [
    {
      id: "ORG_1",
      original_text: "开户行甲",
      redacted_text: "{{机构_0001}}",
    },
    {
      id: "ACC_1",
      original_text: "5101010120010015332",
      redacted_text: "{{账号_0001}}",
    },
  ];
  assert.equal(
    pdfLayoutCoversItems(items, {
      ORG_1: [{ page: 1, bbox: [0.1, 0.1, 0.2, 0.2] }],
    }),
    false
  );
  assert.equal(
    pdfLayoutCoversItems(items, {
      ORG_1: [{ page: 1, bbox: [0.1, 0.1, 0.2, 0.2] }],
      ACC_1: [{ page: 1, bbox: [0.1, 0.3, 0.4, 0.35] }],
    }),
    true
  );
});
