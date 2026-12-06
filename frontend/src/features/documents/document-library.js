import { getJson } from "../../app/api.js";

// The redact workbench and the chat workspace stay mounted together and both
// want the file list, so switching between them used to re-query on every
// mount. One in-flight request is shared; writers invalidate it.
let cache = null;
let inFlight = null;

export function loadDocumentList({ force = false } = {}) {
  if (!force && cache) return Promise.resolve(cache);
  if (!force && inFlight) return inFlight;
  inFlight = getJson("/api/documents")
    .then((data) => {
      cache = data.items || [];
      return cache;
    })
    .finally(() => {
      inFlight = null;
    });
  return inFlight;
}

export function invalidateDocumentList() {
  cache = null;
}

export function resetDocumentLibrary() {
  cache = null;
  inFlight = null;
}
