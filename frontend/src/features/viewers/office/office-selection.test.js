import assert from "node:assert/strict";
import test from "node:test";
import { attachWordSelection } from "../../../../public/onlyoffice-preview/office-selection.js";

function nativeSelectionFixture() {
  const listeners = new Map();
  const frames = new Map();
  const callbacks = new Map();
  const reports = [];
  let text = "表格选区", id = 0;
  const outer = {
    requestAnimationFrame(cb) { frames.set(++id, cb); return id; },
    cancelAnimationFrame(key) { frames.delete(key); },
    clearTimeout() {},
  };
  const inner = {
    parent: outer,
    frameElement: {
      offsetWidth: 200, offsetHeight: 200, clientLeft: 0, clientTop: 0,
      getBoundingClientRect: () => ({left: 20, top: 30, width: 200, height: 200}),
    },
    addEventListener: (name, cb) => listeners.set(name, cb),
    removeEventListener(name, cb) { assert.equal(listeners.get(name), cb); listeners.delete(name); },
    editor: {
      asc_GetSelectedText: () => text,
      asc_GetSelectionBounds: () => [[12, 16], [46, 20]],
      asc_registerCallback: (name, cb) => callbacks.set(name, cb),
      asc_unregisterCallback(name, cb) { assert.equal(callbacks.get(name), cb); callbacks.delete(name); },
    },
  };
  const host = {ownerDocument: {defaultView: outer}, querySelectorAll: () => [{contentWindow: inner}]};
  const selection = attachWordSelection({host, onSelection: pick => reports.push(pick)});
  const flush = () => { const pending = [...frames.values()]; frames.clear(); pending.forEach(fn => fn()); };
  const gesture = (name, overrides = {}) => listeners.get(name)?.({
    isTrusted: true, isPrimary: true, pointerId: 2, button: 0, clientX: 12, clientY: 16,
    target: {closest: () => true}, ...overrides,
  });
  return { selection, gesture, flush, callbacks, listeners, reports, setText: s => { text = s; } };
}

test("only deliberate native Word input creates a manual pick and disposal cancels queued reads", () => {
  const f = nativeSelectionFixture();
  f.callbacks.get("asc_onSelectionCancel")();
  f.gesture("pointerdown", {isTrusted: false});
  f.gesture("pointerup", {clientX: 46});
  f.gesture("pointerdown");
  f.gesture("pointerup");
  f.flush();
  assert.deepEqual(f.reports, []);
  f.gesture("pointerdown");
  f.gesture("pointerup", {clientX: 46});
  f.flush();
  assert.deepEqual(f.reports, [{text: "表格选区", x: 66, y: 46}]);
  f.gesture("wheel");
  f.gesture("keyup", {key: "ArrowRight", shiftKey: true});
  f.selection.dispose();
  f.flush();
  assert.deepEqual(f.reports.at(-1), {text: ""});
  assert.equal(f.reports.length, 2);
  assert.equal(f.listeners.size, 0);
  assert.equal(f.callbacks.size, 0);
});

test("Word keyboard selections count Unicode code points at the manual marking boundary", () => {
  const f = nativeSelectionFixture();
  for (const length of [200, 201]) {
    f.setText("𠮷".repeat(length));
    f.gesture("keyup", {key: "a", metaKey: true});
    f.flush();
  }
  assert.deepEqual(f.reports, [
    {text: "𠮷".repeat(200), x: 66, y: 50},
    {text: "", reason: "too-long"},
  ]);
  f.selection.dispose();
});
