import test from "node:test";
import assert from "node:assert/strict";
import { deoverlapMaskBoxes, fitBoxFontSize, visualRegionLabelBox } from "./pdf-mask-fit.js";

test("fitBoxFontSize scales large boxes up to 28px and shrinks narrow boxes to fit width", () => {
  const large = fitBoxFontSize("{{机构_0118}}", { width: 280, height: 180 });
  const medium = fitBoxFontSize("{{机构_0118}}", { width: 120, height: 22 });
  const narrow = fitBoxFontSize("{{机构_0118}}", { width: 42, height: 22 });
  assert.equal(large, 28);
  assert.ok(medium >= 12 && medium <= 16, `expected medium around 14, got ${medium}`);
  assert.ok(narrow >= 4 && narrow < medium, `expected narrow < medium, got ${narrow}`);
});

test("visualRegionLabelBox uses 80% x 28% for upright stamps and swaps for tall vertical stamps", () => {
  const wide = visualRegionLabelBox(200, 100);
  assert.ok(Math.abs(wide.width - 160) < 1e-6);
  assert.ok(Math.abs(wide.height - 28) < 1e-6);
  const tall = visualRegionLabelBox(50, 200);
  assert.ok(Math.abs(tall.width - 14) < 1e-6);
  assert.ok(Math.abs(tall.height - 160) < 1e-6);
});

test("deoverlapMaskBoxes drops nested duplicate token boxes and splits partially overlapping boxes", () => {
  const result = deoverlapMaskBoxes([
    { x: 10, y: 10, width: 100, height: 20, text: "{{机构_0118}}" },
    { x: 15, y: 12, width: 70, height: 16, text: "{{机构_0118}}" },
    { x: 180, y: 10, width: 50, height: 20, text: "{{人名_0001}}" },
    { x: 215, y: 10, width: 50, height: 20, text: "{{电话_0001}}" },
  ]);
  assert.equal(result[1], null);
  assert.ok(result[2].x + result[2].width <= result[3].x, "adjacent overlapping boxes must be separated");
});
