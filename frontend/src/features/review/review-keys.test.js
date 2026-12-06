import assert from "node:assert/strict";
import test from "node:test";
import { isTypingTarget, pickNextGroupKey, reviewKeyAction, stepGroupKey } from "./review-keys.js";
import { UndoHistory, createUndoStack } from "./undo-stack.js";

const body = { tagName: "BODY" };
const press = (key, extra = {}) => ({ key, target: body, ...extra });

test("letters map to review actions", () => {
  assert.equal(reviewKeyAction(press("j")), "next");
  assert.equal(reviewKeyAction(press("K")), "prev");
  assert.equal(reviewKeyAction(press("c")), null);
  assert.equal(reviewKeyAction(press("x")), "exclude");
  assert.equal(reviewKeyAction(press("X", { shiftKey: true })), "exclude-one");
  assert.equal(reviewKeyAction(press("n")), "mark");
  assert.equal(reviewKeyAction(press("e")), "edit");
  assert.equal(reviewKeyAction(press("/")), "search");
  assert.equal(reviewKeyAction(press("?", { shiftKey: true })), "help");
});

test("undo accepts Z, U and Cmd/Ctrl+Z; redo accepts Shift+Z and Cmd/Ctrl+Shift+Z", () => {
  assert.equal(reviewKeyAction(press("z")), "undo");
  assert.equal(reviewKeyAction(press("u")), "undo");
  assert.equal(reviewKeyAction(press("z", { metaKey: true })), "undo");
  assert.equal(reviewKeyAction(press("z", { ctrlKey: true })), "undo");
  assert.equal(reviewKeyAction(press("z", { ctrlKey: true, shiftKey: true })), "redo");
  assert.equal(reviewKeyAction(press("Z", { shiftKey: true })), "redo");
});

test("other modifier combinations are left to the browser", () => {
  assert.equal(reviewKeyAction(press("c", { metaKey: true })), null);
  assert.equal(reviewKeyAction(press("c", { ctrlKey: true })), null);
  assert.equal(reviewKeyAction(press("x", { altKey: true })), null);
  assert.equal(reviewKeyAction(press("J", { shiftKey: true })), null);
});

test("arrow keys only navigate when asked to", () => {
  assert.equal(reviewKeyAction(press("ArrowDown")), null);
  assert.equal(reviewKeyAction(press("ArrowDown"), { arrows: true }), "next");
  assert.equal(reviewKeyAction(press("ArrowUp"), { arrows: true }), "prev");
});

test("typing in a field never triggers review shortcuts", () => {
  for (const tagName of ["INPUT", "TEXTAREA", "SELECT"]) {
    assert.equal(reviewKeyAction({ key: "x", target: { tagName } }), null);
    assert.equal(reviewKeyAction({ key: "z", ctrlKey: true, target: { tagName } }), null);
  }
  assert.equal(reviewKeyAction({ key: "x", target: { tagName: "DIV", isContentEditable: true } }), null);
  assert.equal(isTypingTarget({ tagName: "DIV", getAttribute: () => "textbox" }), true);
  assert.equal(isTypingTarget({ tagName: "BUTTON", getAttribute: () => null }), false);
});

test("an open dialog and IME composition block shortcuts", () => {
  const inDialog = { tagName: "BUTTON", closest: (selector) => (selector === "dialog[open]" ? {} : null) };
  assert.equal(reviewKeyAction({ key: "x", target: inDialog }), null);
  assert.equal(reviewKeyAction(press("x", { isComposing: true })), null);
  assert.equal(reviewKeyAction(press("x", { defaultPrevented: true })), null);
});

test("stepGroupKey stops at the ends and starts sensibly", () => {
  const keys = ["a", "b", "c"];
  assert.equal(stepGroupKey(keys, "a", 1), "b");
  assert.equal(stepGroupKey(keys, "c", 1), "c");
  assert.equal(stepGroupKey(keys, "a", -1), "a");
  assert.equal(stepGroupKey(keys, "missing", 1), "a");
  assert.equal(stepGroupKey(keys, "missing", -1), "c");
  assert.equal(stepGroupKey([], "a", 1), "");
});

test("pickNextGroupKey prefers the next unconfirmed group", () => {
  const entries = [
    { key: "a", confirmed: false },
    { key: "b", confirmed: true },
    { key: "c", confirmed: false },
    { key: "d", confirmed: true },
  ];
  assert.equal(pickNextGroupKey(entries, "a"), "c");
  assert.equal(pickNextGroupKey(entries, "c"), "d");
  // Nothing after "d": fall back to the nearest unconfirmed group before it.
  assert.equal(pickNextGroupKey(entries, "d"), "c");
  assert.equal(pickNextGroupKey(entries, "gone"), "a");
  assert.equal(pickNextGroupKey([], "a"), "");
  assert.equal(pickNextGroupKey([{ key: "a", confirmed: true }], "a"), "");
});

test("undo stack is bounded and last-in first-out", () => {
  const stack = createUndoStack(2);
  stack.push({ label: "1" });
  stack.push({ label: "2" });
  stack.push({ label: "3" });
  assert.equal(stack.size, 2);
  assert.equal(stack.pop().label, "3");
  assert.equal(stack.pop().label, "2");
  assert.equal(stack.pop(), undefined);
});

test("undo history keeps documents apart", () => {
  const history = new UndoHistory();
  history.push("doc-1", { label: "a" });
  history.push("doc-2", { label: "b" });
  assert.equal(history.peek("doc-1").label, "a");
  assert.equal(history.pop("doc-2").label, "b");
  assert.equal(history.pop("doc-2"), undefined);
  history.clear("doc-1");
  assert.equal(history.pop("doc-1"), undefined);
  assert.equal(history.pop("never-seen"), undefined);
});
