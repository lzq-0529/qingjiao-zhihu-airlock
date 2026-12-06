import test from "node:test";
import assert from "node:assert/strict";

import { pdfRegionPreviewIsCurrent } from "./pdf-render-state.js";

const map = {
  review_revision: 3,
  regions: [{ id: "seal", confirmed: true }],
};

test("a PDF region decision requires a preview rendered from the same map revision", () => {
  assert.equal(pdfRegionPreviewIsCurrent({}, map), false);
  assert.equal(
    pdfRegionPreviewIsCurrent({ renderedMapRevision: 2 }, map),
    false
  );
  assert.equal(
    pdfRegionPreviewIsCurrent({ renderedMapRevision: 3 }, map),
    true
  );
});

test("cancelling a region also invalidates the previously blackened preview", () => {
  assert.equal(
    pdfRegionPreviewIsCurrent(
      { renderedMapRevision: 3 },
      {
        review_revision: 4,
        regions: [{ id: "seal", confirmed: false, redaction_disabled: true }],
      }
    ),
    false
  );
});

test("maps without applied regions do not invalidate an existing PDF preview", () => {
  assert.equal(
    pdfRegionPreviewIsCurrent({}, { ...map, regions: [] }),
    true
  );
});
