import test from "node:test";
import assert from "node:assert/strict";
import { extractOcrChars, mergePageCharsWithOcr, mergeTextCharsToRects, selectCharsInBox, weightedTextUnits } from "./pdf-layout.js";

test("mixed Chinese and ASCII PDF text uses proportional glyph widths", () => {
  const units = weightedTextUnits("电话138", 100);
  assert.equal(units.length, 5);
  assert.ok(units[0].width > units[2].width);
  assert.ok(units[1].width > units[3].width);
  const right = units.at(-1).offset + units.at(-1).width;
  assert.ok(Math.abs(right - 100) < 0.0001);
});

test("selectCharsInBox selects wrapped fields across lines in reading order", () => {
  const line1 = "甲方（委托人）：北京星河科技有";
  const line2 = "限公司（以下简称甲方）";
  const chars = [
    ...Array.from(line1).map((ch, i) => ({
      ch,
      x: 80 + i * 20,
      y: 100,
      width: 20,
      height: 16,
    })),
    ...Array.from(line2).map((ch, i) => ({
      ch,
      x: 80 + i * 20,
      y: 128,
      width: 20,
      height: 16,
    })),
  ];
  // "北" is at index 8 on line 1 (x = 80 + 8*20 = 240); "司" is at index 2 on line 2 (x = 80 + 2*20 + 20 = 140)
  const start = { x: 245 / 600, y: 108 / 800 };
  const end = { x: 135 / 600, y: 136 / 800 };
  const box = {
    x0: Math.min(start.x, end.x),
    y0: Math.min(start.y, end.y),
    x1: Math.max(start.x, end.x),
    y1: Math.max(start.y, end.y),
  };

  const picked = selectCharsInBox(chars, box, 600, 800, start, end);
  assert.equal(picked.text, "北京星河科技有\n限公司");
  assert.equal(picked.bboxes.length, 2);
  // Line 1 bbox covers x=240..380, Line 2 bbox covers x=80..140
  assert.ok(Math.abs(picked.bboxes[0][0] - 240 / 600) < 0.001);
  assert.ok(Math.abs(picked.bboxes[0][2] - 380 / 600) < 0.001);
  assert.ok(Math.abs(picked.bboxes[1][0] - 80 / 600) < 0.001);
  assert.ok(Math.abs(picked.bboxes[1][2] - 140 / 600) < 0.001);
});

test("selectCharsInBox always selects in reading order across lines even when end.x > start.x or lines have spaces", () => {
  const line1 = "甲方根据《中华人民共和国政府采购法》《昆";
  const line2 = "明市人民政府关于印发通知》（昆政发";
  const line3 = "〔2016〕 11 号）、《实施意见》";
  const chars = [
    ...Array.from(line1).map((ch, i) => ({
      ch,
      x: 60 + i * 20,
      y: 100,
      width: 20,
      height: 16,
    })),
    ...Array.from(line2).map((ch, i) => ({
      ch,
      x: 60 + i * 20,
      y: 128,
      width: 20,
      height: 16,
    })),
    ...Array.from(line3).filter((ch) => ch !== " ").map((ch, i) => ({
      ch,
      x: 60 + i * 20 + (i >= 6 ? 25 : 0),
      y: 156,
      width: 20,
      height: 16,
    })),
  ];
  // User drags from "《昆" on line 1 (index 18, x=420) to "通知》" on line 2 (index 11, x=280),
  // or from middle of line 2 (index 13, x=320) to right side of line 3 (end.x > start.x)
  const start = { x: 325 / 600, y: 132 / 800 };
  const end = { x: 420 / 600, y: 162 / 800 };
  const box = {
    x0: Math.min(start.x, end.x),
    y0: Math.min(start.y, end.y),
    x1: Math.max(start.x, end.x),
    y1: Math.max(start.y, end.y),
  };

  const picked = selectCharsInBox(chars, box, 600, 800, start, end);
  assert.equal(picked.text, "（昆政发\n〔2016〕11号）、《实施意见》");
  assert.equal(picked.bboxes.length, 2);
});

test("extractOcrChars splits multi-line OCR blocks into distinct vertical rows", () => {
  const ocrPage = {
    width: 1000,
    height: 1000,
    blocks: [
      {
        text: "上海云帆信息\n科技有限公司",
        bbox: [100, 200, 340, 280],
      },
    ],
  };
  const chars = extractOcrChars(ocrPage, { width: 500, height: 500 });
  const firstRowY = chars[0].y;
  const lastRowY = chars.at(-1).y;
  assert.ok(lastRowY > firstRowY + 10);
});

test("mergePageCharsWithOcr replaces invisible text layer for full-page OCR and appends for embedded_images", () => {
  const baseChars = Array.from({ length: 25 }, (_, i) => ({ ch: "旧", x: i * 10, y: 10, width: 10, height: 12 }));
  const fullOcr = {
    width: 100,
    height: 100,
    chars: [{ c: "新", bbox: [10, 20, 20, 32] }],
  };
  const replaced = mergePageCharsWithOcr(baseChars, fullOcr, { width: 100, height: 100 }, true);
  assert.equal(replaced.length, 1);
  assert.equal(replaced[0].ch, "新");

  const embedded = { ...fullOcr, source: "embedded_images" };
  const appended = mergePageCharsWithOcr(baseChars, embedded, { width: 100, height: 100 }, true);
  assert.equal(appended.length, 26);
});

test("mergeTextCharsToRects does not stretch boxes across wide blank gaps", () => {
  const rects = mergeTextCharsToRects([
    { ch: "律", x: 100, y: 200, width: 12, height: 14 },
    { ch: "师", x: 112, y: 200, width: 12, height: 14 },
    { ch: "费", x: 520, y: 200, width: 12, height: 14 },
  ]);
  assert.equal(rects.length, 2);
  assert.ok(rects[0].width < 40);
  assert.ok(rects[1].width < 30);
});
