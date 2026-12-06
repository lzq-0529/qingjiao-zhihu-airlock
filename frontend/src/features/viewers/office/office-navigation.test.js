import test from "node:test";
import assert from "node:assert/strict";
import { officeNavigationTarget } from "./office-navigation-target.js";
import { centerOfficeSelection, createOfficeNavigation } from "../../../../public/onlyoffice-preview/office-navigation.js";
import { getOfficeEditorContext } from "../../../../public/onlyoffice-preview/office-context.js";

function item(id, start, original = "北京公司", token = "{{机构_0001}}") {
  return { id, start, end: start + [...original].length, original_text: original, redacted_text: token };
}

test("Office navigation follows original, placeholder and restored text and repeated occurrences", () => {
  const items = [item("first", 0), item("second", 10), item("third", 20)];
  assert.deepEqual(officeNavigationTarget({ items, selectedId: "second", mode: "source", text: "北京公司；未标注北京公司；北京公司" }),
    { id: "second", text: "北京公司", occurrence: 1 });
  assert.deepEqual(officeNavigationTarget({ items, selectedId: "third", mode: "redacted", text: "{{机构_0001}}\n{{机构_0001}}\n{{机构_0001}}" }),
    { id: "third", text: "{{机构_0001}}", occurrence: 2 });
  assert.deepEqual(officeNavigationTarget({ items, selectedId: "second", mode: "restored", text: "北京公司\n北京公司\n北京公司" }),
    { id: "second", text: "北京公司", occurrence: 1 });
});

test("source occurrence includes earlier unmarked matches and Unicode code-point offsets", () => {
  const text = "😀北京公司，北京公司，北京公司";
  const items = [item("first-marked", 6), item("second-marked", 11)];
  assert.deepEqual(officeNavigationTarget({ items, selectedId: "second-marked", mode: "source", text }),
    { id: "second-marked", text: "北京公司", occurrence: 2 });
  assert.equal(officeNavigationTarget({ items, selectedId: "missing", text }), null);
});

function sdkFixture({ packs = [[10, 20, 30]], asynchronous = false, initialCount = 3 } = {}) {
  const callbacks = new Map();
  const selections = [];
  const searches = [];
  let resolveCompleted;
  const completed = new Promise((resolve) => { resolveCompleted = resolve; });
  const emit = (name, value) => [...(callbacks.get(name) || [])].forEach((callback) => callback(value));
  class Settings {
    put_Text(value) { this.text = value; }
    put_MatchCase(value) { this.matchCase = value; }
    put_WholeWords(value) { this.wholeWords = value; }
  }
  const api = {
    asc_registerCallback(name, callback) {
      if (!callbacks.has(name)) callbacks.set(name, new Set());
      callbacks.get(name).add(callback);
    },
    asc_unregisterCallback(name, callback) { callbacks.get(name)?.delete(callback); },
    asc_findText(settings) {
      // The real SDK closes any preceding query while starting a new one.
      emit("asc_onEndTextAroundSearch");
      searches.push(settings);
      return initialCount;
    },
    asc_StartTextAroundSearch() {
      const send = () => {
        packs.forEach((pack) => emit("asc_onGetTextAroundSearchPack", pack.map((id) => [id, ["", "text", ""]])));
        emit("asc_onEndTextAroundSearch");
        resolveCompleted();
      };
      if (asynchronous) setTimeout(send, 5);
      else send();
    },
    asc_SelectSearchElement(id) { selections.push(id); },
  };
  return { context: { api, window: { AscCommon: { CSearchSettings: Settings } } }, selections, searches, callbacks, emit, completed };
}

test("SDK navigation selects the requested document occurrence independent of current cursor and works twice", () => {
  const fixture = sdkFixture({ packs: [[10], [20, 30]] });
  const results = [];
  const navigation = createOfficeNavigation({ getContext: () => fixture.context, onResult: (result) => results.push(result) });
  navigation.navigate({ id: "third", text: "北京公司", occurrence: 2 });
  navigation.navigate({ id: "first", text: "{{机构_0001}}", occurrence: 0 });
  assert.deepEqual(fixture.selections, [30, 10]);
  assert.equal(results.every((result) => result.found), true);
  assert.deepEqual(fixture.searches.map((settings) => settings.text), ["北京公司", "{{机构_0001}}"]);
  assert.equal([...fixture.callbacks.values()].every((callbacks) => callbacks.size === 0), true);
  navigation.dispose();
});

test("navigation waits for SDK readiness and retains only the latest queued request", { timeout: 5000 }, async () => {
  const fixture = sdkFixture({ asynchronous: true });
  let context = null;
  let resolveResult;
  const result = new Promise((resolve) => { resolveResult = resolve; });
  const navigation = createOfficeNavigation({ getContext: () => context, onResult: resolveResult, retryMs: 2, timeoutMs: 2000 });
  navigation.navigate({ id: "old", text: "old", occurrence: 0 });
  navigation.navigate({ id: "new", text: "new", occurrence: 2 });
  context = fixture.context;
  assert.equal((await result).found, true);
  assert.deepEqual(fixture.selections, [30]);
  assert.equal(fixture.searches[0].text, "new");
  navigation.dispose();
});

test("disposing an asynchronous search prevents late selection and unregisters callbacks", { timeout: 5000 }, async () => {
  const fixture = sdkFixture({ asynchronous: true });
  const navigation = createOfficeNavigation({ getContext: () => fixture.context });
  navigation.navigate({ id: "late", text: "late", occurrence: 1 });
  navigation.dispose();
  await fixture.completed;
  assert.deepEqual(fixture.selections, []);
  assert.equal([...fixture.callbacks.values()].every((callbacks) => callbacks.size === 0), true);
});

test("a missing occurrence does not falsely jump to the first match", () => {
  const fixture = sdkFixture();
  const results = [];
  const navigation = createOfficeNavigation({ getContext: () => fixture.context, onResult: (result) => results.push(result) });
  navigation.navigate({ id: "missing", text: "北京公司", occurrence: 4 });
  assert.deepEqual(fixture.selections, []);
  assert.equal(results[0].reason, "not-found");
  navigation.dispose();
});

test("cancelling an in-flight search leaves the next explicit Word navigation available", async () => {
  const fixture = sdkFixture({ asynchronous: true });
  const results = [];
  const navigation = createOfficeNavigation({ getContext: () => fixture.context, onResult: result => results.push(result) });
  navigation.navigate({ id: "old", text: "北京公司", occurrence: 0 });
  navigation.cancel();
  await fixture.completed;
  assert.deepEqual(fixture.selections, []);
  assert.deepEqual(results, []);
  assert.ok([...fixture.callbacks.values()].every(callbacks => callbacks.size === 0));
  navigation.navigate({ id: "next", text: "北京公司", occurrence: 1 });
  fixture.emit("asc_onGetTextAroundSearchPack", [[10], [20]]);
  assert.deepEqual(fixture.selections, [20]);
  assert.deepEqual(results.map(result => result.id), ["next"]);
  navigation.dispose();
});

test("reselecting a hit brings its page back into view after manual scrolling", () => {
  const fixture = sdkFixture();
  const pages = [];
  fixture.context.api.getCurrentPage = () => 0;
  fixture.context.api.GetCurrentVisiblePage = () => 2;
  fixture.context.api.goToPage = (page) => pages.push(page);
  const navigation = createOfficeNavigation({ getContext: () => fixture.context });
  navigation.navigate({ id: "first", text: "北京公司", occurrence: 0 });
  assert.deepEqual(pages, [0]);
  assert.deepEqual(fixture.selections, [10, 10]);
  navigation.dispose();
});

test("Office selection centers by its actual viewport bounds without losing the selected range", () => {
  let scroll = 1800;
  const moves = [];
  const api = {
    ViewScrollToY(value) { scroll = value; moves.push(value); },
    asc_GetSelectionBounds() { return [[100, 2750 - scroll], [100, 2770 - scroll], [200, 2750 - scroll], [200, 2770 - scroll]]; },
  };
  const editorWindow = { document: { querySelector: () => ({ getBoundingClientRect: () => ({ top: 20, height: 960 }) }) } };
  assert.equal(centerOfficeSelection(api, editorWindow), true);
  assert.deepEqual(moves, [0, 2260]);
  const bounds = api.asc_GetSelectionBounds();
  assert.equal((bounds[0][1] + bounds[1][1]) / 2, 500);
});

test("result navigation wins over queued wheel layout and cancels an older pending result", () => {
  const fixture = sdkFixture();
  const frames = new Map();
  let nextFrame = 0;
  let scroll = 0;
  let resetCount = 0;
  const results = [];
  Object.assign(fixture.context.window, {
    document: { querySelector: () => ({ getBoundingClientRect: () => ({ top: 0, height: 1000 }) }) },
    requestAnimationFrame(callback) { frames.set(++nextFrame, callback); return nextFrame; },
    cancelAnimationFrame(id) { frames.delete(id); },
  });
  Object.assign(fixture.context.api, {
    ViewScrollToY(value) { scroll = value; },
    asc_GetSelectionBounds() { return [[100, 2800 - scroll], [100, 2820 - scroll]]; },
    asc_endFindText() { resetCount += 1; },
  });
  const flushFrame = () => {
    const current = [...frames.values()];
    frames.clear();
    current.forEach((callback) => callback());
  };
  const navigation = createOfficeNavigation({ getContext: () => fixture.context, onResult: (result) => results.push(result) });
  navigation.navigate({ id: "old", text: "北京公司", occurrence: 0 });
  navigation.navigate({ id: "current", text: "北京公司", occurrence: 1 });
  assert.equal(frames.size, 1);
  assert.equal(resetCount, 2);
  scroll = 1300; // A wheel/zoom layout queued before the result click finishes.
  flushFrame();
  assert.deepEqual(results, []);
  flushFrame();
  assert.equal(scroll, 2310);
  assert.deepEqual(results.map((result) => result.id), ["current"]);
  navigation.navigate({ id: "cancelled", text: "北京公司", occurrence: 0 });
  navigation.cancel();
  scroll = 1750;
  flushFrame();
  assert.equal(scroll, 1750);
  assert.deepEqual(results.map((result) => result.id), ["current"]);
  navigation.dispose();
  assert.equal(frames.size, 0);
});

test("editor lookup finds the actual nested SDK and ignores inaccessible frames", () => {
  const fixture = sdkFixture();
  const blocked = { get contentWindow() { throw new Error("cross origin"); } };
  const inner = { contentWindow: { DE: { getController: () => ({ api: fixture.context.api }) } } };
  const outer = { contentWindow: { document: { querySelectorAll: () => [inner] } } };
  const context = getOfficeEditorContext({ querySelectorAll: () => [blocked, outer] });
  assert.equal(context.api, fixture.context.api);
  assert.equal(context.window, inner.contentWindow);
});
