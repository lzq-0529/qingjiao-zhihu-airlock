import test from "node:test";
import assert from "node:assert/strict";
import { captureOfficeView, restoreOfficeView, watchWordLayout } from "../../../../public/onlyoffice-preview/office-view-state.js";

function fixture({ y = 3600, x = 40, selectedY = 200, selectedText = "", count = 1 } = {}) {
  const value = { y, x, zoom: 175, documentHeight: 6000, selectedY, selectedText, selections: [], callbacks: new Map() };
  const rect = { top: 0, height: 1000 };
  const api = {
    GetCurrentVisiblePage: () => Math.floor(value.y / 2000),
    getCountPages: () => 3,
    getCurrentPage: () => Math.floor(value.selectedY / 2000),
    GetDocHeightPx: () => value.documentHeight,
    asc_GetSelectedText: () => value.selectedText,
    asc_GetSelectionBounds: () => [[200 - value.x, value.selectedY - value.y], [200 - value.x, value.selectedY - value.y + 20], [250 - value.x, value.selectedY - value.y]],
    ViewScrollToY: (next) => { value.y = next; },
    ViewScrollToX: (next) => { value.x = next; },
    zoom: (next) => { value.zoom = next; },
    asc_registerCallback: (name, callback) => { value.callbacks.set(name, callback); },
    asc_unregisterCallback: (name, callback) => { if (value.callbacks.get(name) === callback) value.callbacks.delete(name); },
    asc_findText: () => count,
    asc_StartTextAroundSearch: () => {
      value.callbacks.get("asc_onGetTextAroundSearchPack")?.([[1, ["", "chosen", ""]]]);
      value.callbacks.get("asc_onEndTextAroundSearch")?.();
    },
    asc_SelectSearchElement: (id) => { value.selections.push(id); value.selectedY = 4900; },
  };
  class Settings { put_Text() {} put_MatchCase() {} put_WholeWords() {} }
  const win = {
    setTimeout, clearTimeout,
    requestAnimationFrame: (fn) => setTimeout(fn, 1),
    cancelAnimationFrame: clearTimeout,
    AscCommon: { CSearchSettings: Settings },
    document: { querySelector: (selector) => selector === "#label-zoom"
      ? { textContent: `缩放${value.zoom}%` } : { getBoundingClientRect: () => rect } },
  };
  return { value, api, context: { api, window: win } };
}

test("Office captures the actual viewport without requiring a selected entity or moving its cursor", () => {
  const f = fixture();
  const state = captureOfficeView(f.context);
  assert.equal(state.scrollY, 3600);
  assert.equal(state.scrollX, 40);
  assert.equal(state.zoom, 175);
  assert.equal(state.page, 1);
  assert.equal(state.anchor, undefined);
  assert.equal(f.value.y, 3600);
  assert.equal(f.value.x, 40);
  assert.equal(f.value.selectedY, 200);
});

test("Office reload restores page-relative reading position and a manually chosen zoom", async () => {
  const old = fixture();
  const state = captureOfficeView(old.context);
  const next = fixture({ y: 0, x: 0 }); next.value.zoom = 100;
  assert.equal(await restoreOfficeView(next.context, state), true);
  assert.equal(next.value.y, 3600);
  assert.equal(next.value.x, 40);
  assert.equal(next.value.zoom, 175);
  assert.deepEqual(next.value.selections, []);
});

test("a visible text anchor follows reflow while retaining its original viewport offset", async () => {
  const old = fixture({ y: 3600, selectedY: 3750, selectedText: "chosen" });
  const state = captureOfficeView(old.context, { anchor: { text: "chosen", occurrence: 0 } });
  assert.equal(state.anchor.offsetY, 150);
  const next = fixture({ y: 0, selectedText: "chosen" });
  next.value.documentHeight = 7000;
  assert.equal(await restoreOfficeView(next.context, state), true);
  assert.equal(next.value.selectedY - next.value.y, 150);
  assert.deepEqual(next.value.selections, [1]);
  assert.equal(next.value.callbacks.size, 0);
});

test("removed tokens fall back to reading position instead of selecting the first remaining result", async () => {
  const old = fixture({ y: 3600, selectedY: 3750, selectedText: "removed-token" });
  const state = captureOfficeView(old.context, { anchor: { text: "removed-token", occurrence: 0 } });
  const next = fixture({ y: 0, count: 0 });
  next.value.documentHeight = 7000;
  assert.equal(await restoreOfficeView(next.context, state), true);
  assert.equal(next.value.y, 4200);
  assert.deepEqual(next.value.selections, []);
});

test("highlight-only refresh keeps exact viewport without replaying an old occurrence", async () => {
  const old = fixture({ y: 3600, selectedY: 3750, selectedText: "chosen" });
  const state = captureOfficeView(old.context, { anchor: { text: "chosen", occurrence: 0 } });
  const next = fixture({ y: 0, selectedText: "chosen" });
  await restoreOfficeView(next.context, state);
  assert.equal(next.value.y, 3600);
  assert.deepEqual(next.value.selections, []);
});

test("view anchor uses the surviving selection's updated occurrence and excludes removed selection", () => {
  const old = fixture({ y: 3600, selectedY: 3750, selectedText: "chosen" });
  const anchor = { id: "current", text: "chosen", occurrence: 2 };
  const nextAnchor = { id: "current", text: "chosen", occurrence: 1 };
  assert.equal(captureOfficeView(old.context, { anchor, nextAnchor }).anchor.occurrence, 1);
  assert.equal(captureOfficeView(old.context, { anchor, nextAnchor: null }).anchor, undefined);
  assert.equal(captureOfficeView(old.context, { anchor, nextAnchor: { ...nextAnchor, id: "other" } }).anchor, undefined);
});

test("aborted or superseded reloads cannot apply a late saved scroll", async () => {
  const f = fixture({ y: 0 });
  const controller = new AbortController();
  const restoring = restoreOfficeView(f.context, { zoom: 150, scrollY: 4000 }, { signal: controller.signal });
  controller.abort();
  assert.equal(await restoring, false);
  assert.equal(f.value.y, 0);
});

test("missing optional bounds still preserve the visible page on older SDKs", async () => {
  const old = fixture();
  old.api.asc_GetSelectionBounds = () => null;
  const state = captureOfficeView(old.context);
  const next = fixture({ y: 0 });
  next.api.goToPage = (page) => { next.value.y = page * 2000; };
  assert.equal(await restoreOfficeView(next.context, state), true);
  assert.equal(next.value.y, 2000);
});

function delayedLayout() {
  const win = new EventTarget();
  win.queueMicrotask = queueMicrotask;
  const callbacks = new Map();
  const api = {
    asc_registerCallback: (name, cb) => callbacks.set(name, cb),
    asc_unregisterCallback: (name, cb) => { if (callbacks.get(name) === cb) callbacks.delete(name); },
  };
  const views = [], navigations = [];
  const cached = { page: 2, scrollY: 2978, anchor: { text: "obsolete" } };
  let visible = cached;
  const guard = watchWordLayout({api, window: win}, {
    capture: () => visible,
    navigate: (target, signal) => navigations.push({target,signal}),
    restore: async (_, view, {signal, viewportOnly}) => views.push({view,signal,viewportOnly}),
  });
  return {win, views, navigations, guard, cached, callbacks, setVisible: view => { visible = view; }, ready: () => callbacks.get("asc_onDocumentContentReady")?.()};
}

test("a second Word ready has no implicit target, but restores an explicitly chosen result", async () => {
  const {guard,ready,navigations,cached,callbacks} = delayedLayout();
  ready(); await Promise.resolve();
  assert.equal(navigations.length,0);
  const target = {id:"header",text:"{{机构_0001}}",occurrence:0};
  guard.rememberTarget(target);
  guard.focused({id:"header",found:true});
  ready(); await Promise.resolve();
  assert.equal(navigations.length,1);
  assert.deepEqual(navigations[0].target,target);
  assert.deepEqual(guard.captureForReload({page:0}),{...cached,anchor:undefined});
  guard.dispose();
  assert.ok(navigations[0].signal.aborted);
  assert.equal(callbacks.size,0);
});

test("input cancels queued replay and the next layout preserves the user's actual viewport", async () => {
  for (const event of ["pointerdown", "keydown", "wheel", "touchstart"]) {
    const { guard, ready, navigations, views, cached, win, setVisible } = delayedLayout();
    guard.rememberView(cached);
    ready();
    win.dispatchEvent(new Event(event));
    await Promise.resolve();
    assert.equal(views.length, 0, event + " before queued restoration");
    guard.rememberView(cached);
    ready();
    await Promise.resolve();
    assert.equal(views.length, 1);
    win.dispatchEvent(new Event(event));
    assert.ok(views[0].signal.aborted);

    const userPage = { page: 3, scrollY: 5810, zoom: 145 };
    setVisible(userPage);
    assert.deepEqual(guard.captureForReload(userPage), userPage);
    ready();
    // Simulate the SDK resetting to its cursor after the callback returns.
    setVisible({ page: 0, scrollY: 0 });
    await Promise.resolve();
    assert.equal(views.length, 2);
    assert.equal(views[1].view, userPage);
    assert.equal(views[1].viewportOnly, true);
    assert.equal(navigations.length, 0);

    guard.rememberTarget({ id: "stale", text: "stale" });
    ready();
    guard.dispose();
    await Promise.resolve();
    assert.equal(navigations.length, 0);
  }
});

test("a new result replaces queued restoration and two late ready events coalesce", async () => {
  const {guard,ready,navigations,views,cached}=delayedLayout();
  guard.rememberView(cached);ready();
  guard.rememberTarget({id:"new",text:"new"});ready();ready();
  await Promise.resolve();
  assert.equal(views.length,0);
  assert.equal(navigations.length,1);
  assert.equal(navigations[0].target.id,"new");
  guard.dispose();
});
