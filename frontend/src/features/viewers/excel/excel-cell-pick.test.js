import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

// Exercise the shared Native/Fallback click handler without loading the JSX
// viewer or replacing its selection decisions with a separate test model.
const source = readFileSync(new URL("./excel-workbook-view.jsx", import.meta.url), "utf8");
function actualHandler(name) {
  const start = source.indexOf(`export function ${name}(`);
  const end = source.indexOf("\nexport ", start + 1);
  assert.ok(start >= 0 && end > start, `the actual ${name} handler must be available`);
  return source.slice(start, end).replace("export function", "function");
}
const handler = actualHandler("handlePickableCellClick");

function harness({ isCollapsed = true } = {}) {
  const calls = [];
  const rect = { left: 10, top: 20, width: 100, height: 24 };
  const window = { getSelection: () => ({ isCollapsed }) };
  const run = new Function("window", `${handler}; return handlePickableCellClick;`)(window);
  let prevented = 0;
  const event = {
    preventDefault: () => { prevented += 1; },
    currentTarget: { getBoundingClientRect: () => rect },
  };
  return { run, event, calls, rect, prevented: () => prevented };
}

for (const modifier of [null, "ctrlKey", "metaKey"]) {
  test(`${modifier || "ordinary"} Excel cell click forwards its exact selection modifiers`, () => {
    const h = harness();
    h.run({ ...h.event, ...(modifier ? { [modifier]: true } : {}) }, { start: 10, end: 14, text: " 苹果 " }, payload => h.calls.push(payload));
    assert.equal(h.calls.length, 1);
    assert.deepEqual(h.calls[0], {
      start: 10, end: 14, text: " 苹果 ", originalText: "苹果", value: "苹果",
      ctrlKey: modifier === "ctrlKey", metaKey: modifier === "metaKey", rect: h.rect,
    });
    assert.equal(h.prevented(), 1);
  });
}

test("ordinary empty or whitespace-only cell clicks request a clear without inventing a text range", () => {
  for (const cell of [
    { text: "" },
    { text: "", start: 10, end: 10 },
    { text: "   ", start: 10, end: 13 },
    { text: "value", start: Number.NaN, end: 14 },
    { text: "value", start: 10, end: Number.POSITIVE_INFINITY },
  ]) {
    const h = harness();
    h.run(h.event, cell, payload => h.calls.push(payload));
    assert.deepEqual(h.calls, [{ clearSelection: true }]);
  }
});

for (const modifier of ["ctrlKey", "metaKey"]) {
  test(`${modifier} click on empty or whitespace-only cells leaves the selection untouched`, () => {
    for (const cell of [{ text: "" }, { text: "   ", start: 10, end: 13 }]) {
      const h = harness();
      h.run({ ...h.event, [modifier]: true }, cell, payload => h.calls.push(payload));
      assert.deepEqual(h.calls, []);
    }
  });
}

test("a real text drag is preserved instead of converted into an Excel cell pick", () => {
  const h = harness({ isCollapsed: false });
  h.run(h.event, { text: "苹果", start: 10, end: 12 }, payload => h.calls.push(payload));
  assert.deepEqual(h.calls, []);
  assert.equal(h.prevented(), 0);
});

test("primary header presses prevent native text selection and clear any stale header range", () => {
  const headerHandler = actualHandler("preventExcelHeaderTextSelection");
  for (const modifiers of [{}, { shiftKey: true }, { ctrlKey: true }, { metaKey: true }]) {
    const calls = [];
    const window = { getSelection: () => ({ removeAllRanges: () => calls.push("clear-native-range") }) };
    const run = new Function("window", `${headerHandler}; return preventExcelHeaderTextSelection;`)(window);
    run({ button: 0, ...modifiers, preventDefault: () => calls.push("prevent-default") });
    assert.deepEqual(calls, ["prevent-default", "clear-native-range"]);
  }
});

test("secondary header presses retain the browser context menu and native selection", () => {
  const headerHandler = actualHandler("preventExcelHeaderTextSelection");
  const calls = [];
  const window = { getSelection: () => ({ removeAllRanges: () => calls.push("clear-native-range") }) };
  const run = new Function("window", `${headerHandler}; return preventExcelHeaderTextSelection;`)(window);
  run({ button: 2, preventDefault: () => calls.push("prevent-default") });
  assert.deepEqual(calls, []);
});
