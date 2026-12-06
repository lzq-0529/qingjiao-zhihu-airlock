import assert from "node:assert/strict";
import test from "node:test";
import {
  DEFAULT_ENTITY_TYPES,
  ENTITY_LABELS,
  RETIRED_ENTITY_TYPES,
  WORKSPACES_STORAGE_KEY,
  WHITELIST_STORAGE_KEY,
  buildCatalogTypes,
  buildTypeOptions,
  cleanEntityTypes,
  cleanExtraRules,
  loadCachedWhitelist,
  loadCachedWorkspaces,
  saveCachedWhitelist,
  saveCachedWorkspaces,
  setActiveCacheUser,
  splitDictionaryValues,
  syncCatalogMetadata,
  syncCustomTypeLabels,
} from "./workbench-config.js";

test("cleanEntityTypes merges retired HONORIFIC into JOB_TITLE and strips retired types", () => {
  const cleaned = cleanEntityTypes(["PERSON", "HONORIFIC", "TAX_ID", "WECHAT", "PERSON", "  ORGANIZATION "]);
  assert.deepEqual(cleaned, ["PERSON", "JOB_TITLE", "ORGANIZATION"]);
});

test("cleanExtraRules removes retired rules and deduplicates", () => {
  const cleaned = cleanExtraRules(["email-std", "wechat", "qq", "email-std", " date-strict "]);
  assert.deepEqual(cleaned, ["email-std", "date-strict"]);
});

test("splitDictionaryValues splits newlines, English/Chinese commas and semicolons", () => {
  const items = splitDictionaryValues("张三，李四,王五；赵六;钱七\n孙八");
  assert.deepEqual(items, ["张三", "李四", "王五", "赵六", "钱七", "孙八"]);
});

test("buildCatalogTypes and buildTypeOptions dynamically merge backend catalog and custom types", () => {
  const backendCatalog = [
    { id: "PERSON", label: "人名", group: "proper_noun", hint: "姓名" },
    { id: "NEW_OFFICIAL_FIELD", label: "新官方字段", group: "number", hint: "后端新增字段" },
  ];
  syncCatalogMetadata({ types: backendCatalog });
  assert.equal(ENTITY_LABELS.NEW_OFFICIAL_FIELD, "新官方字段");

  const customTypes = [
    { id: "c1", code: "CUSTOM_SECRET_CODE", name: "内部项目代号", definition: "机密代号", enabled: true, category_id: "cat1" },
    { id: "c2", code: "CUSTOM_DISABLED", name: "已停用字段", definition: "停用", enabled: false },
  ];
  syncCustomTypeLabels(customTypes);
  assert.equal(ENTITY_LABELS.CUSTOM_SECRET_CODE, "内部项目代号");

  const types = buildCatalogTypes(backendCatalog, customTypes, [{ id: "cat1", name: "业务专有" }]);
  assert.equal(types.some((t) => t.id === "NEW_OFFICIAL_FIELD"), true);
  const customEntry = types.find((t) => t.id === "CUSTOM_SECRET_CODE");
  assert.ok(customEntry);
  assert.equal(customEntry.groupLabel, "业务专有");
  assert.equal(types.some((t) => t.id === "CUSTOM_DISABLED"), false);
  for (const retired of RETIRED_ENTITY_TYPES) {
    assert.equal(types.some((t) => t.id === retired), false);
  }

  const options = buildTypeOptions(backendCatalog, customTypes);
  const optionMap = new Map(options);
  assert.equal(optionMap.get("NEW_OFFICIAL_FIELD"), "新官方字段");
  assert.equal(optionMap.get("CUSTOM_SECRET_CODE"), "内部项目代号");
  assert.equal(optionMap.has("CUSTOM_DISABLED"), false);
  assert.equal(DEFAULT_ENTITY_TYPES.includes("PERSON"), true);
});

test("workspace and dictionary caches are strictly isolated per account userId", () => {
  const store = new Map();
  globalThis.window = {
    localStorage: {
      getItem: (key) => (store.has(key) ? store.get(key) : null),
      setItem: (key, val) => store.set(key, String(val)),
      removeItem: (key) => store.delete(key),
    },
  };

  // Seed legacy un-scoped keys to verify setActiveCacheUser purges them
  store.set(WORKSPACES_STORAGE_KEY, JSON.stringify({ items: [{ id: "legacy-doc", name: "legacy.pdf" }] }));
  store.set(WHITELIST_STORAGE_KEY, JSON.stringify([{ id: "w-legacy", value: "旧白名单" }]));

  setActiveCacheUser("user-admin");
  assert.equal(store.has(WORKSPACES_STORAGE_KEY), false);
  assert.equal(store.has(WHITELIST_STORAGE_KEY), false);

  saveCachedWorkspaces([{ id: "admin-doc-1", name: "admin报告.docx", kind: "redacted", status: "redacted" }], "admin-doc-1");
  saveCachedWhitelist([{ id: "w-admin", value: "管理员白名单" }]);

  assert.equal(loadCachedWorkspaces().items.length, 1);
  assert.equal(loadCachedWorkspaces().items[0].id, "admin-doc-1");
  assert.equal(loadCachedWhitelist().items[0].value, "管理员白名单");

  // Switch to another account (mlj): must NEVER see admin's cached workspaces or whitelist
  setActiveCacheUser("user-mlj");
  assert.deepEqual(loadCachedWorkspaces().items, []);
  assert.equal(loadCachedWorkspaces().hasCache, false);
  assert.equal(loadCachedWhitelist().loaded, false);
  assert.deepEqual(loadCachedWhitelist().items, []);

  saveCachedWorkspaces([{ id: "mlj-doc-1", name: "mlj数据.xlsx", kind: "source", status: "uploaded" }], "mlj-doc-1");
  assert.equal(loadCachedWorkspaces().items.length, 1);
  assert.equal(loadCachedWorkspaces().items[0].id, "mlj-doc-1");

  // Switch back to admin: sees only admin's own cached workspace, never mlj's
  setActiveCacheUser("user-admin");
  assert.equal(loadCachedWorkspaces().items.length, 1);
  assert.equal(loadCachedWorkspaces().items[0].id, "admin-doc-1");

  // Sign out: no user active -> empty cache
  setActiveCacheUser("");
  assert.deepEqual(loadCachedWorkspaces().items, []);
});
