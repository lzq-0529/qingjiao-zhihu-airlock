import {pointSlice, unitToPoint} from "./span-contract.js";
export function cellPickKey(cell) {
  return `${cell.start}:${cell.end}`;
}

export function togglePickedCell(picked, cell, options = {}) {
  if (!cell || !(cell.end > cell.start)) return picked;
  const current = options.ctrlKey || options.metaKey ? picked : [];
  const key = cellPickKey(cell);
  if (current.some((item) => cellPickKey(item) === key)) {
    return current.filter((item) => cellPickKey(item) !== key);
  }
  return [
    ...current,
    {
      start: cell.start,
      end: cell.end,
      ...(Number.isFinite(cell.page) ? { page: cell.page } : {}),
      ...(Array.isArray(cell.bbox) ? { bbox: cell.bbox } : {}),
      ...(Array.isArray(cell.bboxes) && cell.bboxes.length ? { bboxes: cell.bboxes } : {}),
      ...(cell.coordinate_space ? { coordinate_space: cell.coordinate_space } : {}),
      ...(cell.originalText ? { originalText: cell.originalText } : {}),
      ...(cell.value ? { value: cell.value } : {}),
    },
  ];
}

export function togglePickedCellsBatch(picked = [], batchCells = [], options = {}) {
  const valid = (batchCells || []).filter(
    (cell) => cell && Number.isFinite(cell.start) && Number.isFinite(cell.end) && cell.end > cell.start
  );
  if (!valid.length) return picked;
  const current = options.ctrlKey || options.metaKey ? picked : [];
  const pickedKeys = new Set((current || []).map(cellPickKey));
  const allAlreadyPicked = valid.every((cell) => pickedKeys.has(cellPickKey(cell)));
  if (allAlreadyPicked) {
    const removeKeys = new Set(valid.map(cellPickKey));
    return (current || []).filter((item) => !removeKeys.has(cellPickKey(item)));
  }
  const next = [...(current || [])];
  for (const cell of valid) {
    const key = cellPickKey(cell);
    if (pickedKeys.has(key)) continue;
    pickedKeys.add(key);
    next.push({
      start: cell.start,
      end: cell.end,
      ...(cell.originalText ? { originalText: cell.originalText } : {}),
      ...(cell.value ? { value: cell.value } : {}),
    });
  }
  return next;
}

const TABLE_ROW_SCAN_RE = /[^\r\n\t]*(?:(?:\r?\n)?\t[^\r\n\t]*)+/g;
const TABLE_CELL_SEP_SCAN_RE = /(?:\r?\n)?\t/g;

export function locateTableVectorRanges(sourceText, range, workbook = null) {
  if (!range || !Number.isFinite(range.start) || !Number.isFinite(range.end) || !(range.end > range.start)) {
    return null;
  }

  if (workbook && Array.isArray(workbook.sheets) && workbook.sheets.length) {
    for (const sheet of workbook.sheets) {
      const rows = sheet?.rows || [];
      for (let rIdx = 0; rIdx < rows.length; rIdx += 1) {
        const row = rows[rIdx];
        if (!row || row.hidden) continue;
        const rawCells = Array.isArray(row) ? row : row.cells || [];
        for (let cPos = 0; cPos < rawCells.length; cPos += 1) {
          const cell = rawCells[cPos];
          if (!cell || !Number.isFinite(cell.start) || !Number.isFinite(cell.end)) continue;
          if (cell.start <= range.start && range.end <= cell.end) {
            const colIndex = Number.isFinite(cell.c) ? cell.c : cPos;
            const allColumnRanges = [];
            rows.forEach((r, rowIndex) => {
              if (!r || r.hidden) return;
              const target = Array.isArray(r)
                ? r[colIndex]
                : (r.cells || []).find((item) => item.c === colIndex);
              const text = String(target?.text || "").trim();
              if (target && Number.isFinite(target.start) && Number.isFinite(target.end) && target.end > target.start && text) {
                allColumnRanges.push({
                  start: target.start,
                  end: target.end,
                  originalText: text,
                  rowIndex,
                  colIndex,
                });
              }
            });
            const rowRanges = [];
            rawCells.forEach((rc, idx) => {
              const text = String(rc?.text || "").trim();
              if (rc && Number.isFinite(rc.start) && Number.isFinite(rc.end) && rc.end > rc.start && text) {
                rowRanges.push({
                  start: rc.start,
                  end: rc.end,
                  originalText: text,
                  rowIndex: rIdx,
                  colIndex: Number.isFinite(rc.c) ? rc.c : idx,
                });
              }
            });
            const skipHeader = rIdx > 0 && allColumnRanges.length >= 2 && allColumnRanges[0].rowIndex === 0;
            return {
              columnRanges: skipHeader ? allColumnRanges.slice(1) : allColumnRanges,
              allColumnRanges,
              rowRanges,
              headerText: allColumnRanges[0]?.rowIndex === 0 ? allColumnRanges[0].originalText : "",
              rowIndex: rIdx,
              colIndex,
            };
          }
        }
      }
    }
  }

  const text = String(sourceText || "");
  if (!text.includes("\t")) return null;

  const tables = [];
  let currentTable = [];
  let lastRowEnd = 0;
  TABLE_ROW_SCAN_RE.lastIndex = 0;
  let rowMatch;
  while ((rowMatch = TABLE_ROW_SCAN_RE.exec(text)) !== null) {
    const rowUnitStart = rowMatch.index;
    const rowStr = rowMatch[0];
    const rowUnitEnd = rowUnitStart + rowStr.length;
    if (currentTable.length > 0) {
      const gap = text.slice(lastRowEnd, rowUnitStart);
      if (gap.includes("\n\n\n") || gap.replace(/[\r\n\t ]+/g, "").length > 0) {
        tables.push(currentTable);
        currentTable = [];
      }
    }
    lastRowEnd = rowUnitEnd;

    const rowIndex = currentTable.length;
    const rowCells = [];
    let cellRelStart = 0;
    let colIndex = 0;
    TABLE_CELL_SEP_SCAN_RE.lastIndex = 0;
    let sepMatch;
    const pushCell = (relStart, relEnd, cIdx) => {
      const rawUnitStart = rowUnitStart + relStart;
      const rawUnitEnd = rowUnitStart + relEnd;
      const rawSlice = rowStr.slice(relStart, relEnd);
      const lead = (rawSlice.match(/^\s*/) || [""])[0].length;
      const trail = (rawSlice.match(/\s*$/) || [""])[0].length;
      const trimUnitStart = rawUnitStart + lead;
      const trimUnitEnd = Math.max(trimUnitStart, rawUnitEnd - trail);
      const originalText = rawSlice.slice(lead, Math.max(lead, rawSlice.length - trail));
      rowCells.push({
        rawStart: unitToPoint(text, rawUnitStart),
        rawEnd: unitToPoint(text, rawUnitEnd),
        start: unitToPoint(text, trimUnitStart),
        end: unitToPoint(text, trimUnitEnd),
        originalText,
        rowIndex,
        colIndex: cIdx,
      });
    };
    while ((sepMatch = TABLE_CELL_SEP_SCAN_RE.exec(rowStr)) !== null) {
      pushCell(cellRelStart, sepMatch.index, colIndex);
      cellRelStart = sepMatch.index + sepMatch[0].length;
      colIndex += 1;
    }
    pushCell(cellRelStart, rowStr.length, colIndex);
    currentTable.push(rowCells);
  }
  if (currentTable.length > 0) {
    tables.push(currentTable);
  }

  for (const table of tables) {
    for (let rIdx = 0; rIdx < table.length; rIdx += 1) {
      const row = table[rIdx];
      for (let cIdx = 0; cIdx < row.length; cIdx += 1) {
        const cell = row[cIdx];
        if (cell.rawStart <= range.start && range.end <= cell.rawEnd) {
          const allColumnRanges = table
            .map((r) => r[cIdx])
            .filter((c) => c && c.end > c.start && c.originalText)
            .map(({ start, end, originalText, rowIndex, colIndex }) => ({
              start,
              end,
              originalText,
              rowIndex,
              colIndex,
            }));
          const rowRanges = row
            .filter((c) => c && c.end > c.start && c.originalText)
            .map(({ start, end, originalText, rowIndex, colIndex }) => ({
              start,
              end,
              originalText,
              rowIndex,
              colIndex,
            }));
          const headerCell = table[0]?.[cIdx];
          const skipHeader = rIdx > 0 && allColumnRanges.length >= 2 && allColumnRanges[0].rowIndex === 0;
          return {
            columnRanges: skipHeader ? allColumnRanges.slice(1) : allColumnRanges,
            allColumnRanges,
            rowRanges,
            headerText: headerCell?.originalText || "",
            rowIndex: rIdx,
            colIndex: cIdx,
          };
        }
      }
    }
  }
  return null;
}

export function rangesFromTextarea(textarea, sourceText) {
  if (!textarea || textarea.selectionStart === textarea.selectionEnd) return [];
  const start = unitToPoint(sourceText, textarea.selectionStart);
  const end = unitToPoint(sourceText, textarea.selectionEnd);
  const originalText = pointSlice(sourceText, start, end);
  return originalText ? [{ start, end, originalText }] : [];
}

export function rangesFromPickedCells(sourceText, pickedCells) {
  return (pickedCells || [])
    .filter((cell) => Number.isFinite(cell.start) && Number.isFinite(cell.end) && cell.end > cell.start)
    .map((cell) => ({
      start: cell.start,
      end: cell.end,
      originalText:
        cell.originalText || pointSlice(sourceText, cell.start, cell.end),
      ...(Number.isFinite(cell.page) ? { page: cell.page } : {}),
      ...(Array.isArray(cell.bbox) ? { bbox: cell.bbox } : {}),
      ...(Array.isArray(cell.bboxes) && cell.bboxes.length ? { bboxes: cell.bboxes } : {}),
      ...(cell.coordinate_space ? { coordinate_space: cell.coordinate_space } : {}),
    }))
    .filter((item) => item.originalText);
}

export function rangesFromDomSelection(root, sourceText, selection) {
  if (!root || !selection || selection.isCollapsed || !selection.rangeCount) return [];
  const range = selection.getRangeAt(0);
  if ([range.startContainer, range.endContainer].some(node =>
    (node?.nodeType === 1 ? node : node?.parentElement)?.closest?.(".office-reading-excerpt")
  )) return [];
  if (!root.contains(range.commonAncestorContainer) && !root.contains(range.startContainer)) {
    return [];
  }

  const cells = Array.from(root.querySelectorAll("[data-source-start]"));
  const startCell = cells.find((c) => c.contains(range.startContainer));
  const endCell = cells.find((c) => c.contains(range.endContainer));
  if (
    startCell &&
    endCell &&
    startCell !== endCell &&
    startCell.dataset.sourceExact !== undefined &&
    endCell.dataset.sourceExact !== undefined
  ) {
    const startCellStart = Number(startCell.dataset.sourceStart);
    const endCellStart = Number(endCell.dataset.sourceStart);
    const startText = sourceTextOf(startCell);
    const endText = sourceTextOf(endCell);
    const start =
      startCellStart +
      unitToPoint(startText, textOffsetInNode(startCell, range.startContainer, range.startOffset));
    const end =
      endCellStart +
      unitToPoint(endText, textOffsetInNode(endCell, range.endContainer, range.endOffset));
    const originalText = end > start ? pointSlice(sourceText, start, end) : "";
    if (originalText && compact(originalText) === compact(selectedSourceText(range))) {
      return [{ start, end, originalText }];
    }
  }

  const results = [];
  for (const cell of cells) {
    if (!rangeIntersectsNode(range, cell)) continue;
    const cellStart = Number(cell.dataset.sourceStart);
    const cellEnd = Number(cell.dataset.sourceEnd);
    if (!(cellEnd > cellStart)) continue;

    if (cell.contains(range.startContainer) && cell.contains(range.endContainer)) {
      const cellText = sourceTextOf(cell);
      const localStart = unitToPoint(cellText, textOffsetInNode(cell, range.startContainer, range.startOffset));
      const localEnd = unitToPoint(cellText, textOffsetInNode(cell, range.endContainer, range.endOffset));
      const start = cellStart + localStart;
      const end = cellStart + localEnd;
      const pickedText = selectedSourceText(range);
      const slicedText = end > start ? pointSlice(sourceText, start, end) : "";
      const exact = cell.dataset.sourceExact !== undefined;
      if (slicedText && compact(slicedText) === compact(pickedText)) {
        results.push({ start, end, originalText: slicedText });
      } else if (!exact && pickedText && !rangeTouchesEntityMark(range, cell)) {
        const cellSource = pointSlice(sourceText, cellStart, cellEnd);
        const localMatches = occurrenceRanges(cellSource, pickedText.trim(), []);
        if (localMatches.length === 1) {
          results.push({
            start: cellStart + localMatches[0].start,
            end: cellStart + localMatches[0].end,
            originalText: localMatches[0].originalText,
            inSourceSpace: true,
          });
        } else {
          results.push({ start: -1, end: -1, originalText: pickedText });
        }
      }
      continue;
    }

    const originalText = pointSlice(sourceText, cellStart, cellEnd);
    if (originalText) {
      results.push({ start: cellStart, end: cellEnd, originalText });
    }
  }
  return results;
}

export function collectManualRanges({ textarea, excelRoot, sourceText, selection, pickedCells }) {
  const fromTextarea = rangesFromTextarea(textarea, sourceText);
  if (fromTextarea.length) return fromTextarea;
  const fromSelection = rangesFromDomSelection(excelRoot, sourceText, selection);
  if (fromSelection.length) return fromSelection;
  return rangesFromPickedCells(sourceText, pickedCells);
}

let _manualItemSeq = 0;

export function buildManualItems(ranges, entityType, label, existingItems, options = {}) {
  const itemSource = options?.source || "manual";
  const fieldName = options?.fieldName || "";
  const customTypeId = options?.customTypeId || "";
  const whitelistOverride = Boolean(options?.whitelistOverride);
  const itemConfirmed = options?.confirmed !== undefined ? Boolean(options.confirmed) : true;
  const existingKeys = new Set(
    (existingItems || []).map((item) => `${item.start}:${item.end}:${item.original_text}`)
  );
  let index = (existingItems || []).filter((item) => item.entity_type === entityType).length;
  const added = [];
  const usedTokens = new Set((existingItems || []).map(item => item.redacted_text));
  const tokenByValue = new Map();
  for (const item of existingItems || []) {
    if (item?.entity_type === entityType && item?.original_text && item?.redacted_text && !tokenByValue.has(item.original_text)) {
      tokenByValue.set(item.original_text, item.redacted_text);
    }
  }
  const makeToken = (number) =>
    `{{${String(label || entityType).replace(/[\s{}]+/g, "").slice(0, 40)}_${String(number).padStart(4, "0")}}}`;
  const punctOnly =
    /^[\s：:，,。．.;；、！!？?·\-—–＿_（）()【】\[\]《》〈〉""''“”‘’]+$/;
  const allKnownItems = [...(existingItems || []), ...(options?.exclusions || [])];
  for (const item of options?.exclusions || []) {
    if (item?.redacted_text) usedTokens.add(item.redacted_text);
    if (item?.entity_type === entityType && item?.original_text && item?.redacted_text && !tokenByValue.has(item.original_text)) {
      tokenByValue.set(item.original_text, item.redacted_text);
    }
  }

  for (const range of ranges || []) {
    if (!range || !Number.isFinite(range.start) || !Number.isFinite(range.end) || range.start < 0 || range.end <= range.start) {
      continue;
    }
    const rawText = String(range.originalText || "");
    const originalText = rawText.trim();
    if (!originalText || punctOnly.test(originalText)) continue;
    let start = range.start;
    let end = range.end;
    if (rawText !== originalText && Number.isFinite(start) && Number.isFinite(end) && end > start) {
      const leadMatch = rawText.match(/^\s+/);
      const trailMatch = rawText.match(/\s+$/);
      const leadPoints = leadMatch ? Array.from(leadMatch[0]).length : 0;
      const trailPoints = trailMatch ? Array.from(trailMatch[0]).length : 0;
      if (end - start >= leadPoints + trailPoints + Array.from(originalText).length) {
        start += leadPoints;
        end -= trailPoints;
      }
    }
    if (start < 0 || end <= start) continue;
    const key = `${start}:${end}:${originalText}`;
    if (existingKeys.has(key)) continue;
    if (added.some((prev) => start < prev.end && prev.start < end)) continue;
    if (
      (existingItems || []).some(
        (prev) =>
          Number.isFinite(prev?.start)
          && Number.isFinite(prev?.end)
          && start < prev.end
          && prev.start < end
          && !(start <= prev.start && prev.end <= end)
      )
    ) {
      continue;
    }
    existingKeys.add(key);
    let token = tokenByValue.get(originalText);
    if (!token) {
      do {index += 1;} while (usedTokens.has(makeToken(index)));
      token = makeToken(index);
      usedTokens.add(token);
      tokenByValue.set(originalText, token);
    }
    _manualItemSeq += 1;
    added.push({
      id: `${entityType}_MANUAL_${Date.now()}_${_manualItemSeq}`,
      original_text: originalText,
      redacted_text: token,
      entity_type: entityType,
      source: itemSource,
      confidence: 1,
      start,
      end,
      confirmed: itemConfirmed,
      ...(fieldName ? { field_name: fieldName } : {}),
      ...(customTypeId ? { custom_type_id: customTypeId } : {}),
      ...(whitelistOverride ? { whitelist_override: true } : {}),
    });
  }

  return added;
}

function rangeIntersectsNode(range, node) {
  if (typeof range.intersectsNode === "function") {
    return range.intersectsNode(node);
  }
  return node.contains(range.startContainer) || node.contains(range.endContainer);
}

/**
 * A range selected in the redacted text, back in source positions (code points). Only text
 * between placeholders maps back; a range touching a placeholder is already redacted and
 * gives null. The result is checked against the source, so a mismatch also gives null.
 */
export function redactedRangeToSource(sourceText, items, range) {
  let source = 0;
  let redacted = 0;
  const sorted = [...(items || [])].sort((left, right) => left.start - right.start);
  const inGap = (gapEnd) => {
    const length = gapEnd - source;
    if (range.start >= redacted && range.end <= redacted + length) {
      return { start: source + range.start - redacted, end: source + range.end - redacted };
    }
    return undefined;
  };
  for (const item of sorted) {
    const hit = inGap(item.start);
    if (hit) return verify(hit);
    redacted += item.start - source;
    const tokenLength = Array.from(String(item.redacted_text || "")).length;
    if (range.start < redacted + tokenLength && range.end > redacted) return null;
    redacted += tokenLength;
    source = item.end;
  }
  const hit = inGap(Array.from(sourceText).length);
  return hit ? verify(hit) : null;

  function verify(mapped) {
    const originalText = pointSlice(sourceText, mapped.start, mapped.end);
    return originalText === range.originalText ? { ...mapped, originalText } : null;
  }
}

const SURNAME_CHAR_RE =
  /^[\u738b\u674e\u5f20\u5218\u9648\u6768\u9ec4\u8d75\u5434\u5468\u5f90\u5b59\u9a6c\u6731\u80e1\u90ed\u4f55\u9ad8\u6797\u7f57\u90d1\u6881\u8c22\u5b8b\u5510\u8bb8\u97e9\u51af\u9093\u66f9\u5f6d\u66fe\u8096\u7530\u8463\u8881\u6f58\u4e8e\u848b\u8521\u4f59\u675c\u53f6\u7a0b\u82cf\u9b4f\u5415\u4e01\u4efb\u6c88\u59da\u5362\u59dc\u5d14\u949f\u8c2d\u9646\u6c6a\u8303\u91d1\u77f3\u5ed6\u8d3e\u590f\u97e6\u4ed8\u65b9\u767d\u90b9\u5b5f\u718a\u79e6\u90b1\u6c5f\u5c39\u859b\u95eb\u6bb5\u96f7\u4faf\u9f99\u53f2\u9676\u9ece\u8d3a\u987e\u6bdb\u90dd\u9f9a\u90b5\u4e07\u94b1\u4e25\u8983\u6b66\u6234\u83ab\u5b54\u5411\u6c64][\u4e00-\u9fff·]{1,3}$/;
const COMPOUND_SURNAME_RE =
  /^(?:欧阳|太史|端木|上官|司马|东方|独孤|南宫|夏侯|诸葛|尉迟|公羊|赫连|皇甫|公孙|慕容|长孙|宇文|司徒|司空|令狐|百里|呼延|轩辕)[\u4e00-\u9fff·]{1,3}$/;

const CONTEXT_BEFORE_RULES = [
  {
    re: /(?:简称|下称|合称|代称)[“"「『（(]?$/,
    types: ["ORGANIZATION_ABBR", "ORGANIZATION"],
  },
  {
    re: /(?:法定代表人|法人代表|联系人|对接人|经办人|负责人|签字人|授权代表|代理人|委托代理人|审批人|复核人|承办律师|签字律师|主办律师|法官|审判长|审判员|人民陪审员|书记员|公证员|姓名|自然人|员工|证人)[：:\s]*$/,
    types: ["PERSON", "JOB_TITLE"],
  },
  {
    re: /(?:职务|职位|职称|岗位|头衔)[：:\s]*$/,
    types: ["JOB_TITLE", "PERSON"],
  },
  {
    re: /(?:住所地|住所|住址|注册地址|注册地|办公地址|通讯地址|通信地址|联系地址|项目地点|施工地点|合同履行地|签约地点|送达地址|户籍地|居所地|地址|位于|坐落于)[：:\s]*$/,
    types: ["LOCATION", "ORGANIZATION"],
  },
  {
    re: /(?:开户银行|开户行|收款银行|付款银行)[：:\s]*$/,
    types: ["ORGANIZATION", "BANK_ACCOUNT"],
  },
  {
    re: /(?:银行账号|银行账户|收款账号|付款账号|账号|账户|银行卡号|卡号)[：:\s]*$/,
    types: ["BANK_ACCOUNT", "OTHER_NUMBER"],
  },
  {
    re: /(?:统一社会信用代码|信用代码|工商注册号|组织机构代码)[：:\s]*$/,
    types: ["SOCIAL_CREDIT_CODE", "TAX_ID"],
  },
  {
    re: /(?:纳税人识别号|税号|税务登记号|税务编号)[：:\s]*$/,
    types: ["TAX_ID", "SOCIAL_CREDIT_CODE"],
  },
  {
    re: /(?:身份证号码|身份证号|公民身份号码|身份证|证件号码|证件号|护照号)[：:\s]*$/,
    types: ["ID_CARD", "OTHER_NUMBER"],
  },
  {
    re: /(?:联系电话|手机号码|手机号|电话号码|电话|座机|传真|联系方式)[：:\s]*$/,
    types: ["PHONE", "EMAIL"],
  },
  {
    re: /(?:电子邮箱|邮箱|邮件|E-?mail)[：:\s]*$/i,
    types: ["EMAIL", "URL"],
  },
  {
    re: /(?:邮政编码|邮编)[：:\s]*$/,
    types: ["POSTAL_CODE", "LOCATION"],
  },
  {
    re: /(?:车牌号码|车牌号|车牌|号牌)[：:\s]*$/,
    types: ["LICENSE_PLATE", "OTHER_NUMBER"],
  },
  {
    re: /(?:项目名称|工程名称|标的名称|课题名称|专项名称)[：:\s]*$/,
    types: ["PROJECT_NAME", "ORGANIZATION"],
  },
  {
    re: /(?:文件名称|附件名称|合同名称|协议名称|报告名称)[：:\s]*$/,
    types: ["FILE_NAME", "PROJECT_NAME"],
  },
  {
    re: /(?:案号|案件编号|执行案号|仲裁案号)[：:\s]*|(?:纠纷|案件|诉讼|仲裁|法律服务)\s*[/／：:]\s*$/,
    types: ["CASE_NUMBER", "OTHER_NUMBER"],
  },
  {
    re: /(?:执业证号|律师执业证)[：:\s]*$/,
    types: ["LAWYER_LICENSE_NUMBER", "OTHER_NUMBER"],
  },
  {
    re: /(?:证券代码|股票代码|基金代码|债券代码)[：:\s]*$/,
    types: ["STOCK_CODE", "OTHER_NUMBER"],
  },
  {
    re: /(?:合同编号|协议编号|订单编号|编号|单号|流水号|凭证号|保单号|客户号|工号|代号)[：:\s]*$/,
    types: ["OTHER_NUMBER", "PROJECT_NAME"],
  },
  {
    re: /(?:合同金额|付款金额|支付金额|转让价款|总金额|金额|价款|总价|单价|费用|报酬|标的额|注册资本|本金|利息|违约金|赔偿金|定金|押金|保证金|税额|人民币)[（(大写小写）)：:\s]*$/,
    types: ["MONEY", "OTHER_NUMBER"],
  },
  {
    re: /(?:签订日期|签署日期|生效日期|到期日期|出生日期|成立日期|日期|时间)[：:\s]*$/,
    types: ["DATE", "TIME"],
  },
  {
    re: /(?:甲方|乙方|丙方|丁方|委托人|受托人|发包人|承包人|出租人|承租人|申请人|被申请人|原告|被告|第三人|买方|卖方|出让方|受让方|投资方|融资方|担保人|保证人|客户名称|单位名称|公司名称|机构名称)[（(][^）)]*[）)][：:\s]*|(?:甲方|乙方|丙方|丁方|委托人|受托人|发包人|承包人|出租人|承租人|申请人|被申请人|原告|被告|第三人|买方|卖方|出让方|受让方|投资方|融资方|担保人|保证人|客户名称|单位名称|公司名称|机构名称)[：:\s]*$/,
    types: ["ORGANIZATION", "PERSON"],
  },
];

function looksLikeChinesePersonName(flat) {
  if (!/^[\u4e00-\u9fff·]{2,5}$/.test(flat)) return false;
  return COMPOUND_SURNAME_RE.test(flat) || SURNAME_CHAR_RE.test(flat);
}

/**
 * Recommend entity types for a manual text selection using:
 * 1) Active blacklist & custom type examples
 * 2) Surrounding context in sourceText (if range is provided)
 * 3) Comprehensive format/regex/suffix heuristics
 */
export function recommendManualTypes(
  text,
  {
    sourceText = "",
    range = null,
    blacklistEntries = [],
    whitelistEntries = [],
    customTypes = [],
    fallback = "PERSON",
  } = {}
) {
  const rawValue = String(text || "").trim();
  const firstSegment =
    rawValue
      .split(/\r?\n|[,，;；]+/)
      .map((s) => s.trim())
      .find(Boolean) || rawValue;
  const value = firstSegment;
  const flat = compact(value);
  const candidates = [];
  const push = (...types) => {
    for (const t of types) {
      if (t && !candidates.includes(t)) candidates.push(t);
    }
  };

  if (!flat) {
    push(fallback, "PERSON", "ORGANIZATION", "ORGANIZATION_ABBR");
    const recommended = candidates.slice(0, 3);
    return { primary: recommended[0] || fallback, recommended };
  }

  const normValue = value.normalize("NFKC").replace(/\s+/g, " ").trim().toLowerCase();
  const compactNorm = normValue.replace(/\s+/g, "");
  for (const entry of [...(blacklistEntries || []), ...(whitelistEntries || [])]) {
    if (!entry || entry.enabled === false || !entry.value) continue;
    const entryNorm = String(entry.value).normalize("NFKC").replace(/\s+/g, " ").trim().toLowerCase();
    const entryCompact = entryNorm.replace(/\s+/g, "");
    if ((entryNorm === normValue || (compactNorm && entryCompact === compactNorm)) && entry.entity_type) {
      push(entry.entity_type);
    }
  }
  for (const spec of customTypes || []) {
    if (!spec || spec.enabled === false || !spec.code) continue;
    for (const ex of spec.examples || []) {
      const exNorm = String(ex || "").normalize("NFKC").replace(/\s+/g, " ").trim().toLowerCase();
      if (exNorm && (exNorm === normValue || normValue.includes(exNorm))) {
        push(spec.code);
      }
    }
  }

  // Exact high-precision format rules first
  if (/^(?:\+?86[- ]?)?1[3-9]\d{9}$|^0\d{2,3}-?\d{7,8}$|^400-?\d{3}-?\d{4}$/.test(flat)) {
    push("PHONE", "OTHER_NUMBER");
  }
  if (/^\d{17}[\dXx]$/.test(flat)) {
    push("ID_CARD", "OTHER_NUMBER");
  }
  if (/^[0-9A-HJ-NPQRTUWXY]{2}\d{6}[0-9A-HJ-NPQRTUWXY]{10}$/.test(flat)) {
    push("SOCIAL_CREDIT_CODE", "TAX_ID");
  }
  if (/^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$/.test(flat)) {
    push("EMAIL", "URL");
  }
  if (/^(?:https?:\/\/|www\.)\S+$/i.test(flat)) {
    push("URL", "EMAIL");
  }
  if (/^(?:\d{1,3}\.){3}\d{1,3}(?:\/\d{1,2})?$/.test(flat)) {
    push("IP", "OTHER_NUMBER");
  }
  if (/^(?:[0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}$/.test(flat)) {
    push("MAC", "OTHER_NUMBER");
  }
  if (/^[京津沪渝冀豫云辽黑湘皖鲁新苏浙赣鄂桂甘晋蒙陕吉闽贵粤青藏川宁琼使领][A-HJ-NP-Z][A-HJ-NP-Z0-9]{4,5}[A-HJ-NP-Z0-9挂学警港澳]$/.test(flat)) {
    push("LICENSE_PLATE", "OTHER_NUMBER");
  }
  if (/^1\d{16}$/.test(flat)) {
    push("LAWYER_LICENSE_NUMBER", "BANK_ACCOUNT", "OTHER_NUMBER");
  }
  if (/^\d{12,22}$/.test(flat)) {
    push("BANK_ACCOUNT", "OTHER_NUMBER");
  }
  if (/^\d{6}$/.test(flat)) {
    push("POSTAL_CODE", "STOCK_CODE", "OTHER_NUMBER");
  }
  if (/[（(〔\[]\d{4}[）)〕\]].*号$/.test(flat)) {
    if (/(?:刑|民|行|执|赔|知|商|仲|破|立|监|访|调|保|认)/.test(flat)) {
      push("CASE_NUMBER", "POLICY_DOCUMENT_NUMBER", "OTHER_NUMBER");
    } else {
      push("POLICY_DOCUMENT_NUMBER", "CASE_NUMBER", "OTHER_NUMBER");
    }
  }
  if (/^(?:\d{4}\s*年\s*\d{1,2}\s*月(?:\s*\d{1,2}\s*日)?|\d{4}[-/.]\d{1,2}(?:[-/.]\d{1,2})?|\d{1,2}\s*月\s*\d{1,2}\s*日)$/.test(value)) {
    push("DATE", "TIME");
  }
  if (/^(?:\d{1,2}:\d{2}(?::\d{2})?|\d{1,2}\s*时(?:\s*\d{1,2}\s*分)?)$/.test(value)) {
    push("TIME", "DATE");
  }
  if (
    /^(?:(?:人民币|RMB|CNY|USD|HKD|EUR|[¥￥$€£])\s*)?\d[\d,，]*(?:\.\d+)?\s*(?:元|万元|亿元|美元|港元|欧元|英镑|整)?$/.test(value) &&
    (/[¥￥$€£元万亿美港欧]|RMB|CNY|USD|HKD|EUR/.test(value))
  ) {
    push("MONEY", "OTHER_NUMBER");
  }
  if (/[零壹贰叁肆伍陆柒捌玖拾佰仟万亿]+[元圆](?:[零壹贰叁肆伍陆柒捌玖拾佰仟角分整正]+)?$/.test(flat)) {
    push("MONEY");
  }

  // Surrounding context in sourceText
  if (sourceText && range && Number.isFinite(range.start) && Number.isFinite(range.end)) {
    const before = pointSlice(sourceText, Math.max(0, range.start - 28), range.start);
    const after = pointSlice(sourceText, range.end, Math.min(Array.from(sourceText).length, range.end + 16));
    for (const rule of CONTEXT_BEFORE_RULES) {
      if (rule.re.test(before)) {
        if (rule.types[0] === "ORGANIZATION" && looksLikeChinesePersonName(flat)) {
          push("PERSON", "ORGANIZATION");
        } else {
          push(...rule.types);
        }
        break;
      }
    }
    if (/^(?:先生|女士|同志|律师|法官|老师|博士|教授|总|经理|主任|院长|局长)/.test(after.trim())) {
      push("PERSON", "JOB_TITLE");
    }
  }

  // Suffix / lexical structure rules
  if (/^《.+》$/.test(flat)) {
    if (/(?:法|条例|规定|办法|细则|解释|规程|规则|准则|宪章)》$/.test(flat)) {
      push("LEGAL_REGULATION", "POLICY_DOCUMENT", "FILE_NAME");
    } else if (/(?:通知|意见|决定|方案|批复|指南|通告|公报|纪要|纲要)》$/.test(flat)) {
      push("POLICY_DOCUMENT", "FILE_NAME", "LEGAL_REGULATION");
    } else {
      push("FILE_NAME", "PROJECT_NAME", "LEGAL_REGULATION");
    }
  }
  if (/\.(?:pdf|docx?|xlsx?|pptx?|txt|csv|md|rtf|zip|rar|7z|tar|gz|jpg|jpeg|png|webp|tif|tiff|ofd|wps)$/i.test(flat)) {
    push("FILE_NAME", "PROJECT_NAME");
  }
  if (/(?:项目|工程|课题|专项|标段|一期|二期|三期|改造工程|建设工程|采购项目)$/.test(flat) && flat.length >= 4) {
    push("PROJECT_NAME", "ORGANIZATION");
  }
  if (
    /(?:有限责任公司|股份有限公司|集团有限公司|有限公司|合伙企业|有限合伙|公司|事务所|银行|支行|分行|集团|医院|大学|学院|学校|法院|检察院|委员会|研究院|研究所|中心|协会|学会|基金会|合作社|信用社|商行)$/.test(flat) ||
    /\b(?:Inc|Corp|Corporation|LLC|Ltd|Limited|Group|Holdings|Bank|University|LLP|Co)\.?$/i.test(value)
  ) {
    push("ORGANIZATION", "ORGANIZATION_ABBR");
  }
  if (
    /(?:省|自治区|特别行政区|市|区|县|旗|镇|乡|街道|大道|路|街|巷|弄|胡同|号楼|栋|幢|单元|室|大厦|广场|园区|产业园|开发区|工业园|花园|小区|公寓|村)$/.test(flat) &&
    flat.length >= 4
  ) {
    push("LOCATION", "ORGANIZATION");
  }
  if (
    /(?:董事长|副董事长|总经理|副总经理|总裁|副总裁|执行总裁|总监|副总监|经理|副经理|主任|副主任|处长|科长|局长|厅长|部长|院长|副院长|校长|书记|合伙人|高级合伙人|主办律师|专职律师|律师|法务总监|法务|顾问|总工程师|工程师|注册会计师|会计师|审计师|研究员|教授|副教授|讲师|博士|先生|女士|专员|主管|监事长|监事|独立董事|董事|董事会秘书)$/.test(flat)
  ) {
    push("JOB_TITLE", "PERSON");
  }
  if (looksLikeChinesePersonName(flat)) {
    push("PERSON", "ORGANIZATION_ABBR");
  } else if (/^[\u4e00-\u9fff]{2,5}$/.test(flat)) {
    push("PERSON", "ORGANIZATION_ABBR", "PROJECT_NAME");
  } else if (/^[A-Z][a-z]+(?:\s+[A-Z][a-z]+){1,3}$/.test(value)) {
    push("PERSON", "ORGANIZATION");
  } else if (/^[A-Za-z0-9][A-Za-z0-9_\-./]{3,}$/.test(flat) && /\d/.test(flat)) {
    push("OTHER_NUMBER", "CASE_NUMBER", "PROJECT_NAME");
  }

  if (!candidates.length) {
    push(fallback, "PERSON", "ORGANIZATION", "OTHER_NUMBER");
  } else if (candidates.length < 3) {
    push(fallback, "PERSON", "ORGANIZATION", "ORGANIZATION_ABBR");
  }
  const recommended = candidates.slice(0, 3);
  return {
    primary: recommended[0] || fallback,
    recommended,
  };
}

/** The type a selection most likely is, from its shape; otherwise the last type used. */
export function guessManualType(text, fallback = "PERSON") {
  const value = String(text || "").trim();
  const flat = compact(value);
  if (/^1[3-9]\d{9}$/.test(flat)) return "PHONE";
  if (/^\d{17}[\dXx]$/.test(flat)) return "ID_CARD";
  if (/^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$/.test(flat)) return "EMAIL";
  if (/^\d{16,19}$/.test(flat)) return "BANK_ACCOUNT";
  if (/^(?:\d{4}\s*年\s*\d{1,2}\s*月(?:\s*\d{1,2}\s*日)?|\d{4}[-/.]\d{1,2}(?:[-/.]\d{1,2})?)$/.test(value)) return "DATE";
  if (/^(?:[¥￥$]\s*)?\d[\d,，]*(?:\.\d+)?\s*(?:元|万元|亿元|美元|港元|欧元)$|^[¥￥$]\s*\d[\d,，]*(?:\.\d+)?$/.test(value)) return "MONEY";
  if (/(?:公司|事务所|银行|集团|医院|大学|学院|法院|检察院|委员会|研究院|中心)$/.test(flat)) return "ORGANIZATION";
  return fallback;
}

const EDGE_PUNCT_RE =
  /^[\s：:，,。．.;；、！!？?·\-—–＿_（）()【】\[\]《》〈〉""''“”‘’\u2022\u2023\u2043\u2219\u25a0-\u25ff\u2600-\u27bf\ue000-\uf8ff]+|[\s：:，,。．.;；、！!？?·\-—–＿_（）()【】\[\]《》〈〉""''“”‘’\u2022\u2023\u2043\u2219\u25a0-\u25ff\u2600-\u27bf\ue000-\uf8ff]+$/g;
const PUNCT_ONLY_RE =
  /^[\s：:，,。．.;；、！!？?·\-—–＿_（）()【】\[\]《》〈〉""''“”‘’\u2022\u2023\u2043\u2219\u25a0-\u25ff\u2600-\u27bf\ue000-\uf8ff]+$/;
const BLANK_LINE_RE = /\r?\n[ \t]*\r?\n/;

export function stripPickedPunct(value) {
  return String(value || "").replace(EDGE_PUNCT_RE, "");
}

const ZERO_WIDTH_CHAR_RE = /^[\u00ad\u200b\u200c\u200e\u200f\u202a-\u202e\u2060-\u206f\ufeff]$/;
const DIGIT_CHAR_RE = /[0-9０-９]/;
const CN_NUM_PREFIX_RE = /[0-9０-９一二三四五六七八九十百千万亿零〇两壹贰叁肆伍陆柒捌玖拾佰仟]/;

function foldSingleCodePoint(cp) {
  const nfkc = cp.normalize("NFKC").toLowerCase();
  return Array.from(nfkc).length === 1 ? nfkc : cp.toLowerCase();
}

/**
 * Guard numeric / amount selections so a shorter number (e.g. "5 亿" or "500")
 * never slices the tail/head of a different number (e.g. "0.5 亿", "15 亿", "1,500", "0.58").
 */
export function hasValidSelectionBoundary(codePoints, start, end) {
  const pts = Array.isArray(codePoints) ? codePoints : Array.from(String(codePoints || ""));
  if (start < 0 || end <= start || end > pts.length) return false;
  const first = pts[start];
  const last = pts[end - 1];
  const prev = start > 0 ? pts[start - 1] : "";
  const prev2 = start > 1 ? pts[start - 2] : "";
  const next = end < pts.length ? pts[end] : "";
  const next2 = end + 1 < pts.length ? pts[end + 1] : "";

const NUM_SEP_CHAR_RE = /^[.,\uff0e\uff0c]$/;

  if (DIGIT_CHAR_RE.test(first)) {
    if (CN_NUM_PREFIX_RE.test(prev)) return false;
    if (NUM_SEP_CHAR_RE.test(prev) && DIGIT_CHAR_RE.test(prev2)) {
      return false;
    }
  }
  if (DIGIT_CHAR_RE.test(last)) {
    if (DIGIT_CHAR_RE.test(next)) return false;
    if (NUM_SEP_CHAR_RE.test(next) && DIGIT_CHAR_RE.test(next2)) {
      return false;
    }
  }
  return true;
}

function isRangeBlockedByItems(range, items) {
  if (!Array.isArray(items) || !items.length) return false;
  for (const item of items) {
    if (!(item.start < range.end && range.start < item.end)) continue;
    if (item.start <= range.start && range.end <= item.end) return true;
    if (range.start <= item.start && item.end <= range.end && range.end - range.start > item.end - item.start) {
      continue;
    }
    if (range.start < item.start && DIGIT_CHAR_RE.test(String(range.originalText || "")[0] || "")) {
      continue;
    }
    return true;
  }
  return false;
}

function compactOccurrences(text, needle, items, limit) {
  const codePoints = Array.from(text);
  const compactChars = [];
  const pointIndices = [];
  for (let idx = 0; idx < codePoints.length; idx += 1) {
    const cp = codePoints[idx];
    if (/\s/.test(cp) || ZERO_WIDTH_CHAR_RE.test(cp)) continue;
    compactChars.push(foldSingleCodePoint(cp));
    pointIndices.push(idx);
  }
  const haystack = compactChars.join("");
  const foldedNeedlePoints = Array.from(needle)
    .filter((cp) => !/\s/.test(cp) && !ZERO_WIDTH_CHAR_RE.test(cp))
    .map(foldSingleCodePoint);
  const foldedNeedle = foldedNeedlePoints.join("");
  const needlePoints = foldedNeedlePoints.length;
  const needleUnits = foldedNeedle.length;
  if (!needlePoints) return [];
  const ranges = [];
  let unitPos = 0;
  let compactPointCursor = 0;
  let compactUnitCursor = 0;
  while (unitPos <= haystack.length - needleUnits && ranges.length < limit) {
    const at = haystack.indexOf(foldedNeedle, unitPos);
    if (at < 0) break;
    compactPointCursor += Array.from(haystack.slice(compactUnitCursor, at)).length;
    compactUnitCursor = at;
    const start = pointIndices[compactPointCursor];
    const end = pointIndices[compactPointCursor + needlePoints - 1] + 1;
    const originalText = codePoints.slice(start, end).join("");
    if (
      !BLANK_LINE_RE.test(originalText) &&
      !originalText.includes("\t") &&
      hasValidSelectionBoundary(codePoints, start, end)
    ) {
      ranges.push({ start, end, originalText });
    }
    unitPos = at + needleUnits;
  }
  return ranges;
}

/**
 * Every place `originalText` occurs in the source that no current item covers, as manual
 * ranges in code points. Used to mark all occurrences of a selection at once, including
 * occurrences wrapped across a single line break.
 */
export function occurrenceRanges(sourceText, originalText, items = [], limit = 200) {
  const text = String(sourceText || "");
  const needle = String(originalText || "");
  if (!needle.trim()) return [];
  const fract = Math.min(limit, 200);
  const compactNeedle = compact(needle);
  if (Array.from(compactNeedle).length >= 2 && !PUNCT_ONLY_RE.test(compactNeedle)) {
    const wrapped = compactOccurrences(text, compactNeedle, items, fract).filter(
      (r) => !isRangeBlockedByItems(r, items)
    );
    if (wrapped.length) return wrapped;
  }
  const codePoints = Array.from(text);
  const length = Array.from(needle).length;
  const ranges = [];
  let unitCursor = 0;
  let pointCursor = 0;
  for (let at = text.indexOf(needle); at >= 0 && ranges.length < fract; at = text.indexOf(needle, at + needle.length)) {
    pointCursor += Array.from(text.slice(unitCursor, at)).length;
    unitCursor = at;
    const start = pointCursor;
    const end = start + length;
    const candidate = { start, end, originalText: needle };
    if (hasValidSelectionBoundary(codePoints, start, end) && !isRangeBlockedByItems(candidate, items)) {
      ranges.push(candidate);
    }
  }
  return ranges;
}

/**
 * Locate text picked on a PDF, PPT or OCR image page inside `sourceText` (code-point offsets),
 * tolerating line-wrap / whitespace differences between the visual page and `sourceText`.
 */
export function locatePickedTextInSource(sourceText, rawSnippet, items = [], pickMeta = null) {
  const text = String(sourceText || "");
  const cleaned = stripPickedPunct(rawSnippet);
  if (!text || !cleaned || PUNCT_ONLY_RE.test(cleaned)) {
    return { text: "", ranges: [], primary: null };
  }

  let ranges = [];
  const needle = compact(cleaned);
  if (needle && !PUNCT_ONLY_RE.test(needle)) {
    ranges = compactOccurrences(text, needle, items, 200);
  }
  if (!ranges.length) {
    ranges = occurrenceRanges(text, cleaned, []);
  }
  // Keep occurrences that are not already covered by an existing exact or enclosing item,
  // while still allowing a longer cross-line pick to supersede shorter partial fragments inside it.
  const uncovered = ranges.filter(
    (r) => !items.some((item) => item.start <= r.start && r.end <= item.end)
  );
  if (uncovered.length) {
    ranges = uncovered;
  }

  if (!ranges.length) {
    return { text: cleaned, ranges: [], primary: null };
  }

  const canonical = ranges.find((r) => !/\s/.test(r.originalText))?.originalText || ranges[0].originalText;
  const withMeta =
    pickMeta && Number.isFinite(pickMeta.page) && Array.isArray(pickMeta.bbox)
      ? {
          ...ranges[0],
          page: pickMeta.page,
          bbox: pickMeta.bbox,
          ...(Array.isArray(pickMeta.bboxes) && pickMeta.bboxes.length
            ? { bboxes: pickMeta.bboxes }
            : {}),
          coordinate_space: pickMeta.coordinate_space || "normalized",
        }
      : ranges[0];
  if (ranges.length === 1) {
    ranges = [withMeta];
  }
  return {
    text: canonical,
    ranges,
    primary: withMeta,
  };
}

// Text shown on the page that is not in the source carries data-offset-skip and is
// left out of every offset.
function isSkipped(node, root) {
  const element = node.nodeType === 1 ? node : node.parentElement;
  const skip = element?.closest?.("[data-offset-skip]");
  return Boolean(skip && root.contains(skip));
}

function sourceTextOf(root) {
  const walker = root.ownerDocument.createTreeWalker(root, 4);
  let text = "";
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    if (!isSkipped(node, root)) text += node.nodeValue;
  }
  return text;
}

function selectedSourceText(range) {
  const fragment = range.cloneContents();
  for (const skipped of fragment.querySelectorAll?.("[data-offset-skip]") || []) skipped.remove();
  return fragment.textContent || "";
}

function rangeTouchesEntityMark(range, cell) {
  const fragment = range.cloneContents();
  if (fragment.querySelector?.("[data-entity-id]")) return true;
  const startEl = range.startContainer?.nodeType === 1 ? range.startContainer : range.startContainer?.parentElement;
  const endEl = range.endContainer?.nodeType === 1 ? range.endContainer : range.endContainer?.parentElement;
  if (startEl?.closest?.("[data-entity-id]") && cell.contains(startEl.closest("[data-entity-id]"))) return true;
  if (endEl?.closest?.("[data-entity-id]") && cell.contains(endEl.closest("[data-entity-id]"))) return true;
  return false;
}

function textOffsetInNode(root, node, offset) {
  const pre = root.ownerDocument.createRange();
  pre.selectNodeContents(root);
  pre.setEnd(node, offset);
  return selectedSourceText(pre).length;
}

function compact(value) {
  return String(value || "").replace(/\s+/g, "");
}
