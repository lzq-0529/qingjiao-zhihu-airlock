from __future__ import annotations

import copy
import json
import re
import shutil
import zipfile
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Iterable, Literal
from xml.etree import ElementTree as ET

from ...domain.highlight_palette import highlight_fill
from ...domain.models import EntityItem, RedactionMap
from ..office.office_media_ocr import (
    MEDIA_MAP_FILENAME,
    MediaTextSegment,
    extract_media_ocr_for_part,
    ocr_image_bytes,
    read_media_manifest,
    redact_docx_region_media,
    referenced_media_paths,
    render_highlighted_media,
    render_redacted_media,
    restore_redacted_media,
)
from ..office.office_scrub import scrub_office_package
from ..office.ooxml_xml import serialize_part
from ...domain.redaction_mode import normalize_mode, render_text, rendered_items, rendered_replacements
from ...recognition.ner.pipeline import ConfiguredNERRecognizer, configured_ner_supported_types
from ...recognition.redactor import (
    detect_empty_field_hints,
    detect_entities,
    normalize_entity_types,
    redact_text_with_items,
)
from ...domain.lexicon import token_aliases
from ...domain.restorer import token_replacements_from_map

WORD_DOCUMENT_XML = "word/document.xml"
WORD_NAMESPACE = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
MC_NAMESPACE = "http://schemas.openxmlformats.org/markup-compatibility/2006"
MC_FALLBACK_TAG = f"{{{MC_NAMESPACE}}}Fallback"
TEXT_TAG = f"{{{WORD_NAMESPACE}}}t"
PARAGRAPH_TAG = f"{{{WORD_NAMESPACE}}}p"
BODY_TAG = f"{{{WORD_NAMESPACE}}}body"
TABLE_TAG = f"{{{WORD_NAMESPACE}}}tbl"
TABLE_ROW_TAG = f"{{{WORD_NAMESPACE}}}tr"
TABLE_CELL_TAG = f"{{{WORD_NAMESPACE}}}tc"
CONTENT_CONTROL_TAG = f"{{{WORD_NAMESPACE}}}sdt"
CONTROL_CONTENT_TAG = f"{{{WORD_NAMESPACE}}}sdtContent"
RUN_TAG = f"{{{WORD_NAMESPACE}}}r"
RUN_PROPS_TAG = f"{{{WORD_NAMESPACE}}}rPr"
PARAGRAPH_PROPS_TAG = f"{{{WORD_NAMESPACE}}}pPr"
PARAGRAPH_STYLE_TAG = f"{{{WORD_NAMESPACE}}}pStyle"
NUMBERING_PROPS_TAG = f"{{{WORD_NAMESPACE}}}numPr"
BOLD_TAG = f"{{{WORD_NAMESPACE}}}b"
ITALIC_TAG = f"{{{WORD_NAMESPACE}}}i"
UNDERLINE_TAG = f"{{{WORD_NAMESPACE}}}u"
BREAK_TAG = f"{{{WORD_NAMESPACE}}}br"
TAB_TAG = f"{{{WORD_NAMESPACE}}}tab"
HIGHLIGHT_TAG = f"{{{WORD_NAMESPACE}}}highlight"
SHADING_TAG = f"{{{WORD_NAMESPACE}}}shd"
XML_SPACE = "{http://www.w3.org/XML/1998/namespace}space"
VALUE_ATTR = f"{{{WORD_NAMESPACE}}}val"
COLOR_ATTR = f"{{{WORD_NAMESPACE}}}color"
FILL_ATTR = f"{{{WORD_NAMESPACE}}}fill"


ET.register_namespace("w", WORD_NAMESPACE)


@dataclass(frozen=True)
class TextSegment:
    node: ET.Element | None
    text: str


@dataclass(frozen=True)
class TextBlock:
    kind: str
    start: int
    end: int
    role: str | None = None


@dataclass
class DocxTextLayout:
    segments: list[TextSegment]
    blocks: list[TextBlock]
    media_segments: tuple[MediaTextSegment, ...] = ()
    table_controls_start: int | None = None
    _text_cache: str | None = None

    @property
    def text(self) -> str:
        cached = self._text_cache
        if cached is None:
            cached = "".join(segment.text for segment in self.segments)
            self._text_cache = cached
        return cached


_GENERATED_TOKEN_PATTERN = re.compile(r"^(?:【[^【】]+\d+】|\{\{[^{}\r\n]+?\d+\}\})$")
_REDACTABLE_WORD_PART_PATTERN = re.compile(
    r"^word/(?:document|header\d+|footer\d+|footnotes|endnotes|comments)\.xml$"
)
_ROLE_ENTITY_TYPES = {"LOCATION", "PERSON", "PHONE"}
_PARTY_COLUMN_KEYWORDS: tuple[tuple[str, str], ...] = (
    ("甲方", "甲方"),
    ("买方", "甲方"),
    ("发包人", "甲方"),
    ("委托方", "甲方"),
    ("乙方", "乙方"),
    ("卖方", "乙方"),
    ("承包人", "乙方"),
    ("受托方", "乙方"),
)


def extract_docx_text(input_path: Path) -> str:
    root = _read_document_root(input_path)
    layout = _build_docx_text_layout_from_roots([root], table_control_order="document")
    return _layout_to_extract_text(layout)


def extract_docx_redaction_text(input_path: Path, *, legacy_table_layout: bool = False) -> str:
    roots = _read_redactable_roots(input_path)
    return _build_docx_text_layout_from_roots(
        roots.values(), input_path=input_path, part_names=roots.keys(),
        table_control_order="legacy" if legacy_table_layout else "review",
    ).text


def extract_docx_markdown(input_path: Path) -> str:
    """Convert the main Word body to readable Markdown.

    This is intentionally conservative: it preserves common authoring
    structure without trying to round-trip the full Word layout model.
    """
    root = _read_document_root(input_path)
    body = root.find(f".//{BODY_TAG}")
    if body is None:
        return extract_docx_text(input_path)

    blocks: list[str] = []
    for child in _word_children(body):
        if child.tag == PARAGRAPH_TAG:
            markdown = _paragraph_to_markdown(child)
            if markdown:
                blocks.append(markdown)
        elif child.tag == TABLE_TAG:
            markdown = _table_to_markdown(child)
            if markdown:
                blocks.append(markdown)

    return "\n\n".join(blocks).strip()


def redact_docx(
    input_path: Path,
    output_path: Path,
    source_file: str | None = None,
    enable_raner: bool = False,
    profile: str | None = None,
    entity_types: object | None = None,
    redaction_mode: str = "placeholder",
    *,
    return_details: bool = False,
    write_output: bool = True,
) -> RedactionMap | tuple[RedactionMap, str, str, list[EntityItem]]:
    roots = _read_redactable_roots(input_path)
    layout = _build_docx_text_layout_from_roots(
        roots.values(), input_path=input_path, part_names=roots.keys()
    )
    flat_text = layout.text
    items = _detect_docx_items(
        flat_text,
        layout.blocks,
        enable_raner=enable_raner,
        entity_types=entity_types,
    )
    _, redaction_map = redact_text_with_items(
        flat_text,
        items,
        source_file=source_file or str(input_path),
        merge_contract_fields=False,
        profile=profile,
        entity_types=entity_types,
        pure_model=bool(enable_raner),
    )
    redaction_map.redaction_mode = normalize_mode(redaction_mode)
    if not write_output:
        if return_details:
            hints = _detect_docx_empty_field_hints(layout)
            redacted_text = render_text(
                flat_text, redaction_map.items, redaction_map.redaction_mode
            )
            return redaction_map, flat_text, redacted_text, hints
        return redaction_map
    rendered = rendered_items(redaction_map.items, redaction_map.redaction_mode)
    replacements = [
        (item.start, item.end, item.redacted_text)
        for item in rendered
    ]
    _replace_text_nodes(layout.segments, replacements)
    _sync_fallback_trees(
        roots.values(),
        [(item.original_text, item.redacted_text) for item in rendered if item.original_text and item.redacted_text],
    )
    extra_files = _redact_docx_media_segments(
        input_path, layout, replacements, redaction_map
    )
    _write_docx_with_xml_parts(input_path, output_path, roots, extra_files=extra_files)
    scrub_office_package(output_path, redaction_map)

    if return_details:
        hints = _detect_docx_empty_field_hints(layout)
        # Recompute redacted text directly from mutated layout segments when no media/revisions changed it;
        # fallback to reading output_path only if scrub modified revisions.
        redacted_text = "".join(
            (seg.node.text or "") if seg.node is not None else seg.text
            for seg in layout.segments
        )
        return redaction_map, flat_text, redacted_text, hints
    return redaction_map


def detect_docx_empty_field_hints(input_path: Path) -> list[EntityItem]:
    roots = _read_redactable_roots(input_path)
    layout = _build_docx_text_layout_from_roots(
        roots.values(), input_path=input_path, part_names=roots.keys()
    )
    return _detect_docx_empty_field_hints(layout)


def restore_docx(input_path: Path, output_path: Path, redaction_map: RedactionMap) -> None:
    roots = _read_redactable_roots(input_path)
    layout = _build_docx_text_layout_from_roots(
        roots.values(), input_path=input_path, part_names=roots.keys()
    )
    replacements = token_replacements_from_map(layout.text, redaction_map)
    fallback_pairs = [
        (layout.text[start:end], replacement)
        for start, end, replacement in replacements
        if 0 <= start < end <= len(layout.text)
    ]
    _replace_text_nodes(layout.segments, replacements)
    _sync_fallback_trees(roots.values(), fallback_pairs)
    extra_files, exclude_files = _restore_docx_media_segments(input_path, layout, redaction_map)
    _write_docx_with_xml_parts(
        input_path, output_path, roots, extra_files=extra_files, exclude_files=exclude_files
    )


def highlight_docx(
    input_path: Path,
    output_path: Path,
    items: Iterable[EntityItem],
    *,
    side: str = "original",
) -> None:
    roots = _read_redactable_roots(input_path)
    layout = _build_docx_text_layout_from_roots(
        roots.values(), input_path=input_path, part_names=roots.keys()
    )
    applied = [
        item
        for item in items
        if (item.original_text or "").strip()
        and re.sub(r"\s+", "", item.original_text) != re.sub(r"\s+", "", item.redacted_text)
    ]
    if side == "redacted":
        ranges = _redacted_highlight_spans(layout.text, applied)
    else:
        ranges = [
            (item.start, item.end, item.entity_type)
            for item in applied
            if item.end > item.start >= 0
        ]
    _apply_run_highlights(roots.values(), layout.segments, ranges)
    _write_docx_with_xml_parts(input_path, output_path, roots)


def export_redacted_docx(
    input_path: Path, output_path: Path, redaction_map: RedactionMap, *, return_review_text: bool = False
) -> str | None:
    roots = _read_redactable_roots(input_path)
    layout = _build_docx_text_layout_from_roots(
        roots.values(), input_path=input_path, part_names=roots.keys()
    )
    replacements = rendered_replacements(layout.text, redaction_map)
    fallback_pairs = [
        (layout.text[start:end], replacement)
        for start, end, replacement in replacements
        if 0 <= start < end <= len(layout.text)
    ]
    _replace_text_nodes(layout.segments, replacements)
    _sync_fallback_trees(roots.values(), fallback_pairs)
    extra_files = _redact_docx_media_segments(
        input_path, layout, replacements, redaction_map
    )
    _write_docx_with_xml_parts(input_path, output_path, roots, extra_files=extra_files)
    scrub_office_package(output_path, redaction_map)
    if return_review_text:
        from ...domain.review_state import source_digest

        legacy = (
            layout.table_controls_start is not None
            and redaction_map.source_digest == source_digest(layout.text[:layout.table_controls_start])
        )
        return extract_docx_redaction_text(output_path, legacy_table_layout=legacy)
    return None


def _read_document_root(input_path: Path) -> ET.Element:
    try:
        with zipfile.ZipFile(input_path) as archive:
            document_xml = archive.read(WORD_DOCUMENT_XML)
        return ET.fromstring(document_xml)
    except (zipfile.BadZipFile, KeyError, ET.ParseError, EOFError, OSError) as exc:
        raise ValueError("无法读取 Word 文档：文件已损坏或不是有效的 .docx 格式") from exc


def _read_redactable_roots(input_path: Path) -> dict[str, ET.Element]:
    roots: dict[str, ET.Element] = {}
    try:
        with zipfile.ZipFile(input_path) as archive:
            for name in sorted(archive.namelist(), key=_word_part_sort_key):
                if _REDACTABLE_WORD_PART_PATTERN.fullmatch(name):
                    roots[name] = ET.fromstring(archive.read(name))
    except (zipfile.BadZipFile, KeyError, ET.ParseError, EOFError, OSError) as exc:
        raise ValueError("无法读取 Word 文档：文件已损坏或不是有效的 .docx 格式") from exc
    if WORD_DOCUMENT_XML not in roots:
        roots[WORD_DOCUMENT_XML] = _read_document_root(input_path)
    return roots


def _word_part_sort_key(name: str) -> tuple[int, str]:
    if name == WORD_DOCUMENT_XML:
        return (0, name)
    if re.fullmatch(r"word/header\d+\.xml", name):
        return (1, name)
    if re.fullmatch(r"word/footer\d+\.xml", name):
        return (2, name)
    if name == "word/footnotes.xml":
        return (3, name)
    if name == "word/endnotes.xml":
        return (4, name)
    if name == "word/comments.xml":
        return (5, name)
    return (9, name)


def _paragraph_to_markdown(paragraph: ET.Element) -> str:
    text = _paragraph_runs_to_markdown(paragraph).strip()
    if not text:
        return ""

    style = _paragraph_style(paragraph)
    heading_level = _heading_level(style)
    if heading_level:
        return f"{'#' * heading_level} {text}"

    if paragraph.find(f"./{PARAGRAPH_PROPS_TAG}/{NUMBERING_PROPS_TAG}") is not None:
        return f"- {text}"

    return text


def _paragraph_runs_to_markdown(paragraph: ET.Element) -> str:
    parts: list[str] = []
    for run in paragraph.iter(RUN_TAG):
        parts.append(_run_to_markdown(run))
    return "".join(parts)


def _run_to_markdown(run: ET.Element) -> str:
    text_parts: list[str] = []
    for child in run:
        if child.tag == TEXT_TAG:
            text_parts.append(child.text or "")
        elif child.tag == TAB_TAG:
            text_parts.append("\t")
        elif child.tag == BREAK_TAG:
            text_parts.append("\n")

    text = "".join(text_parts)
    if not text:
        return ""

    props = run.find(RUN_PROPS_TAG)
    bold = _toggle_enabled(props.find(BOLD_TAG) if props is not None else None)
    italic = _toggle_enabled(props.find(ITALIC_TAG) if props is not None else None)
    underline = _toggle_enabled(props.find(UNDERLINE_TAG) if props is not None else None)

    marker_prefix = ""
    marker_suffix = ""
    if bold:
        marker_prefix += "**"
        marker_suffix = "**" + marker_suffix
    if italic or underline:
        marker_prefix += "*"
        marker_suffix = "*" + marker_suffix

    if not marker_prefix:
        return text
    return _wrap_markdown_preserving_spaces(text, marker_prefix, marker_suffix)


def _wrap_markdown_preserving_spaces(text: str, prefix: str, suffix: str) -> str:
    leading = text[: len(text) - len(text.lstrip())]
    trailing = text[len(text.rstrip()) :]
    core = text.strip()
    if not core:
        return text
    return f"{leading}{prefix}{core}{suffix}{trailing}"


def _toggle_enabled(node: ET.Element | None) -> bool:
    if node is None:
        return False
    value = node.get(VALUE_ATTR)
    return value not in {"0", "false", "False", "off", "none"}


def _paragraph_style(paragraph: ET.Element) -> str:
    style_node = paragraph.find(f"./{PARAGRAPH_PROPS_TAG}/{PARAGRAPH_STYLE_TAG}")
    if style_node is None:
        return ""
    return style_node.get(VALUE_ATTR, "")


def _heading_level(style: str) -> int:
    normalized = style.lower().replace(" ", "")
    if normalized in {"title", "标题"}:
        return 1
    for level in range(1, 7):
        if normalized in {f"heading{level}", f"{level}", f"标题{level}"}:
            return level
    return 0


def _word_children(
    parent: ET.Element, deferred_controls: list[ET.Element] | None = None
) -> Iterable[ET.Element]:
    """Yield direct children, unwrapping the visible content of Word form controls."""
    for child in parent:
        if child.tag != CONTENT_CONTROL_TAG:
            yield child
            continue
        content = child.find(CONTROL_CONTENT_TAG)
        if content is not None:
            if deferred_controls is None:
                yield from _word_children(content)
            else:
                deferred_controls.append(content)


def _markdown_table_rows(table: ET.Element) -> Iterable[list[str]]:
    for row in _word_children(table):
        if row.tag == TABLE_ROW_TAG:
            cells = [_markdown_cell_content(cell) for cell in _word_children(row) if cell.tag == TABLE_CELL_TAG]
            if cells:
                yield cells


def _markdown_cell_content(cell: ET.Element) -> str:
    # Markdown tables cannot nest. Keep the inner rows and cells in reading
    # order; the outermost table escapes their combined contents once.
    blocks: list[str] = []
    for child in _word_children(cell):
        if child.tag == PARAGRAPH_TAG:
            blocks.append(_paragraph_to_markdown(child))
        elif child.tag == TABLE_TAG:
            blocks.extend(" / ".join(row) for row in _markdown_table_rows(child))
    return "<br>".join(block for block in blocks if block)


def _table_to_markdown(table: ET.Element) -> str:
    rows = [[_escape_table_cell(cell) for cell in row] for row in _markdown_table_rows(table)]

    if not rows:
        return ""

    width = max(len(row) for row in rows)
    normalized_rows = [row + [""] * (width - len(row)) for row in rows]
    header = normalized_rows[0]
    separator = ["---"] * width
    body = normalized_rows[1:]

    lines = [
        "| " + " | ".join(header) + " |",
        "| " + " | ".join(separator) + " |",
    ]
    lines.extend("| " + " | ".join(row) + " |" for row in body)
    return "\n".join(lines)


def _escape_table_cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", "<br>")


def _iter_primary_text_nodes(element: ET.Element) -> Iterable[ET.Element]:
    """Yield <w:t> nodes while skipping <mc:Fallback> branches so AlternateContent text boxes are not duplicated."""
    for child in element:
        if child.tag == MC_FALLBACK_TAG:
            continue
        if child.tag == TEXT_TAG:
            yield child
        else:
            yield from _iter_primary_text_nodes(child)


def _build_docx_text_layout(root: ET.Element) -> DocxTextLayout:
    return _build_docx_text_layout_from_roots([root])


def _has_file_text(root: ET.Element, text_tag: str) -> bool:
    for node in root.iter(text_tag):
        if node.text:
            return True
    return False


def _build_docx_text_layout_from_roots(
    roots: Iterable[ET.Element],
    *,
    input_path: Path | None = None,
    part_names: Iterable[str] | None = None,
    table_control_order: Literal["document", "review", "legacy"] = "review",
) -> DocxTextLayout:
    segments: list[TextSegment] = []
    blocks: list[TextBlock] = []
    media_segments: list[MediaTextSegment] = []
    table_controls: list[ET.Element] | None = None if table_control_order == "document" else []
    cursor = 0

    def add_segment(node: ET.Element | None, text: str) -> None:
        nonlocal cursor
        if text == "":
            return
        segments.append(TextSegment(node=node, text=text))
        cursor += len(text)

    def process_paragraph(
        paragraph: ET.Element,
        *,
        as_block: bool,
        role: str | None = None,
    ) -> None:
        nonlocal cursor
        start = cursor
        for node in _iter_primary_text_nodes(paragraph):
            add_segment(node, node.text or "")
        add_segment(None, "\n")
        if as_block and cursor > start:
            blocks.append(TextBlock(kind="paragraph", start=start, end=cursor, role=role))

    def process_cell(cell: ET.Element, role: str | None) -> None:
        nonlocal cursor
        start = cursor
        for child in _word_children(cell, table_controls):
            if child.tag == MC_FALLBACK_TAG:
                continue
            if child.tag == PARAGRAPH_TAG:
                process_paragraph(child, as_block=False)
            elif child.tag == TABLE_TAG:
                process_table(child)
        if cursor > start:
            blocks.append(TextBlock(kind="table_cell", start=start, end=cursor, role=role))

    def process_table(table: ET.Element) -> None:
        party_columns = infer_party_columns(table)
        rows = (node for node in _word_children(table, table_controls) if node.tag == TABLE_ROW_TAG)
        for row_index, row in enumerate(rows):
            cells = [node for node in _word_children(row, table_controls) if node.tag == TABLE_CELL_TAG]
            for cell_index, cell in enumerate(cells):
                role = party_columns.get(cell_index) if row_index > 0 else None
                process_cell(cell, role)
                if cell_index < len(cells) - 1:
                    add_segment(None, "\t")
            add_segment(None, "\n")
        add_segment(None, "\n")

    def process_container(parent):
        for child in parent:
            if child.tag == MC_FALLBACK_TAG:
                continue
            if child.tag == PARAGRAPH_TAG:
                process_paragraph(child, as_block=True)
            elif child.tag == TABLE_TAG:
                process_table(child)
            else:
                process_container(child)

    for root in roots:
        if segments:
            add_segment(None, "\n")
        body = root.find(f".//{BODY_TAG}")
        process_container(body if body is not None else root)

    if input_path is not None and input_path.is_file():
        hf_parts = [
            name
            for name in (part_names or ())
            if re.fullmatch(r"word/(?:header|footer)\d+\.xml", name)
        ]
        if hf_parts:
            try:
                with zipfile.ZipFile(input_path, "r") as archive:
                    media_paths = referenced_media_paths(archive, hf_parts)
                    if media_paths:
                        manifest = read_media_manifest(archive, "word/media")
                        for media_path in media_paths:
                            ocr_data = extract_media_ocr_for_part(archive, media_path, manifest)
                            if not ocr_data or not str(ocr_data.get("text") or "").strip():
                                continue
                            media_text = str(ocr_data["text"])
                            if segments:
                                add_segment(None, "\n")
                            start = cursor
                            add_segment(None, media_text)
                            end = cursor
                            add_segment(None, "\n")
                            blocks.append(TextBlock(kind="header_image", start=start, end=end))
                            media_segments.append(
                                MediaTextSegment(
                                    media_path=media_path,
                                    text=media_text,
                                    start=start,
                                    end=end,
                                    ocr_data=ocr_data,
                                )
                            )
            except Exception:
                pass

    # Older versions did not index table controls. Append their text after existing
    # stories (including image text) so previously saved review offsets still point
    # to the same XML runs. Nested tables may enqueue further controls here.
    table_controls_start = None
    if table_control_order == "review" and table_controls:
        table_controls_start = cursor
        for content in table_controls:
            if segments:
                add_segment(None, "\n")
            process_container(content)

    return DocxTextLayout(
        segments=segments,
        blocks=blocks,
        media_segments=tuple(media_segments),
        table_controls_start=table_controls_start,
    )


def iter_blocks(root: ET.Element) -> list[TextBlock]:
    return _build_docx_text_layout(root).blocks


def infer_party_columns(table: ET.Element) -> dict[int, str]:
    rows = table.findall(TABLE_ROW_TAG)
    if not rows:
        return {}

    columns: dict[int, str] = {}
    for index, cell in enumerate(rows[0].findall(TABLE_CELL_TAG)):
        compact = re.sub(r"\s+", "", _element_text(cell))
        for keyword, role in _PARTY_COLUMN_KEYWORDS:
            if keyword in compact:
                columns[index] = role
                break
    return columns


def _element_text(element: ET.Element) -> str:
    return "".join(node.text or "" for node in element.iter(TEXT_TAG))


def _layout_to_extract_text(layout: DocxTextLayout) -> str:
    text = layout.text.replace("\t", "\n")
    return "\n".join(line for line in text.splitlines() if line.strip())


_MODEL_BLOCK_SEPARATOR = "。"


def _detect_docx_items(
    flat_text: str,
    blocks: list[TextBlock],
    *,
    enable_raner: bool,
    entity_types: object | None = None,
) -> list[EntityItem]:
    from ...core.job_cancel import raise_if_cancelled
    from ...core.job_progress import report_progress
    from ...domain.lexicon import LocalLexicon, bind_lexicon, get_lexicon, reset_lexicon

    allowed = normalize_entity_types(entity_types)
    model_types = configured_ner_supported_types(enable_raner=enable_raner)
    recognizer = (
        ConfiguredNERRecognizer(enable_raner=enable_raner)
        if model_types and (allowed is None or model_types.intersection(allowed))
        else None
    )
    items: list[EntityItem] = []
    model_blocks: list[TextBlock] = []
    total_blocks = len(blocks)
    # Identical blocks (common in repeated clauses, headers, and table cells)
    # skip redundant regex compilation/scanning while keeping distinct role offsets.
    seen_rules: dict[str, list[EntityItem]] = {}

    # During per-block rule scanning, docx clears all generated tokens immediately
    # before the whole-document redactor numbering pass. Using a throwaway in-memory
    # lexicon avoids tens of thousands of redundant JSON/DB lexicon lookups & disk writes!
    scratch_token = bind_lexicon(LocalLexicon(Path(":memory:")))
    # On large DOCX files (>= 300 unique non-empty blocks), extract raw rule hits per
    # block using worker threads (Python `re` releases the GIL!) and then collect
    # in original block order so results are 100% deterministic and identical.
    unique_blocks: list[str] = []
    seen_rules: dict[str, list[EntityItem]] = {}
    for block in blocks:
        block_text = flat_text[block.start:block.end]
        if block_text.strip() and block_text not in seen_rules:
            seen_rules[block_text] = []
            unique_blocks.append(block_text)

    try:
        for block_idx, txt in enumerate(unique_blocks):
            if block_idx % 500 == 0:
                raise_if_cancelled()
                if total_blocks >= 200:
                    pct = 5 + int(25 * block_idx / max(1, len(unique_blocks)))
                    report_progress("docx_rules", pct, 100, f"正在扫描文本段落 {block_idx}/{len(unique_blocks)}")
            seen_rules[txt] = detect_entities(txt, entity_types=allowed)

        for block_idx, block in enumerate(blocks):
            block_text = flat_text[block.start:block.end]
            if not block_text.strip():
                continue
            detected = seen_rules.get(block_text)
            if recognizer is not None:
                model_blocks.append(block)
            if detected:
                items.extend(
                    _offset_docx_item(item, block.start, role=block.role)
                    for item in detected
                )
    finally:
        reset_lexicon(scratch_token)
    if total_blocks >= 200:
        report_progress("docx_rules", 30, 100, "规则扫描完成")
    if recognizer is not None:
        items.extend(_detect_docx_model_batches(recognizer, flat_text, model_blocks))
    from ...recognition.rules.format_rules import detect_tabular_bare_money

    items.extend(detect_tabular_bare_money(flat_text, blocks, allowed))
    return items


def _detect_docx_model_batches(
    recognizer: ConfiguredNERRecognizer,
    flat_text: str,
    blocks: list[TextBlock],
) -> list[EntityItem]:
    """Run NER on bounded groups instead of once per paragraph or table cell,
    deduplicating identical packed windows (common in large multi-section docs)."""
    from ...core.job_cancel import raise_if_cancelled
    from ...core.job_progress import report_progress

    chunk_limit = max(64, int(getattr(recognizer, "max_chunk_size", 450)))
    limit = (
        chunk_limit * 16
        if getattr(recognizer, "backend", "") in ("ernie", "ernie-raw")
        else chunk_limit
    )
    batches: list[list[TextBlock]] = []
    current: list[TextBlock] = []
    current_length = 0
    for block in blocks:
        length = block.end - block.start
        extra = length + (len(_MODEL_BLOCK_SEPARATOR) if current else 0)
        if current and current_length + extra > limit:
            batches.append(current)
            current = []
            current_length = 0
            extra = length
        current.append(block)
        current_length += extra
    if current:
        batches.append(current)

    items: list[EntityItem] = []
    batch_cache: dict[str, list[EntityItem]] = {}
    total_batches = len(batches)
    for batch_idx, batch in enumerate(batches):
        if batch_idx % 8 == 0:
            raise_if_cancelled()
            if total_batches >= 8:
                pct = 30 + int(50 * batch_idx / max(1, total_batches))
                report_progress("docx_model", pct, 100, f"正在增强识别第 {batch_idx + 1}/{total_batches} 批段落")
        parts: list[str] = []
        windows: list[tuple[int, int, TextBlock]] = []
        cursor = 0
        for block in batch:
            if parts:
                parts.append(_MODEL_BLOCK_SEPARATOR)
                cursor += len(_MODEL_BLOCK_SEPARATOR)
            text = flat_text[block.start : block.end]
            start = cursor
            parts.append(text)
            cursor += len(text)
            windows.append((start, cursor, block))
        joined = "".join(parts)
        detected = batch_cache.get(joined)
        if detected is None:
            detected = recognizer.detect(joined)
            batch_cache[joined] = detected
        win_ends = [end for _start, end, _block in windows]
        from bisect import bisect_right

        for item in detected:
            idx = bisect_right(win_ends, item.start)
            if idx >= len(windows):
                continue
            local_start, local_end, block = windows[idx]
            if not (local_start <= item.start < item.end <= local_end):
                continue
            local_item = replace(
                item,
                start=item.start - local_start,
                end=item.end - local_start,
            )
            items.append(
                _offset_docx_item(local_item, block.start, role=block.role)
            )
    if total_batches >= 8:
        report_progress("docx_model", 80, 100, "增强识别完成")
    return items


def _detect_docx_empty_field_hints(layout: DocxTextLayout) -> list[EntityItem]:
    hints: list[EntityItem] = []
    flat_text = layout.text
    seen_hints: dict[str, list[EntityItem]] = {}
    for block in layout.blocks:
        block_text = flat_text[block.start:block.end]
        if not block_text.strip():
            continue
        found = seen_hints.get(block_text)
        if found is None:
            found = detect_empty_field_hints(block_text)
            seen_hints[block_text] = found
        for hint in found:
            hints.append(
                _offset_docx_item(
                    hint,
                    block.start,
                    role=block.role,
                    item_id=f"EMPTY_FIELD_{len(hints) + 1:04d}",
                )
            )
    return hints


def _offset_docx_item(
    item: EntityItem,
    offset: int,
    *,
    role: str | None = None,
    item_id: str | None = None,
) -> EntityItem:
    redacted_text = item.redacted_text
    if _GENERATED_TOKEN_PATTERN.fullmatch(redacted_text):
        redacted_text = ""

    item_role = role if role and item.entity_type in _ROLE_ENTITY_TYPES else item.role
    if item.entity_type == "EMPTY_FIELD" and role:
        item_role = role

    return EntityItem(
        id=item_id or item.id,
        original_text=item.original_text,
        redacted_text=redacted_text,
        entity_type=item.entity_type,
        source=item.source,
        confidence=item.confidence,
        start=item.start + offset,
        end=item.end + offset,
        confirmed=item.confirmed,
        role=item_role,
        field_name=item.field_name,
        custom_type_id=item.custom_type_id,
        rule_id=item.rule_id,
    )


def _redacted_highlight_ranges(text: str, items: Iterable[EntityItem]) -> list[tuple[int, int]]:
    return [(start, end) for start, end, _ in _redacted_highlight_spans(text, items)]


def _redacted_highlight_spans(
    text: str, items: Iterable[EntityItem]
) -> list[tuple[int, int, str]]:
    ranges: list[tuple[int, int, str]] = []
    offset = 0
    cursor = 0
    for item in sorted(items, key=lambda value: value.start):
        token = item.redacted_text
        if not token:
            offset -= item.end - item.start
            continue
        expected = item.start + offset
        start = expected
        end = start + len(token)
        if text[start:end] != token:
            search_from = max(cursor, expected - 40)
            found = text.find(token, search_from)
            if found < 0:
                offset += len(token) - (item.end - item.start)
                continue
            start = found
            end = found + len(token)
        ranges.append((start, end, item.entity_type))
        cursor = end
        offset += len(token) - (item.end - item.start)
    return ranges


def _apply_run_highlights(
    roots: Iterable[ET.Element],
    segments: list[TextSegment],
    ranges: list[tuple[int, int, str]],
) -> None:
    if not ranges:
        return
    from bisect import bisect_right

    sorted_ranges = sorted(
        ((max(0, start), end, entity_type) for start, end, entity_type in ranges if end > start),
        key=lambda item: (item[0], item[1]),
    )
    if not sorted_ranges:
        return
    range_ends = [item[1] for item in sorted_ranges]
    n_ranges = len(sorted_ranges)

    parents = _element_parents(roots)
    cursor = 0
    node_masks: dict[ET.Element, list[str | None]] = {}
    affected_runs: set[ET.Element] = set()
    for segment in segments:
        seg_len = len(segment.text)
        seg_start = cursor
        seg_end = cursor + seg_len
        cursor = seg_end
        if segment.node is None or seg_len == 0:
            continue
        idx = bisect_right(range_ends, seg_start)
        if idx >= n_ranges or sorted_ranges[idx][0] >= seg_end:
            continue
        mask: list[str | None] | None = None
        while idx < n_ranges and sorted_ranges[idx][0] < seg_end:
            r_start, r_end, entity_type = sorted_ranges[idx]
            if r_end > seg_start:
                lo = max(0, r_start - seg_start)
                hi = min(seg_len, r_end - seg_start)
                if hi > lo:
                    if mask is None:
                        mask = [None] * seg_len
                    mask[lo:hi] = [entity_type] * (hi - lo)
            idx += 1
        if mask is not None:
            node_masks[segment.node] = mask
            parent = parents.get(segment.node)
            if parent is not None and parent.tag == RUN_TAG:
                affected_runs.add(parent)

    for run in affected_runs:
        parent = parents.get(run)
        if parent is None:
            continue
        index = list(parent).index(run)
        fragments = []
        props = run.find(RUN_PROPS_TAG)
        for child in run:
            if child.tag == RUN_PROPS_TAG:
                continue
            if child.tag == TEXT_TAG:
                child_text = child.text or ""
                child_mask = node_masks.get(child)
                pieces = _highlight_pieces(child_text, child_mask) if child_mask is not None else ([(child_text, None)] if child_text else [])
            else:
                pieces = [(None, None)]
            for piece, entity_type in pieces:
                fragment = ET.Element(RUN_TAG, run.attrib)
                if props is not None:
                    fragment.append(copy.deepcopy(props))
                node = copy.deepcopy(child)
                if piece is not None:
                    node.text = piece
                    node.set(XML_SPACE, "preserve")
                fragment.append(node)
                if entity_type:
                    _set_run_highlight(fragment, entity_type)
                fragments.append(fragment)
        parent.remove(run)
        for offset, fragment in enumerate(fragments):
            parent.insert(index + offset, fragment)


def _highlight_pieces(text: str, mask: list[str | None]) -> list[tuple[str, str | None]]:
    if not text:
        return []
    pieces: list[tuple[str, str | None]] = []
    current = text[0]
    current_flag = mask[0] if mask else None
    for char, flag in zip(text[1:], mask[1:]):
        if flag == current_flag:
            current += char
            continue
        pieces.append((current, current_flag))
        current = char
        current_flag = flag
    pieces.append((current, current_flag))
    return pieces


def _element_parents(roots: Iterable[ET.Element]) -> dict[ET.Element, ET.Element]:
    parents: dict[ET.Element, ET.Element] = {}
    for root in roots:
        for parent in root.iter():
            for child in parent:
                parents[child] = parent
    return parents


def _set_run_highlight(run: ET.Element, entity_type: str | None) -> None:
    props = run.find(RUN_PROPS_TAG)
    if props is None:
        props = ET.Element(RUN_PROPS_TAG)
        run.insert(0, props)
    for tag in (HIGHLIGHT_TAG, SHADING_TAG):
        for existing in list(props.findall(tag)):
            props.remove(existing)
    if entity_type:
        shading = ET.SubElement(props, SHADING_TAG)
        shading.set(VALUE_ATTR, "clear")
        shading.set(COLOR_ATTR, "auto")
        shading.set(FILL_ATTR, highlight_fill(entity_type))


def _run_with_text(template: ET.Element, text: str, highlighted: bool) -> ET.Element:
    run = copy.deepcopy(template)
    for child in list(run):
        if child.tag == TEXT_TAG:
            run.remove(child)
    node = ET.SubElement(run, TEXT_TAG)
    node.text = text
    if text[:1].isspace() or text[-1:].isspace():
        node.set(XML_SPACE, "preserve")
    if highlighted:
        _set_run_highlight(run, "OTHER")
    return run


def _replace_text_nodes(
    segments: list[TextSegment], replacements: list[tuple[int, int, str]]
) -> None:
    if not replacements or not segments:
        return
    from bisect import bisect_right

    positions: list[tuple[ET.Element, int, int]] = []
    cursor = 0

    for segment in segments:
        text = segment.text
        start = cursor
        end = cursor + len(text)
        if segment.node is not None and end > start:
            positions.append((segment.node, start, end))
        cursor = end

    if not positions:
        return
    pos_ends = [item[2] for item in positions]
    n_pos = len(positions)

    for start, end, replacement in sorted(
        replacements, key=lambda item: item[0], reverse=True
    ):
        idx = bisect_right(pos_ends, start)
        if idx >= n_pos or positions[idx][1] >= end:
            continue
        affected: list[tuple[ET.Element, int, int]] = []
        while idx < n_pos and positions[idx][1] < end:
            if positions[idx][2] > start:
                affected.append(positions[idx])
            idx += 1
        if not affected:
            continue

        first_node, first_start, _ = affected[0]
        last_node, last_start, last_end = affected[-1]
        first_text = first_node.text or ""
        last_text = last_node.text or ""
        before = first_text[: max(start, first_start) - first_start]
        after = last_text[min(end, last_end) - last_start :]

        if first_node is last_node:
            first_node.text = before + replacement + after
            continue

        first_node.text = before + replacement
        for node, _, _ in affected[1:-1]:
            node.text = ""
        last_node.text = after


def _sync_fallback_trees(
    roots: Iterable[ET.Element], pairs: list[tuple[str, str]]
) -> None:
    """Apply string replacements to <mc:Fallback> subtrees so both Choice and Fallback branches stay synchronized."""
    clean_pairs = sorted(
        {(orig, rep) for orig, rep in pairs if orig and orig != rep},
        key=lambda item: len(item[0]),
        reverse=True,
    )
    if not clean_pairs:
        return
    pattern = None
    pair_map = None
    for root in roots:
        for fallback in root.iter(MC_FALLBACK_TAG):
            fb_segments = [
                TextSegment(node=node, text=node.text or "")
                for node in fallback.iter(TEXT_TAG)
                if node.text
            ]
            if not fb_segments:
                continue
            if pattern is None:
                pattern = re.compile("|".join(re.escape(orig) for orig, _ in clean_pairs))
                pair_map = dict(clean_pairs)
            fb_text = "".join(seg.text for seg in fb_segments)
            fb_replacements = [
                (m.start(), m.end(), pair_map[m.group(0)])
                for m in pattern.finditer(fb_text)
            ]
            if fb_replacements:
                _replace_text_nodes(fb_segments, fb_replacements)


def _redact_docx_media_segments(
    input_path: Path,
    layout: DocxTextLayout,
    replacements: list[tuple[int, int, str]],
    redaction_map: RedactionMap,
) -> dict[str, bytes]:
    has_regions = any(
        getattr(r, "confirmed", False) and not getattr(r, "redaction_disabled", False)
        for r in (redaction_map.regions or [])
    )
    if (not layout.media_segments and not has_regions) or not input_path.is_file():
        return {}
    rendered = rendered_items(redaction_map.items, redaction_map.redaction_mode)
    item_by_span = {(item.start, item.end): item for item in rendered}
    raw_by_span = {(item.start, item.end): item for item in redaction_map.items}
    mode = normalize_mode(redaction_map.redaction_mode)

    extra_files: dict[str, bytes] = {}
    manifest: dict[str, Any] = {}
    try:
        with zipfile.ZipFile(input_path, "r") as archive:
            for mseg in layout.media_segments:
                overlapping = [
                    (start, end, rep_text)
                    for start, end, rep_text in replacements
                    if start < mseg.end and end > mseg.start
                ]
                if not overlapping:
                    continue
                local_reps: list[tuple[int, int, str, str, str]] = []
                for start, end, rep_text in overlapping:
                    local_start = max(start, mseg.start) - mseg.start
                    local_end = min(end, mseg.end) - mseg.start
                    raw_item = raw_by_span.get((start, end)) or item_by_span.get((start, end))
                    orig_val = (
                        raw_item.original_text
                        if raw_item and raw_item.original_text
                        else mseg.text[local_start:local_end]
                    )
                    etype = raw_item.entity_type if raw_item else "OTHER"
                    local_reps.append((local_start, local_end, orig_val, rep_text, etype))
                raw_bytes = archive.read(mseg.media_path)
                mod_bytes, entry = render_redacted_media(
                    raw_bytes,
                    mseg.ocr_data,
                    local_reps,
                    redaction_mode=mode,
                )
                extra_files[mseg.media_path] = mod_bytes
                manifest[mseg.media_path] = entry
            if has_regions:
                redact_docx_region_media(
                    archive,
                    input_path,
                    redaction_map,
                    extra_files,
                    manifest,
                    redaction_mode=mode,
                )
    except Exception:
        return {}
    if manifest:
        extra_files[f"word/media/{MEDIA_MAP_FILENAME}"] = json.dumps(
            manifest, ensure_ascii=False
        ).encode("utf-8")
    return extra_files


def _restore_docx_media_segments(
    input_path: Path,
    layout: DocxTextLayout,
    redaction_map: RedactionMap,
) -> tuple[dict[str, bytes], set[str]]:
    if not input_path.is_file():
        return {}, set()
    token_to_orig: dict[str, str] = {}
    for item in redaction_map.items:
        if item.redacted_text and item.original_text:
            for alias in token_aliases(item.redacted_text):
                token_to_orig.setdefault(alias, item.original_text)
    extra_files: dict[str, bytes] = {}
    exclude_files: set[str] = set()
    try:
        with zipfile.ZipFile(input_path, "r") as archive:
            manifest = read_media_manifest(archive, "word/media")
            if not manifest:
                return {}, set()
            for media_path, entry in manifest.items():
                if not isinstance(entry, dict):
                    continue
                restored_bytes = restore_redacted_media(entry, token_to_orig)
                if restored_bytes:
                    extra_files[media_path] = restored_bytes
                    ocr_image_bytes(restored_bytes)
            exclude_files.add(f"word/media/{MEDIA_MAP_FILENAME}")
    except Exception:
        return {}, set()
    return extra_files, exclude_files


def _write_docx_with_document_xml(
    input_path: Path, output_path: Path, root: ET.Element
) -> None:
    _write_docx_with_xml_parts(input_path, output_path, {WORD_DOCUMENT_XML: root})


def _write_docx_with_xml_parts(
    input_path: Path,
    output_path: Path,
    roots: dict[str, ET.Element],
    *,
    extra_files: dict[str, bytes] | None = None,
    exclude_files: set[str] | None = None,
) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = output_path.with_suffix(output_path.suffix + ".tmp")
    extras = extra_files or {}
    excluded = exclude_files or set()

    with zipfile.ZipFile(input_path, "r") as source:
        with zipfile.ZipFile(tmp_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=1) as target:
            for item in source.infolist():
                if item.filename in roots or item.filename in extras or item.filename in excluded:
                    continue
                target.writestr(item, source.read(item.filename))
            names = set(source.namelist())
            for name, root in roots.items():
                original = source.read(name) if name in names else None
                target.writestr(name, serialize_part(root, original))
            for name, payload in extras.items():
                if name not in excluded:
                    target.writestr(name, payload)

    shutil.move(tmp_path, output_path)
