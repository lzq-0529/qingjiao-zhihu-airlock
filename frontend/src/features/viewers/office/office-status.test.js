import test from "node:test";
import assert from "node:assert/strict";
import {
  attachOfficeStatus,
  mergeOfficeStatistics,
  officeStatisticsText,
} from "../../../../public/onlyoffice-preview/office-status.js";

function statistics(words, characters, charactersWithSpaces) {
  return {
    get_WordsCount: () => words,
    get_SymbolsCount: () => characters,
    get_SymbolsWSCount: () => charactersWithSpaces,
  };
}

function editorFixture({ ready = true } = {}) {
  const callbacks = new Map();
  const intervals = new Map();
  let timerId = 0;
  const pages = { current: 1, count: 3, set(values) { Object.assign(this, values); } };
  const button = {
    caption: "字数统计",
    setCaption(value) { this.caption = value; },
    updateHint(value) { this.hint = value; },
  };
  const api = {
    requests: 0,
    getCountPages: () => 3,
    getCurrentPage: () => 0,
    asc_registerCallback(name, callback) { callbacks.set(name, callback); },
    asc_unregisterCallback(name, callback) {
      if (callbacks.get(name) === callback) callbacks.delete(name);
    },
    startGetDocInfo() { this.requests += 1; },
  };
  const editorWindow = {
    Asc: { editor: api },
    document: { querySelectorAll: () => [] },
    DE: { getController: () => ({ getView: () => ({ pages, btnDocInfo: button }) }) },
  };
  const ownerWindow = {
    queueMicrotask,
    setInterval(callback) { intervals.set(++timerId, callback); return timerId; },
    clearInterval(id) { intervals.delete(id); },
  };
  const frames = ready ? [{ contentWindow: editorWindow }] : [];
  const host = {
    ownerDocument: { defaultView: ownerWindow },
    querySelectorAll: () => frames,
  };
  return {
    host, api, callbacks, intervals, pages, button, editorWindow, frames,
    emit(name, ...args) { callbacks.get(name)?.(...args); },
    tick() { for (const callback of intervals.values()) callback(); },
  };
}

test("Word character counts accept partial callbacks in either order, including a real zero", () => {
  const chars = mergeOfficeStatistics({}, statistics(-1, 336, 354));
  assert.deepEqual(officeStatisticsText(chars), {
    caption: "字符数（不计空格） 336",
    hint: "字符数（不计空格）：336；字符数（计空格）：354",
  });
  const complete = mergeOfficeStatistics(chars, statistics(44, -1, Number.NaN));
  assert.deepEqual(officeStatisticsText(complete), {
    caption: "字符数（不计空格） 336",
    hint: "字符数（不计空格）：336；字符数（计空格）：354；单词：44",
  });
  const words = mergeOfficeStatistics({}, statistics(1, undefined, 8));
  assert.equal(officeStatisticsText(words).caption, "字符数（不计空格） —");
  assert.equal(officeStatisticsText(mergeOfficeStatistics(words, statistics(-1, 0, 8))).caption, "字符数（不计空格） 0");
  for (const invalid of [-1, NaN, Infinity, "0", null, 3.5]) {
    assert.deepEqual(mergeOfficeStatistics(complete, statistics(invalid, invalid, invalid)), complete);
    assert.equal(officeStatisticsText({ characters: invalid }).caption, "字符数（不计空格） —");
  }
});

test("Word status follows the visible page instead of the cursor page", async () => {
  const fixture = editorFixture();
  const cleanup = attachOfficeStatus({ host: fixture.host, documentType: "word" });
  fixture.emit("asc_onCurrentVisiblePage", 2);
  assert.equal(fixture.pages.current, 3);
  // The SDK can emit a cursor-page update after a viewport update.
  fixture.pages.current = 1;
  fixture.emit("asc_onCurrentPage", 0);
  await Promise.resolve();
  assert.equal(fixture.pages.current, 3);
  assert.equal(fixture.pages.count, 3);
  fixture.emit("asc_onCurrentVisiblePage", -1);
  assert.equal(fixture.pages.current, 3);
  cleanup();
});

test("Word counts start without a menu click and display the SDK non-space character count", () => {
  const fixture = editorFixture();
  const cleanup = attachOfficeStatus({ host: fixture.host, documentType: "word" });
  assert.equal(fixture.api.requests, 1);
  fixture.emit("asc_onDocInfo", statistics(42, -1, 161));
  assert.equal(fixture.button.caption, "字符数（不计空格） —");
  fixture.emit("asc_onDocInfo", statistics(-1, 140, -1));
  assert.equal(fixture.button.caption, "字符数（不计空格） 140");
  assert.match(fixture.button.hint, /不计空格）：140/);
  assert.match(fixture.button.hint, /计空格）：161/);
  fixture.tick();
  assert.equal(fixture.api.requests, 1);
  cleanup();
  assert.equal(fixture.callbacks.size, 0);
  assert.equal(fixture.intervals.size, 0);
});

test("Custom read-only embeds read the visible page even without reader-only page events", async () => {
  const fixture = editorFixture();
  let visiblePage = 0;
  fixture.api.GetCurrentVisiblePage = () => visiblePage;
  fixture.api.asc_SetDocumentPlaceChangedEnabled = (enabled) => {
    fixture.api.placeChangesEnabled = enabled;
  };
  const cleanup = attachOfficeStatus({ host: fixture.host, documentType: "word" });
  assert.equal(fixture.api.placeChangesEnabled, true);
  visiblePage = 2;
  fixture.emit("asc_onDocumentPlaceChanged");
  assert.equal(fixture.pages.current, 3);
  fixture.emit("asc_onCurrentPage", 0);
  await Promise.resolve();
  assert.equal(fixture.pages.current, 3);
  cleanup();
  assert.equal(fixture.callbacks.size, 0);
});

test("Word bridge waits for a slow iframe and stops waiting after disposal", () => {
  const fixture = editorFixture({ ready: false });
  const cleanup = attachOfficeStatus({ host: fixture.host, documentType: "word" });
  assert.equal(fixture.callbacks.size, 0);
  fixture.frames.push({ contentWindow: fixture.editorWindow });
  fixture.tick();
  assert.equal(fixture.api.requests, 1);
  assert.ok(fixture.callbacks.has("asc_onCurrentVisiblePage"));
  cleanup();
  const neverReady = editorFixture({ ready: false });
  attachOfficeStatus({ host: neverReady.host, documentType: "word" })();
  neverReady.frames.push({ contentWindow: neverReady.editorWindow });
  neverReady.tick();
  assert.equal(neverReady.api.requests, 0);
});

test("Word status bridge leaves spreadsheet and slide viewers alone", () => {
  const fixture = editorFixture();
  attachOfficeStatus({ host: fixture.host, documentType: "cell" })();
  assert.equal(fixture.api.requests, 0);
  assert.equal(fixture.callbacks.size, 0);
  assert.equal(fixture.intervals.size, 0);
});
