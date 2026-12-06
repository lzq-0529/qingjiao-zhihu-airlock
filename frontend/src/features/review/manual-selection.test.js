import test from "node:test";
import assert from "node:assert/strict";
import {
  buildManualItems,
  cellPickKey,
  collectManualRanges,
  guessManualType,
  hasValidSelectionBoundary,
  locatePickedTextInSource,
  locateTableVectorRanges,
  occurrenceRanges,
  rangesFromPickedCells,
  recommendManualTypes,
  redactedRangeToSource,
  rangesFromTextarea,
  togglePickedCell,
  togglePickedCellsBatch,
} from "./manual-selection.js";

test("ordinary Excel cell clicks replace the previous pick and keep a repeated pick selected", () => {
  const first = { start: 10, end: 14 };
  const second = { start: 20, end: 24 };
  const once = togglePickedCell([], first);
  assert.deepEqual(once.map(cellPickKey), ["10:14"]);
  const twice = togglePickedCell(once, second);
  assert.deepEqual(twice.map(cellPickKey), ["20:24"]);
  assert.deepEqual(togglePickedCell(twice, second).map(cellPickKey), ["20:24"]);
});

for (const modifier of ["ctrlKey", "metaKey"]) {
  test(`${modifier} toggles independent Excel cells without replacing other picks`, () => {
    const first = { start: 10, end: 14 };
    const second = { start: 20, end: 24 };
    const options = { [modifier]: true };
    const once = togglePickedCell([], first);
    const twice = togglePickedCell(once, second, options);
    assert.deepEqual(twice.map(cellPickKey), ["10:14", "20:24"]);
    const remaining = togglePickedCell(twice, first, options);
    assert.deepEqual(remaining.map(cellPickKey), ["20:24"]);
    assert.deepEqual(togglePickedCell(remaining, second, options), []);
  });
}

test("ordinary Excel batch clicks replace previous picks and keep the same row or column selected", () => {
  const outside = { start: 1, end: 4 };
  const batch = [{ start: 10, end: 14 }, { start: 20, end: 24 }];
  const selected = togglePickedCellsBatch([outside], batch);
  assert.deepEqual(selected.map(cellPickKey), ["10:14", "20:24"]);
  assert.deepEqual(togglePickedCellsBatch(selected, batch).map(cellPickKey), ["10:14", "20:24"]);
  assert.deepEqual(togglePickedCell(selected, outside).map(cellPickKey), ["1:4"]);
});

for (const modifier of ["ctrlKey", "metaKey"]) {
  test(`${modifier} adds a partial row or column then removes only that batch`, () => {
    const outside = { start: 1, end: 4 };
    const batch = [{ start: 10, end: 14 }, { start: 20, end: 24 }];
    const options = { [modifier]: true };
    const selected = togglePickedCellsBatch([outside, batch[0]], batch, options);
    assert.deepEqual(selected.map(cellPickKey), ["1:4", "10:14", "20:24"]);
    assert.deepEqual(togglePickedCellsBatch(selected, batch, options).map(cellPickKey), ["1:4"]);
  });
}

test("a new ordinary row or column replaces an earlier batch instead of accumulating both", () => {
  const first = [{ start: 10, end: 14 }, { start: 20, end: 24 }];
  const second = [{ start: 30, end: 34 }, { start: 40, end: 44 }];
  assert.deepEqual(togglePickedCellsBatch(togglePickedCellsBatch([], first), second).map(cellPickKey), ["30:34", "40:44"]);
});

test("picked cells become manual ranges", () => {
  const text = "姓名\t张三\t电话";
  const ranges = rangesFromPickedCells(text, [{ start: 3, end: 5 }]);
  assert.deepEqual(ranges, [{ start: 3, end: 5, originalText: "张三" }]);
});

test("textarea selection still wins over excel picks", () => {
  const sourceText = "张三住在武汉";
  const ranges = collectManualRanges({
    textarea: { selectionStart: 0, selectionEnd: 2 },
    sourceText,
    pickedCells: [{ start: 4, end: 6 }],
  });
  assert.deepEqual(ranges, [{ start: 0, end: 2, originalText: "张三" }]);
});

test("empty textarea falls back to picked excel cells", () => {
  const sourceText = "张三住在武汉";
  const ranges = collectManualRanges({
    textarea: { selectionStart: 1, selectionEnd: 1 },
    sourceText,
    pickedCells: [{ start: 4, end: 6 }],
  });
  assert.deepEqual(ranges, [{ start: 4, end: 6, originalText: "武汉" }]);
});

test("occurrenceRanges finds every uncovered occurrence in code points", () => {
  const text = "😀王五来了，王五走了，王五";
  const covered = [{ start: 6, end: 8 }];
  assert.deepEqual(occurrenceRanges(text, "王五", covered), [
    { start: 1, end: 3, originalText: "王五" },
    { start: 11, end: 13, originalText: "王五" },
  ]);
  assert.deepEqual(occurrenceRanges(text, "  "), []);
  assert.equal(occurrenceRanges("aaaa", "a", [], 2).length, 2);
});

test("a selection in the redacted text maps back to the source between placeholders", () => {
  const source = "张三委托王五处理，王五同意";
  const items = [{ start: 0, end: 2, original_text: "张三", redacted_text: "{{人名_0001}}" }];
  const redacted = "{{人名_0001}}委托王五处理，王五同意";
  const at = Array.from(redacted).indexOf("王");
  assert.deepEqual(
    redactedRangeToSource(source, items, { start: at, end: at + 2, originalText: "王五" }),
    { start: 4, end: 6, originalText: "王五" }
  );
  const last = Array.from(redacted).lastIndexOf("王");
  assert.deepEqual(
    redactedRangeToSource(source, items, { start: last, end: last + 2, originalText: "王五" }),
    { start: 9, end: 11, originalText: "王五" }
  );
  assert.equal(redactedRangeToSource(source, items, { start: 0, end: 4, originalText: "{{人名" }), null);
  assert.equal(redactedRangeToSource(source, items, { start: at, end: at + 2, originalText: "错字" }), null);
});

test("guessManualType reads the shape of the selection and falls back to the last type", () => {
  assert.equal(guessManualType("13987654321"), "PHONE");
  assert.equal(guessManualType("lisi@example.com"), "EMAIL");
  assert.equal(guessManualType("110105199003078887"), "ID_CARD");
  assert.equal(guessManualType("上海星河科技有限公司"), "ORGANIZATION");
  assert.equal(guessManualType("2,000.50元"), "MONEY");
  assert.equal(guessManualType("￥3,500"), "MONEY");
  assert.equal(guessManualType("2026年10月13日"), "DATE");
  assert.equal(guessManualType("2026-10-13"), "DATE");
  assert.equal(guessManualType("2026", "PERSON"), "PERSON");
  assert.equal(guessManualType("王五", "LOCATION"), "LOCATION");
});

test("collapsed textarea selection is ignored", () => {
  assert.deepEqual(rangesFromTextarea({ selectionStart: 2, selectionEnd: 2 }, "abcdef"), []);
});

test("buildManualItems skips punctuation-only picks like a lone colon", () => {
  const added = buildManualItems(
    [
      { start: 2, end: 3, originalText: "：" },
      { start: 4, end: 6, originalText: "李四" },
    ],
    "PERSON",
    "人名",
    []
  );
  assert.equal(added.length, 1);
  assert.equal(added[0].original_text, "李四");
});

test("buildManualItems uses brace placeholders, numbers and skips duplicates", () => {
  const existing = [
    {
      start: 0,
      end: 2,
      original_text: "张三",
      entity_type: "PERSON",
    },
  ];
  const added = buildManualItems(
    [
      { start: 0, end: 2, originalText: "张三" },
      { start: 4, end: 6, originalText: "李四" },
    ],
    "PERSON",
    "人名",
    existing
  );
  assert.equal(added.length, 1);
  assert.equal(added[0].original_text, "李四");
  assert.equal(added[0].redacted_text, "{{人名_0002}}");
  assert.equal(added[0].source, "manual");
  assert.equal(added[0].confirmed, true);
});

test('manual numbering cannot reuse a token after a sparse map deletion', () => {
 const existing=[{start:0,end:2,original_text:'张三',entity_type:'PERSON',redacted_text:'【人名2】'}];
 const added=buildManualItems([{start:3,end:5,originalText:'李四'}],'PERSON','人名',existing);
 assert.notEqual(added[0].redacted_text,'【人名2】');
});

test("manual items stay on double braces even if a legacy style is supplied", () => {
  const added = buildManualItems(
    [{ start: 0, end: 2, originalText: "李四" }],
    "PERSON",
    "人名",
    [],
    "legacy"
  );
  assert.equal(added[0].redacted_text, "{{人名_0001}}");
});

test("buildManualItems shares the same placeholder token across repeated occurrences of the same text", () => {
  const added = buildManualItems(
    [
      { start: 0, end: 2, originalText: "王五" },
      { start: 8, end: 10, originalText: "王五" },
      { start: 14, end: 16, originalText: "赵六" },
    ],
    "PERSON",
    "人名",
    []
  );
  assert.equal(added.length, 3);
  assert.equal(added[0].redacted_text, "{{人名_0001}}");
  assert.equal(added[1].redacted_text, "{{人名_0001}}");
  assert.equal(added[2].redacted_text, "{{人名_0002}}");
  assert.notEqual(added[0].id, added[1].id);
});

test("locatePickedTextInSource trims edge punctuation and matches across line wraps", () => {
  const source = "委托人：上海\n云帆信息科技有限公司（以下简称甲方），上海云帆信息科技有限公司同意。";
  const picked = locatePickedTextInSource(source, "：上海云帆信息科技有限公司（", [], {
    page: 2,
    bbox: [0.1, 0.2, 0.5, 0.25],
    bboxes: [
      [0.35, 0.2, 0.5, 0.22],
      [0.1, 0.23, 0.3, 0.25],
    ],
  });
  assert.equal(picked.ranges.length, 2);
  assert.equal(picked.primary.page, 2);
  assert.deepEqual(picked.primary.bbox, [0.1, 0.2, 0.5, 0.25]);
  assert.equal(picked.primary.bboxes.length, 2);
  assert.equal(picked.ranges[0].originalText, "上海\n云帆信息科技有限公司");
  assert.equal(picked.ranges[1].originalText, "上海云帆信息科技有限公司");

  const allFromUnwrapped = occurrenceRanges(source, "上海云帆信息科技有限公司", []);
  assert.equal(allFromUnwrapped.length, 2);
  assert.equal(allFromUnwrapped[0].originalText, "上海\n云帆信息科技有限公司");
  assert.equal(allFromUnwrapped[1].originalText, "上海云帆信息科技有限公司");
  assert.equal(guessManualType("上海\n云帆信息科技有限公司"), "ORGANIZATION");

  // When a shorter sub-fragment inside the wrapped text was already recognized,
  // locatePickedTextInSource still locates the full wrapped span so the user can supersede it.
  const partialItems = [{ start: 4, end: 6, original_text: "上海" }];
  const pickedOverPartial = locatePickedTextInSource(source, "上海\n云帆信息科技有限公司", partialItems, {
    page: 1,
    bbox: [0.1, 0.2, 0.5, 0.25],
  });
  assert.equal(pickedOverPartial.ranges.length, 2);
  assert.equal(pickedOverPartial.primary.originalText, "上海\n云帆信息科技有限公司");
});

test("recommendManualTypes recommends entity types using context, blacklist, custom types and shape", () => {
  const recPhone = recommendManualTypes("13812345678");
  assert.equal(recPhone.primary, "PHONE");
  assert.ok(recPhone.recommended.includes("PHONE"));

  const source = "法定代表人：诸葛孔明，住所地：北京市海淀区中关村南大街8号，合同编号：HT-2026-0098";
  const recPerson = recommendManualTypes("诸葛孔明", {
    sourceText: source,
    range: { start: 6, end: 10 },
    fallback: "LOCATION",
  });
  assert.equal(recPerson.primary, "PERSON");

  const recAddress = recommendManualTypes("北京市海淀区中关村南大街8号", {
    sourceText: source,
    range: { start: 15, end: 29 },
  });
  assert.equal(recAddress.primary, "LOCATION");

  const recBlacklist = recommendManualTypes("海鸥九号", {
    blacklistEntries: [{ value: "海鸥九号", entity_type: "CUSTOM_SEAGULL", enabled: true }],
  });
  assert.equal(recBlacklist.primary, "CUSTOM_SEAGULL");

  const caseCtx = "建设工程施工合同纠纷/JBM2026HZ0002";
  const recCaseCode = recommendManualTypes("JBM2026HZ0002", {
    sourceText: caseCtx,
    range: { start: 11, end: 24 },
  });
  assert.equal(recCaseCode.primary, "CASE_NUMBER");
  assert.ok(recCaseCode.recommended.includes("OTHER_NUMBER"));
});

test("numeric boundary guard prevents '5 亿' from slicing '0.5 亿' or '15 亿', and allows overriding inner fragments", () => {
  const text = "总投资 5 亿，首期 0.5 亿，二期 1.5 亿，三期 15 亿，尾款 5 亿。";
  const fiveYiMatches = occurrenceRanges(text, "5 亿", []);
  assert.equal(fiveYiMatches.length, 2);
  assert.deepEqual(
    fiveYiMatches.map((m) => [m.start, m.end, m.originalText]),
    [
      [4, 7, "5 亿"],
      [37, 40, "5 亿"],
    ]
  );

  // Even if an earlier rule mistakenly marked "5 亿" at [13, 16) inside "0.5 亿" ([11, 16)),
  // selecting "0.5 亿" or "0.5" is allowed so the user can supersede it.
  const brokenItems = [{ start: 13, end: 16, original_text: "5 亿", entity_type: "MONEY" }];
  const fullZeroPointFiveYi = occurrenceRanges(text, "0.5 亿", brokenItems);
  assert.equal(fullZeroPointFiveYi.length, 1);
  assert.deepEqual(fullZeroPointFiveYi[0], { start: 11, end: 16, originalText: "0.5 亿" });

  const bareZeroPointFive = occurrenceRanges(text, "0.5", brokenItems);
  assert.equal(bareZeroPointFive.length, 1);
  assert.deepEqual(bareZeroPointFive[0], { start: 11, end: 14, originalText: "0.5" });

  // Trailing digit boundary: "0.5" must not slice "0.58"
  assert.equal(occurrenceRanges("费率 0.58%，优惠 0.5%", "0.5", []).length, 1);
});

test("rangesFromDomSelection resolves source range when selecting unredacted text inside a partially redacted Excel cell", () => {
  // Simulate an Excel cell whose source text is:
  // "泰康在线财产保险股份有限公司诉讼案件专项法律服务/F2026BJ0021" (start=568, end=604, len=36)
  // but in the redacted preview DOM it renders as:
  // "<mark data-entity-id='ORG_1'>{{机构_0189}}</mark>诉讼案件专项法律服务/F2026BJ0021" (len=33)
  const prefix = "a".repeat(568);
  const cellSourceText = "泰康在线财产保险股份有限公司诉讼案件专项法律服务/F2026BJ0021";
  const sourceText = `${prefix}${cellSourceText}\t委托方`;

  const markNode = {
    nodeType: 1,
    nodeValue: null,
    textContent: "{{机构_0189}}",
    closest: (sel) => (sel === "[data-entity-id]" ? markNode : null),
  };
  const markTextNode = {
    nodeType: 3,
    nodeValue: "{{机构_0189}}",
    parentElement: markNode,
  };
  const tailTextNode = {
    nodeType: 3,
    nodeValue: "诉讼案件专项法律服务/F2026BJ0021",
    parentElement: null,
  };
  const cell = {
    nodeType: 1,
    dataset: { sourceStart: "568", sourceEnd: "604" },
    contains: (node) => node === cell || node === markNode || node === markTextNode || node === tailTextNode,
    closest: () => null,
    ownerDocument: {
      createTreeWalker: () => {
        const nodes = [markTextNode, tailTextNode];
        let idx = -1;
        return {
          nextNode: () => {
            idx += 1;
            return nodes[idx] || null;
          },
        };
      },
      createRange: () => {
        let endOffset = 0;
        return {
          selectNodeContents: () => {},
          setEnd: (_node, offset) => {
            endOffset = offset;
          },
          cloneContents: () => ({
            querySelectorAll: () => [],
            textContent: `{{机构_0189}}${tailTextNode.nodeValue.slice(0, endOffset)}`,
          }),
        };
      },
    },
  };
  tailTextNode.parentElement = cell;
  markNode.parentElement = cell;

  const range = {
    startContainer: tailTextNode,
    startOffset: 11, // right after "诉讼案件专项法律服务/"
    endContainer: tailTextNode,
    endOffset: 22, // end of "F2026BJ0021"
    commonAncestorContainer: cell,
    intersectsNode: (n) => n === cell,
    cloneContents: () => ({
      querySelectorAll: () => [],
      querySelector: () => null,
      textContent: "F2026BJ0021",
    }),
  };
  const root = {
    contains: (n) => n === cell || n === tailTextNode,
    querySelectorAll: (sel) => (sel === "[data-source-start]" ? [cell] : []),
  };
  const selection = {
    isCollapsed: false,
    rangeCount: 1,
    getRangeAt: () => range,
  };

  const resolved = collectManualRanges({
    textarea: null,
    excelRoot: root,
    sourceText,
    selection,
    pickedCells: [],
  });
  assert.equal(resolved.length, 1);
  assert.equal(resolved[0].originalText, "F2026BJ0021");
  assert.equal(resolved[0].start, 593);
  assert.equal(resolved[0].end, 604);
  assert.equal(resolved[0].inSourceSpace, true);
});

test("togglePickedCellsBatch and locateTableVectorRanges support column and row batch selection in Excel and Word tables", () => {
  const batch = [
    { start: 10, end: 14, originalText: "500万" },
    { start: 20, end: 24, originalText: "0.5亿" },
  ];
  const selected = togglePickedCellsBatch([], batch);
  assert.equal(selected.length, 2);
  const unselected = togglePickedCellsBatch(selected, batch, { ctrlKey: true });
  assert.equal(unselected.length, 0);

  const wordTableText = "序号\n\t标段名称\n\t预算金额\n\n1\n\t智慧园区一期\n\t500万元\n\n2\n\t智慧园区二期\n\t0.5亿元\n\n\n";
  const firstAmountStart = wordTableText.indexOf("500万元");
  const vector = locateTableVectorRanges(wordTableText, {
    start: firstAmountStart,
    end: firstAmountStart + 5,
  });
  assert.ok(vector);
  assert.equal(vector.headerText, "预算金额");
  assert.deepEqual(
    vector.columnRanges.map((r) => r.originalText),
    ["500万元", "0.5亿元"]
  );
  assert.deepEqual(
    vector.rowRanges.map((r) => r.originalText),
    ["1", "智慧园区一期", "500万元"]
  );
});



test("a selection inside the temporary original excerpt cannot become a document field", async () => {
  const { rangesFromDomSelection } = await import("./manual-selection.js");
  const text = { parentElement: { closest: (selector) => selector === ".office-reading-excerpt" } };
  const selection = { isCollapsed: false, rangeCount: 1, getRangeAt: () => ({ startContainer: text, endContainer: text }) };
  assert.deepEqual(rangesFromDomSelection({}, "前段原件正文", selection), []);
});
