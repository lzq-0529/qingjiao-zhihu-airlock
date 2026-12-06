export function reviewRevision(redactionMap) {
  const value = Number(redactionMap?.review_revision);
  return Number.isFinite(value) ? Math.max(0, value) : 0;
}

function bumpReviewMap(redactionMap, items = redactionMap?.items || []) {
  if (!redactionMap) return redactionMap;
  return {
    ...redactionMap,
    items,
    review_revision: reviewRevision(redactionMap) + 1,
  };
}

export function reviewHintsPatch(doc, nextHints) {
  return {
    hints: nextHints,
    redactionMap: bumpReviewMap(doc?.redactionMap),
  };
}

export function confirmAllReviewPatch(doc) {
  const items = (doc?.redactionMap?.items || []).map((item) => ({ ...item, confirmed: true }));
  return {
    redactionMap: bumpReviewMap(doc?.redactionMap, items),
    hints: (doc?.hints || []).map((item) => ({ ...item, confirmed: true })),
  };
}

// baseRevision is the review revision when the recognition was requested: a fresh
// recognition starts at revision 0, so only edits made while it ran keep the
// current map. Without it, the incoming map's own revision is the reference.
export function recognitionReviewPatch(doc, payload, baseRevision) {
  const currentMap = doc?.redactionMap || null;
  const incomingMap = payload?.redaction_map || null;
  const sameSource =
    !currentMap?.source_digest
    || !incomingMap?.source_digest
    || currentMap.source_digest === incomingMap.source_digest;
  const stale = Boolean(
    sameSource
    && currentMap
    && incomingMap
    && reviewRevision(currentMap) > (baseRevision ?? reviewRevision(incomingMap))
  );
  const redactionMap = stale ? currentMap : incomingMap || currentMap;
  const hints = stale
    ? doc?.hints || []
    : Array.isArray(payload?.redaction_hints)
      ? payload.redaction_hints
      : doc?.hints || [];
  const selectedId = stale
    ? doc?.selectedId || redactionMap?.items?.[0]?.id || hints[0]?.id || null
    : redactionMap?.items?.[0]?.id || hints[0]?.id || null;
  return { redactionMap, hints, selectedId };
}
