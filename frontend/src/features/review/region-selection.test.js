import test from "node:test";
import assert from "node:assert/strict";
import {
  autoApplySealDetections,
  confirmAllPdfRegions,
  filterRegionsForResults,
  mapForEntitySelection,
  mapForPdfModeSelection,
  mapForSealSelection,
  setRegionRedaction,
} from "./region-selection.js";

test("removing an entity type filters the current map without recognition", () => {
  const map = {
    review_revision: 2,
    items: [
      { id: "org", entity_type: "ORGANIZATION" },
      { id: "phone", entity_type: "PHONE" },
    ],
    exclusions: [
      { id: "excluded-org", entity_type: "ORGANIZATION" },
    ],
    locked_types: ["ORGANIZATION", "PHONE"],
    regions: [],
  };

  const result = mapForEntitySelection(map, ["PHONE"], [], true);

  assert.deepEqual(result.items.map((item) => item.id), ["phone"]);
  assert.deepEqual(result.exclusions, []);
  assert.deepEqual(result.locked_types, ["PHONE"]);
  assert.equal(result.statistics.total, 1);
  assert.equal(result.statistics.PHONE, 1);
  assert.equal(result.statistics.ORGANIZATION, undefined);
  assert.equal(result.review_revision, 3);
});

test("switching a subtype off drops only that subtype of the type", () => {
  const map = {
    review_revision: 1,
    items: [
      { id: "price", entity_type: "MONEY", subtype: "MONEY.unit_price" },
      { id: "amount", entity_type: "MONEY", subtype: "MONEY.amount" },
      { id: "legacy", entity_type: "MONEY" },
    ],
    exclusions: [],
    regions: [],
  };

  const result = mapForEntitySelection(map, ["MONEY", "-MONEY.unit_price"], [], true);

  assert.deepEqual(result.items.map((item) => item.id), ["amount", "legacy"]);
  assert.equal(result.statistics.MONEY, 2);
});

test("disabling seal recognition removes automatic candidates but keeps manual boxes", () => {
  const map = {
    review_revision: 3,
    statistics: { total: 2, region_total: 3 },
    regions: [
      { id: "auto", entity_type: "SEAL", source: "seal-color-candidate", recognized_text: "圆形公章" },
      { id: "sig", entity_type: "SEAL", source: "seal-signature-candidate", recognized_text: "手写签名" },
      { id: "manual", entity_type: "SEAL", source: "manual-region" },
    ],
  };

  const withoutSeals = mapForSealSelection(map, false, true);
  assert.deepEqual(withoutSeals.regions.map((region) => region.id), ["sig", "manual"]);
  assert.equal(withoutSeals.review_revision, 4);
  assert.equal(withoutSeals.statistics.region_total, 2);

  const withoutSignatures = mapForSealSelection(map, true, false);
  assert.deepEqual(withoutSignatures.regions.map((region) => region.id), ["auto", "manual"]);
  assert.equal(withoutSignatures.statistics.region_total, 2);
});

test("enabling seal recognition keeps the reviewed mapping unchanged", () => {
  const map = {
    review_revision: 2,
    regions: [{ id: "auto", entity_type: "SEAL", source: "seal-color-candidate" }],
  };
  assert.equal(mapForSealSelection(map, true), map);
});

test("automatic seal detections are immediately applied", () => {
  const regions = [
    {
      id: "auto",
      entity_type: "SEAL",
      source: "seal-color-candidate",
      confirmed: false,
    },
    {
      id: "manual",
      entity_type: "SEAL",
      source: "manual-region",
      confirmed: false,
    },
  ];

  const result = autoApplySealDetections(regions);

  assert.equal(result[0].confirmed, true);
  assert.equal(result[0].action, "black_box");
  assert.equal(result[1], regions[1]);
});

test("a user-cancelled seal stays visible without being auto-applied again", () => {
  const map = {
    review_revision: 3,
    redaction_mode: "black_box",
    regions: [
      {
        id: "auto",
        entity_type: "SEAL",
        source: "seal-color-candidate",
        confirmed: true,
      },
    ],
  };

  const cancelled = setRegionRedaction(map, "auto", false);
  const reapplied = mapForPdfModeSelection(cancelled, "black_box");

  assert.equal(cancelled.regions[0].confirmed, false);
  assert.equal(cancelled.regions[0].redaction_disabled, true);
  assert.equal(cancelled.review_revision, 4);
  assert.equal(reapplied.regions[0].confirmed, false);
});

test("confirming a cancelled seal applies it without overriding the document redaction mode", () => {
  const map = {
    review_revision: 4,
    redaction_mode: "placeholder",
    regions: [
      {
        id: "auto",
        entity_type: "SEAL",
        source: "seal-color-candidate",
        confirmed: false,
        redaction_disabled: true,
      },
    ],
  };

  const result = setRegionRedaction(map, "auto", true);

  assert.equal(result.regions[0].confirmed, true);
  assert.equal(result.regions[0].redaction_disabled, false);
  assert.equal(result.regions[0].action, "black_box");
  assert.equal(result.redaction_mode, "placeholder");
  assert.equal(result.review_revision, 5);
});

test("switching between placeholder, asterisk, and blackout keeps confirmed region states intact", () => {
  const map = {
    review_revision: 4,
    redaction_mode: "black_box",
    regions: [
      { id: "confirmed", confirmed: true },
      { id: "candidate", confirmed: false },
    ],
  };

  const result = mapForPdfModeSelection(map, "placeholder");

  assert.equal(result.redaction_mode, "placeholder");
  assert.equal(result.review_revision, 5);
  assert.deepEqual(
    result.regions.map((region) => region.confirmed),
    [true, false]
  );
  assert.equal(map.regions[0].confirmed, true);
});

test("blackout mode reapplies automatic seals and preserves manual review", () => {
  const map = {
    review_revision: 1,
    regions: [
      {
        id: "automatic",
        entity_type: "SEAL",
        source: "seal-color-candidate",
        confirmed: false,
      },
      {
        id: "manual",
        entity_type: "SEAL",
        source: "manual-region",
        confirmed: false,
      },
    ],
  };

  const result = mapForPdfModeSelection(map, "black_box");

  assert.equal(result.redaction_mode, "black_box");
  assert.deepEqual(
    result.regions.map((region) => region.confirmed),
    [true, false]
  );
});

test("confirming all PDF regions marks regions confirmed while preserving document redaction mode", () => {
  const map = {
    review_revision: 2,
    redaction_mode: "placeholder",
    regions: [
      { id: "first", confirmed: false },
      { id: "second", confirmed: true },
    ],
  };

  const result = confirmAllPdfRegions(map);

  assert.equal(result.redaction_mode, "placeholder");
  assert.equal(result.review_revision, 3);
  assert.deepEqual(
    result.regions.map((region) => region.confirmed),
    [true, true]
  );
});

test("seal regions participate in result status, type, and text filters", () => {
  const regions = [
    {
      id: "candidate",
      entity_type: "SEAL",
      page: 2,
      source: "seal-color-candidate",
      confirmed: false,
    },
    {
      id: "manual",
      entity_type: "SEAL",
      page: 4,
      source: "manual-region",
      confirmed: true,
    },
  ];

  assert.deepEqual(
    filterRegionsForResults(regions, { statusFilter: "unconfirmed" }).map(
      (region) => region.id
    ),
    ["candidate"]
  );
  assert.deepEqual(
    filterRegionsForResults(regions, {
      typeFilter: "SEAL",
      searchText: "人工框选",
    }).map((region) => region.id),
    ["manual"]
  );
  assert.deepEqual(
    filterRegionsForResults(regions, { statusFilter: "hint" }),
    []
  );
});

test("region selection toolbar and preview marks share the same action contract as text fields", async () => {
  const { readFile } = await import("node:fs/promises");
  const { dirname, resolve } = await import("node:path");
  const { fileURLToPath } = await import("node:url");
  const dir = dirname(fileURLToPath(import.meta.url));
  const toolbarSrc = await readFile(resolve(dir, "./selection-toolbar.jsx"), "utf8");
  const resultListCss = await readFile(resolve(dir, "./result-list.css"), "utf8");
  const resultListSrc = await readFile(resolve(dir, "./result-list.jsx"), "utf8");
  const stylesSrc = await readFile(resolve(dir, "../../styles.css"), "utf8");
  const previewSrc = await readFile(resolve(dir, "../viewers/pdf/pdf-preview.jsx"), "utf8");
  const workbenchSrc = await readFile(resolve(dir, "../../pages/redact-workbench.jsx"), "utf8");

  assert.match(toolbarSrc, /tool\.count > 1 \? "全部脱敏" : "脱敏"/);
  assert.match(toolbarSrc, /`全部脱敏 \$\{tool\.count\} 处`/);
  assert.match(toolbarSrc, /仅脱敏此处/);
  assert.match(toolbarSrc, /仅取消此处/);
  assert.match(toolbarSrc, /`取消全部 \$\{tool\.count\} 处`/);
  assert.doesNotMatch(toolbarSrc, /脱敏全部/);
  assert.doesNotMatch(toolbarSrc, /查找相似图形/);
  assert.doesNotMatch(toolbarSrc, /涂黑此区域/);

  assert.match(resultListCss, /\.selection-toolbar\s*\{[\s\S]*?flex-direction:\s*column;/);
  assert.match(resultListCss, /\.selection-toolbar \.st-row[\s\S]*?height:\s*32px;[\s\S]*?white-space:\s*nowrap;/);

  assert.match(resultListSrc, /\[\.\.\.groupsByKey\.entries\(\)\]\.map\(\(\[key, sameGroup\]\)/);
  assert.doesNotMatch(stylesSrc, /\.region-result-row\s*\{\s*display:\s*grid/);

  assert.match(
    previewSrc,
    /if \(kind === "region"\) \{\s*onSelectRegion\?\.\(id, \{\s*scroll: false,\s*revealResult: true,\s*anchorRect: session\.anchorRect,/
  );
  assert.match(workbenchSrc, /function handleRegionDraft[\s\S]*?fetchSimilarRegionCandidates/);
  assert.match(workbenchSrc, /function selectRegion[\s\S]*?fetchSimilarRegionCandidates/);
});

