import { pairQueryOccurrences } from "./entity-ranges.js";
import { unitToPointIndex } from "./span-contract.js";

export function isRestoredDoc(doc) {
  return doc?.sourceFile?.type === "restore-preview" || doc?.kind === "restored";
}

export function isScratchRestore(doc) {
  return Boolean(isRestoredDoc(doc) && doc?.sourceFile?.scratch);
}

// The left pane of an Office restore preview shows the uploaded draft, but only the restored file
// is uploaded as the document. These fields ride along with its first save so a reload can still
// draw the draft.
export function restoreDraftFields(restoreState, payload, { excel = false, pdf = false, text = false } = {}) {
  if (pdf || text || !restoreState?.docxBase64) return null;
  const fields = { redactedName: restoreState.docxName, redactedBase64: restoreState.docxBase64 };
  if (excel && payload?.workbook) fields.workbook = payload.workbook;
  if (excel && payload?.restored_workbook) fields.redactedWorkbook = payload.restored_workbook;
  return fields;
}

export function isCompleteRestorePayload(payload) {
  return Boolean(
    payload?.applied
    && payload?.complete === true
    && Number(payload?.unmatched_count || 0) === 0
  );
}

export function canAcceptRestorePayload(payload) {
  return Boolean(payload?.applied || Number(payload?.applied_count || 0) > 0);
}

export function describeIncompleteRestore(payload, fileName = "") {
  const name = String(fileName || "").trim();
  const unmatched = Number(payload?.unmatched_count || 0);
  if (unmatched > 0) {
    return name
      ? `「${name}」中有 ${unmatched} 处脱敏字段不在当前账号记录中，请检查文件是否为当前账号生成的脱敏稿`
      : `文中有 ${unmatched} 处脱敏字段不在当前账号记录中，请检查文件是否为当前账号生成的脱敏稿`;
  }
  if (!payload?.applied && Number(payload?.placeholder_count || 0) === 0) {
    return name
      ? `「${name}」中未检测到脱敏字段，请检查文件是否为未脱敏原件或不可还原文件`
      : "文中未检测到脱敏字段，请检查文件是否为未脱敏原件或不可还原文件";
  }
  return "文中未检测到可还原的脱敏字段，请检查文件是否为可还原的脱敏稿";
}

export function restoredDownloadFor(doc) {
  if (!isRestoredDoc(doc)) return null;
  const file = doc?.sourceFile || {};
  if (isScratchRestore(doc)) {
    const restoredText = String(doc?.redactedText || "");
    const inputText = String(doc?.sourceText || "");
    if (!restoredText.trim() || restoredText === inputText) return null;
    const stem = String(file.name || doc?.name || "可编辑脱敏稿").replace(/\.[^.]+$/, "").replace(/_还原$/, "");
    const bytes = new TextEncoder().encode(restoredText);
    let binary = "";
    for (let i = 0; i < bytes.length; i += 1) binary += String.fromCharCode(bytes[i]);
    return {
      name: file.restoredName || `${stem}_还原.txt`,
      base64: btoa(binary),
    };
  }
  const base64 = file.restoredBase64
    || (file.canonicalRestored === true ? file.originalBase64 : "")
    || "";
  if (!base64 && doc?.id && !String(doc.id).startsWith("doc_")) {
    return {
      name: file.restoredName || doc?.name || "还原稿",
      endpoint: `/api/documents/${encodeURIComponent(doc.id)}/file`,
    };
  }
  if (!base64 && doc?.parent_id && !String(doc.parent_id).startsWith("doc_")) {
    return {
      name: file.restoredName || doc?.name || "还原稿",
      endpoint: `/api/documents/${encodeURIComponent(doc.parent_id)}/file`,
    };
  }
  if (!base64) return null;
  return {
    name: file.restoredName || doc?.name || "还原稿",
    base64,
  };
}

export function restoreTextWithMap(redactedText, map) {
  const text = String(redactedText || "");
  const items = Array.isArray(map?.items) ? map.items : [];
  if (!text || !items.length) return text;
  const sorted = [...items]
    .filter((item) => item && item.confirmed !== false && item.redacted_text && item.original_text && item.redacted_text !== item.original_text)
    .sort((a, b) => (Number(a.start) || 0) - (Number(b.start) || 0));
  if (!sorted.length) return text;
  const byToken = new Map();
  for (const item of sorted) {
    const token = String(item.redacted_text);
    const list = byToken.get(token) || [];
    list.push(String(item.original_text));
    byToken.set(token, list);
  }
  const ambiguousTokens = new Set();
  for (const [token, values] of byToken.entries()) {
    const distinct = new Set(values.map((v) => v.replace(/\s+/g, "")));
    if (distinct.size > 1) ambiguousTokens.add(token);
  }
  const tokens = [...byToken.keys()].filter((t) => !ambiguousTokens.has(t)).sort((a, b) => b.length - a.length);
  if (!tokens.length) return text;
  const escaped = tokens.map((token) => token.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
  const pattern = new RegExp(escaped.join("|"), "g");
  const cursors = new Map();
  return text.replace(pattern, (matched) => {
    const values = byToken.get(matched);
    if (!values?.length) return matched;
    const idx = cursors.get(matched) || 0;
    cursors.set(matched, idx + 1);
    return idx < values.length ? values[idx] : values[values.length - 1];
  });
}

export function buildAppliedRestoreMap(redactedText, map) {
  const text = String(redactedText || "");
  const items = Array.isArray(map?.items) ? map.items : [];
  if (!text || !items.length) return { ...(map || {}), items: [], statistics: { total: 0 } };
  const sorted = [...items]
    .filter((item) => item && item.confirmed !== false && item.redacted_text && item.original_text && item.redacted_text !== item.original_text)
    .sort((a, b) => (Number(a.start) || 0) - (Number(b.start) || 0));
  if (!sorted.length) return { ...(map || {}), items: [], statistics: { total: 0 } };
  const byToken = new Map();
  for (const item of sorted) {
    const token = String(item.redacted_text);
    const list = byToken.get(token) || [];
    list.push(item);
    byToken.set(token, list);
  }
  const ambiguousTokens = new Set();
  for (const [token, candidates] of byToken.entries()) {
    const distinct = new Set(candidates.map((c) => String(c.original_text || "").replace(/\s+/g, "")));
    if (distinct.size > 1) ambiguousTokens.add(token);
  }
  const tokens = [...byToken.keys()].filter((t) => !ambiguousTokens.has(t)).sort((a, b) => b.length - a.length);
  if (!tokens.length) return { ...(map || {}), items: [], statistics: { total: 0 } };
  const escaped = tokens.map((token) => token.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
  const pattern = new RegExp(escaped.join("|"), "g");
  const toPoint = unitToPointIndex(text);
  const cursors = new Map();
  const usedIds = new Set();
  const found = [];
  const statistics = { total: 0 };
  let match;
  while ((match = pattern.exec(text)) !== null) {
    const matched = match[0];
    const candidates = byToken.get(matched);
    if (!candidates?.length) continue;
    const idx = cursors.get(matched) || 0;
    cursors.set(matched, idx + 1);
    const baseItem = idx < candidates.length ? candidates[idx] : candidates[candidates.length - 1];
    let itemId = String(baseItem.id || `RESTORE_${found.length + 1}`);
    if (usedIds.has(itemId)) itemId = `${itemId}_${idx + 1}`;
    usedIds.add(itemId);
    found.push({
      ...baseItem,
      id: itemId,
      redacted_text: matched,
      start: toPoint(match.index),
      end: toPoint(match.index + matched.length),
    });
    statistics.total += 1;
    if (baseItem.entity_type) {
      const prevCount = Object.hasOwn(statistics, baseItem.entity_type)
        ? Number(statistics[baseItem.entity_type]) || 0
        : 0;
      statistics[baseItem.entity_type] = prevCount + 1;
    }
  }
  return { ...(map || {}), items: found, statistics };
}

export function restoreMapForOpenDoc(doc) {
  if (!doc || isRestoredDoc(doc)) return null;
  const map = doc.redactionMap || doc.redaction_map;
  if (!map?.items?.length || map.restorable === false) return null;
  return map;
}

// Black-box and asterisk output cannot be read back; placeholder documents remain
// restorable even when they also contain seal/logo regions.
export function restorableMap(doc) {
  const map = restoreMapForOpenDoc(doc);
  if (!map) return null;
  if (map.redaction_mode && map.redaction_mode !== "placeholder") return null;
  return map;
}

// Restoration reads every placeholder the account issued, so the user never picks a map; this
// is only the document sent along with the request: a filename-matched one, the open one, else the newest restorable.
export function defaultRestoreSource(activeDoc, documents = [], uploadFileName = "") {
  const list = (Array.isArray(documents) ? documents : []).filter(
    (doc) => (doc?.project_id || null) === (activeDoc?.project_id || null)
  );
  if (uploadFileName) {
    for (let index = list.length - 1; index >= 0; index -= 1) {
      const doc = list[index];
      if (!doc || doc.isDraft) continue;
      const map = restorableMap(doc);
      if (
        map
        && (
          namesRelated(doc.name, uploadFileName)
          || namesRelated(doc.sourceFile?.name, uploadFileName)
          || namesRelated(doc.sourceFile?.redactedName, uploadFileName)
        )
      ) {
        return { doc, map };
      }
    }
  }
  const resolved = resolveRestoreSource(activeDoc, list);
  if (resolved && restorableMap(resolved.doc)) return resolved;
  for (let index = list.length - 1; index >= 0; index -= 1) {
    const doc = list[index];
    if (doc?.isDraft) continue;
    const map = restorableMap(doc);
    if (map) return { doc, map };
  }
  return null;
}

// The restored file is filed under the document whose placeholders it used most.
export function bestRestoreParent(appliedMap, documents = [], fallbackId = null) {
  const used = new Set((appliedMap?.items || []).map((item) => item?.redacted_text).filter(Boolean));
  let best = { id: fallbackId, hits: 0 };
  if (!used.size) return best.id;
  const list = Array.isArray(documents) ? documents : [];
  const fallback = list.find((doc) => doc.id === fallbackId);
  for (const doc of list) {
    if (fallback && (doc?.project_id || null) !== (fallback.project_id || null)) continue;
    const map = restorableMap(doc);
    if (!map) continue;
    const hits = new Set(map.items.map((item) => item?.redacted_text).filter((token) => used.has(token))).size;
    if (hits > best.hits) best = { id: doc.id, hits };
  }
  return best.id;
}

export function resolveRestoreSource(activeDoc, documents = []) {
  const list = Array.isArray(documents) ? documents : [];
  if (!activeDoc?.isDraft) {
    const activeMap = restoreMapForOpenDoc(activeDoc);
    if (activeMap) return { doc: activeDoc, map: activeMap };
  }
  if (isRestoredDoc(activeDoc) && activeDoc?.parent_id) {
    const parent = list.find((item) => item.id === activeDoc.parent_id && !item?.isDraft
      && (item.project_id || null) === (activeDoc.project_id || null));
    const parentMap = restoreMapForOpenDoc(parent);
    if (parentMap) return { doc: parent, map: parentMap };
  }
  return null;
}

export function showRestoredContent({ isRestorePreview, redactionMap }) {
  return Boolean(isRestorePreview || redactionMap);
}

export function namesRelated(left, right) {
  const a = String(left || "").trim();
  const b = String(right || "").trim();
  if (!a || !b) return false;
  if (a === b) return true;
  const cleanStem = (name) =>
    name
      .replace(/\.[^.]+$/, "")
      .replace(/\s*\(\d+\)\s*$/, "")
      .replace(/(?:[-_\s]+(?:占位符脱敏|星号脱敏|涂黑|脱敏稿|脱敏版|还原稿|还原版|脱敏|还原|restored|redacted))+(?:_\d+)?(?:\s*\(\d+\))?$/i, "")
      .trim()
      .toLowerCase();
  const sa = cleanStem(a);
  const sb = cleanStem(b);
  if (!sa || !sb) return false;
  return sa === sb;
}

export function locateHighlightRanges(text, items, field) {
  return pairQueryOccurrences(text, items, (item) => item?.[field]);
}

export function reuseSessionRestorePdfs(nextState, sourceFile) {
  if (!sourceFile?.previewPdf || !sourceFile.redactedPreviewPdf) return null;
  const uploaded = String(nextState.docxBase64 || "");
  const sameExport = Boolean(uploaded && sourceFile.redactedBase64 && uploaded === sourceFile.redactedBase64);
  const sameName = namesRelated(sourceFile.redactedName, nextState.docxName)
    || namesRelated(nextState.redactionMap?.source_file, sourceFile.name)
    || namesRelated(nextState.redactionMap?.source_file, nextState.docxName);
  if (!sameExport && !sameName) return null;
  return {
    previewPdf: sourceFile.redactedPreviewPdf,
    redactedPreviewPdf: sourceFile.previewPdf,
  };
}
