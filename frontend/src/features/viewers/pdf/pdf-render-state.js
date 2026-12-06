export function pdfRegionPreviewIsCurrent(sourceFile, redactionMap) {
  const hasRegionDecision = Boolean(
    (redactionMap?.regions || []).length
    || (redactionMap?.region_exclusions || []).length
  );
  if (!hasRegionDecision) return true;

  const rawRenderedRevision = sourceFile?.renderedMapRevision;
  const renderedRevision = Number(rawRenderedRevision);
  const mapRevision = Number(redactionMap?.review_revision) || 0;
  return (
    rawRenderedRevision !== null
    && rawRenderedRevision !== undefined
    && Number.isFinite(renderedRevision)
    && renderedRevision === mapRevision
  );
}
