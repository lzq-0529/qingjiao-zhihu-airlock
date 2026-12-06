export const DEFAULT_LIST_PAGE_SIZE = 10;

export function filterRedactionList(items, { query = "", status = "all", entityType = "all", getTypeLabel = null } = {}) {
  const list = Array.isArray(items) ? items : [];
  const rawNeedle = String(query || "").trim().toLowerCase();
  const foldedNeedle = normalizeEntryKey(query);
  const typeSet =
    Array.isArray(entityType) || entityType instanceof Set
      ? new Set([...entityType].filter((t) => t && t !== "all"))
      : entityType && entityType !== "all"
        ? new Set([entityType])
        : null;
  return list.filter((item) => {
    if (!item) return false;
    const enabled = item.enabled !== false;
    if (status === "enabled" && !enabled) return false;
    if (status === "disabled" && enabled) return false;
    if (typeSet && typeSet.size > 0 && !typeSet.has(item.entity_type)) {
      return false;
    }
    if (!rawNeedle && !foldedNeedle) return true;
    const typeLabel = item.field_name || (getTypeLabel && item.entity_type ? getTypeLabel(item.entity_type) : "") || item.entity_type || "";
    const rawHaystack = `${item.value || ""} ${typeLabel} ${item.note || ""}`;
    if (rawNeedle && rawHaystack.toLowerCase().includes(rawNeedle)) return true;
    if (foldedNeedle && normalizeEntryKey(rawHaystack).includes(foldedNeedle)) return true;
    return false;
  });
}

export function paginateRedactionList(items, page = 1, pageSize = DEFAULT_LIST_PAGE_SIZE) {
  const list = Array.isArray(items) ? items : [];
  const size = Math.max(1, Number(pageSize) || DEFAULT_LIST_PAGE_SIZE);
  const total = list.length;
  const pageCount = Math.max(1, Math.ceil(total / size));
  const currentPage = Math.min(Math.max(1, Number(page) || 1), pageCount);
  const start = (currentPage - 1) * size;
  return {
    items: list.slice(start, start + size),
    currentPage,
    pageCount,
    total,
    pageSize: size,
  };
}

export function countListStats(items) {
  const list = Array.isArray(items) ? items : [];
  let enabled = 0;
  let disabled = 0;
  for (const item of list) {
    if (item && item.enabled !== false) enabled += 1;
    else if (item) disabled += 1;
  }
  return {
    total: list.length,
    enabled,
    disabled,
  };
}

export function togglePageSelection(selectedSet, pageItems) {
  const next = new Set(selectedSet);
  const ids = (Array.isArray(pageItems) ? pageItems : []).map((item) => item?.id).filter(Boolean);
  if (!ids.length) return next;
  const allSelected = ids.every((id) => next.has(id));
  if (allSelected) {
    for (const id of ids) next.delete(id);
  } else {
    for (const id of ids) next.add(id);
  }
  return next;
}

export function splitDraftRowValues(raw) {
  return String(raw || "")
    .split(/\r?\n|[,，;；]+/)
    .map((part) => part.trim())
    .filter(Boolean);
}

export function expandDraftRowsToEntries(rows, defaultEntityType = "ORGANIZATION") {
  const list = Array.isArray(rows) ? rows : [];
  const seen = new Set();
  const entries = [];
  for (const row of list) {
    if (!row) continue;
    const rawValues = splitDraftRowValues(row.value);
    const entityType = String(row.entityType || defaultEntityType).trim() || defaultEntityType;
    const note = String(row.note || "").trim();
    for (const value of rawValues) {
      const key = `${normalizeEntryKey(value)}::${entityType}`;
      if (seen.has(key)) continue;
      seen.add(key);
      entries.push({
        value,
        entity_type: entityType,
        note,
      });
    }
  }
  return entries;
}

export function normalizeEntryKey(value) {
  return String(value || "")
    .replace(/[\u00ad\u200b\u200c\u200e\u200f\u202a-\u202e\u2060-\u206f\ufeff]+/g, "")
    .normalize("NFKC")
    .trim()
    .toLowerCase()
    .replace(/(?:(?<=[^\x00-\x7f])\s+|\s+(?=[^\x00-\x7f])|(?<=[()[\]:,])\s+|\s+(?=[()[\]:,])|\r?\n\s*)/g, "")
    .replace(/\s+/g, " ")
    .trim();
}

export function diagnoseDraftRows(
  rows,
  {
    currentList = [],
    oppositeList = [],
    defaultEntityType = "ORGANIZATION",
    oppositeDefaultType = "PERSON",
    getTypeLabel = (t) => t,
  } = {},
) {
  const list = Array.isArray(rows) ? rows : [];
  const seenInBatch = new Map();
  return list.map((row, idx) => {
    const rowIndex = idx + 1;
    const terms = splitDraftRowValues(row?.value);
    const entityType = String(row?.entityType || defaultEntityType).trim() || defaultEntityType;
    const typeLabel = getTypeLabel(entityType) || entityType;
    const issues = [];
    const seenInRow = new Set();

    for (const term of terms) {
      const norm = normalizeEntryKey(term);
      if (!norm || seenInRow.has(norm)) continue;
      seenInRow.add(norm);
      const pairKey = `${norm}::${entityType}`;

      if (seenInBatch.has(pairKey)) {
        issues.push({
          kind: "batch-duplicate",
          level: "error",
          blocking: true,
          term,
          entityType,
          typeLabel,
          prevRowIndex: seenInBatch.get(pairKey),
        });
        continue;
      }
      seenInBatch.set(pairKey, rowIndex);

      const oppMatches = (oppositeList || []).filter(
        (opp) => opp && normalizeEntryKey(opp.value) === norm,
      );
      const oppSameType = oppMatches.find(
        (opp) => (opp.entity_type || oppositeDefaultType) === entityType,
      );
      if (oppSameType) {
        issues.push({
          kind: "opposite-same-type",
          level: "error",
          blocking: true,
          term,
          entityType,
          typeLabel,
          oppositeItem: oppSameType,
        });
        continue;
      }

      if (oppMatches.length > 0) {
        const oppDiff = oppMatches[0];
        const oppType = oppDiff.entity_type || oppositeDefaultType;
        const oppTypeLabel = oppDiff.field_name || getTypeLabel(oppType) || oppType;
        if (row?.allowCrossType) {
          issues.push({
            kind: "opposite-diff-type-confirmed",
            level: "ok",
            blocking: false,
            term,
            entityType,
            typeLabel,
            oppositeType: oppType,
            oppositeTypeLabel: oppTypeLabel,
            oppositeItem: oppDiff,
          });
        } else {
          issues.push({
            kind: "opposite-diff-type",
            level: "warning",
            blocking: true,
            term,
            entityType,
            typeLabel,
            oppositeType: oppType,
            oppositeTypeLabel: oppTypeLabel,
            oppositeItem: oppDiff,
          });
          continue;
        }
      }

      const curMatches = (currentList || []).filter(
        (cur) => cur && normalizeEntryKey(cur.value) === norm,
      );
      const curSameType = curMatches.find(
        (cur) => (cur.entity_type || defaultEntityType) === entityType,
      );
      if (curSameType) {
        issues.push({
          kind: "same-list-same-type",
          level: "info",
          blocking: false,
          term,
          entityType,
          typeLabel,
        });
      } else if (curMatches.length > 0) {
        const curDiff = curMatches[0];
        const curType = curDiff.entity_type || defaultEntityType;
        const existingTypeLabel = curDiff.field_name || getTypeLabel(curType) || curType;
        issues.push({
          kind: "same-list-diff-type",
          level: "info",
          blocking: false,
          term,
          entityType,
          typeLabel,
          existingTypeLabel,
        });
      }
    }

    return {
      rowId: row?.id,
      rowIndex,
      terms,
      entityType,
      typeLabel,
      issues,
      hasBlocking: issues.some((issue) => issue.blocking),
    };
  });
}

export function mergeSavedEntries(currentList, savedItems) {
  const existing = Array.isArray(currentList) ? currentList : [];
  const incoming = Array.isArray(savedItems) ? savedItems : [];
  if (!incoming.length) return existing;
  const incomingIds = new Set(incoming.map((item) => item?.id).filter(Boolean));
  const incomingPairs = new Set(
    incoming
      .map((item) => {
        const k = normalizeEntryKey(item?.value);
        return k ? `${k}::${item?.entity_type || ""}` : "";
      })
      .filter(Boolean),
  );
  const rest = existing.filter((item) => {
    if (!item) return false;
    if (incomingIds.has(item.id)) return false;
    const k = normalizeEntryKey(item.value);
    if (incomingPairs.has(`${k}::${item.entity_type || ""}`) || incomingPairs.has(`${k}::`)) {
      return false;
    }
    return true;
  });
  return [...incoming, ...rest];
}

export function disableConflictingEntries(currentList, savedItems) {
  const existing = Array.isArray(currentList) ? currentList : [];
  const incoming = Array.isArray(savedItems) ? savedItems : [];
  if (!incoming.length || !existing.length) return existing;
  let changed = false;
  const next = existing.map((item) => {
    if (!item || item.enabled === false) return item;
    const itemKey = normalizeEntryKey(item.value);
    const hasSameTypeConflict = incoming.some((inc) => {
      if (!inc || normalizeEntryKey(inc.value) !== itemKey) return false;
      if (!inc.entity_type || !item.entity_type) return true;
      return inc.entity_type === item.entity_type;
    });
    if (hasSameTypeConflict) {
      changed = true;
      return { ...item, enabled: false };
    }
    return item;
  });
  return changed ? next : existing;
}

export function removeConflictingEntries(currentList, savedItems) {
  const existing = Array.isArray(currentList) ? currentList : [];
  const incoming = Array.isArray(savedItems) ? savedItems : [];
  if (!incoming.length || !existing.length) return existing;
  const next = existing.filter((item) => {
    if (!item) return false;
    const itemKey = normalizeEntryKey(item.value);
    const hasConflict = incoming.some((inc) => {
      if (!inc || normalizeEntryKey(inc.value) !== itemKey) return false;
      if (!inc.entity_type || !item.entity_type) return true;
      return inc.entity_type === item.entity_type;
    });
    return !hasConflict;
  });
  return next.length === existing.length ? existing : next;
}

export function applyBulkEntries(currentList, ids, action) {
  const existing = Array.isArray(currentList) ? currentList : [];
  const idSet = new Set(Array.isArray(ids) ? ids : []);
  if (!idSet.size) return existing;
  if (action === "delete") {
    return existing.filter((item) => item && !idSet.has(item.id));
  }
  const enabled = action === "enable";
  return existing.map((item) => (item && idSet.has(item.id) ? { ...item, enabled } : item));
}
