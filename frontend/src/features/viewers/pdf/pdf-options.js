// Keep PDF.js resources local and version-aligned with its installed worker.
export function pdfResourceOptions(base = "/pdfjs/") {
  return {cMapUrl: `${base}cmaps/`, cMapPacked: true,
    standardFontDataUrl: `${base}standard_fonts/`, wasmUrl: `${base}wasm/`};
}
