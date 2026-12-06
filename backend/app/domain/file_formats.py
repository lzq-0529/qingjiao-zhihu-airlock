"""Canonical registry of supported document and image file extensions."""

from __future__ import annotations

WORD_SUFFIXES: tuple[str, ...] = (".doc", ".docx", ".odt", ".rtf", ".wps")
EXCEL_SUFFIXES: tuple[str, ...] = (".xls", ".xlsx", ".ods", ".csv", ".tsv", ".et")
PPT_SUFFIXES: tuple[str, ...] = (".ppt", ".pptx", ".odp", ".dps")
PDF_SUFFIXES: tuple[str, ...] = (".pdf",)
TEXT_SUFFIXES: tuple[str, ...] = (".txt", ".md", ".markdown")
IMAGE_SUFFIXES: tuple[str, ...] = (
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".webp",
    ".bmp",
    ".tif",
    ".tiff",
)

SUPPORTED_SUFFIXES: set[str] = set(
    WORD_SUFFIXES
    + EXCEL_SUFFIXES
    + PPT_SUFFIXES
    + PDF_SUFFIXES
    + TEXT_SUFFIXES
    + IMAGE_SUFFIXES
)

SUPPORTED_BATCH_SUFFIXES: set[str] = {
    ".pdf",
    ".doc",
    ".docx",
    ".xls",
    ".xlsx",
    ".txt",
    ".md",
}

OFFICE_PREVIEW_SUFFIXES: frozenset[str] = frozenset(
    {
        ".docx",
        ".doc",
        ".odt",
        ".rtf",
        ".wps",
        ".pptx",
        ".ppt",
        ".odp",
        ".xlsx",
        ".xls",
        ".ods",
        ".csv",
    }
)


def classify_file_kind(name: str) -> str:
    lower = str(name or "").lower()
    if lower.endswith(WORD_SUFFIXES):
        return "docx"
    if lower.endswith(EXCEL_SUFFIXES):
        return "xlsx"
    if lower.endswith(PPT_SUFFIXES):
        return "pptx"
    if lower.endswith(PDF_SUFFIXES):
        return "pdf"
    if lower.endswith(IMAGE_SUFFIXES):
        return "image"
    return "text"
