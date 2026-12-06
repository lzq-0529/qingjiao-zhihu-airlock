from __future__ import annotations

from bisect import bisect_left
import colorsys
import copy
import re
import shutil
import zipfile
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from pathlib import Path
from xml.etree import ElementTree as ET

from ...core.preview_scheduling import share_cpu_with_previews
from ...domain.highlight_palette import highlight_fill
from ...domain.models import EntityItem, RedactionMap
from ..office.office_scrub import scrub_office_package
from ..office.ooxml_xml import serialize_part
from ...domain.restorer import token_replacements_from_map
from ...domain.redaction_mode import normalize_mode, rendered_items, rendered_replacements
from ...domain.column_rules import compile_header_pattern, normalize_column_rules
from ...domain.strategies import configure_output_policy, normalize_output_policy
from ...recognition.ner.pipeline import ConfiguredNERRecognizer, configured_ner_supported_types
from ...core.job_cancel import raise_if_cancelled
from ...core.job_progress import report_progress
from ...recognition.redactor import (
    detect_empty_field_hints,
    detect_entities,
    normalize_entity_types,
    redact_text_with_items,
)


SPREADSHEET_NAMESPACE = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
REL_NAMESPACE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PKG_REL_NAMESPACE = "http://schemas.openxmlformats.org/package/2006/relationships"
XML_SPACE = "{http://www.w3.org/XML/1998/namespace}space"

SHEET_TAG = f"{{{SPREADSHEET_NAMESPACE}}}sheet"
SHEETS_TAG = f"{{{SPREADSHEET_NAMESPACE}}}sheets"
ROW_TAG = f"{{{SPREADSHEET_NAMESPACE}}}row"
CELL_TAG = f"{{{SPREADSHEET_NAMESPACE}}}c"
VALUE_TAG = f"{{{SPREADSHEET_NAMESPACE}}}v"
INLINE_TAG = f"{{{SPREADSHEET_NAMESPACE}}}is"
TEXT_TAG = f"{{{SPREADSHEET_NAMESPACE}}}t"
SI_TAG = f"{{{SPREADSHEET_NAMESPACE}}}si"
FORMULA_TAG = f"{{{SPREADSHEET_NAMESPACE}}}f"
SHEET_DATA_TAG = f"{{{SPREADSHEET_NAMESPACE}}}sheetData"
SHEET_FORMAT_TAG = f"{{{SPREADSHEET_NAMESPACE}}}sheetFormatPr"
COL_TAG = f"{{{SPREADSHEET_NAMESPACE}}}col"
MERGE_CELL_TAG = f"{{{SPREADSHEET_NAMESPACE}}}mergeCell"
DIMENSION_TAG = f"{{{SPREADSHEET_NAMESPACE}}}dimension"
RELATIONSHIP_TAG = f"{{{PKG_REL_NAMESPACE}}}Relationship"
RID_ATTR = f"{{{REL_NAMESPACE}}}id"
DRAWING_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"
_HEADER_FOOTER_TAG_NAMES = ("oddHeader", "oddFooter", "evenHeader", "evenFooter", "firstHeader", "firstFooter")
# A used range is width × height, including formatted-but-empty cells. 2e6 covers
# the wide medical workbooks that 200_000 rejected, without accepting a whole-column style.
_MAX_SHEET_CELLS = 2_000_000
_HEADER_FOOTER_TAGS = {f"{{{SPREADSHEET_NAMESPACE}}}{tag}" for tag in _HEADER_FOOTER_TAG_NAMES}
_EXCEL_HF_CODE_RE = re.compile(r"&(?:[LCRPDTFNZGAKSUXEBIOlcrpdtfnzgaksu]|\"[^\"]*\"|\d+)")

ET.register_namespace("", SPREADSHEET_NAMESPACE)
ET.register_namespace("r", REL_NAMESPACE)


def _report_xlsx_progress(
    phase: str,
    current: int,
    total: int,
    start: int,
    end: int,
    message: str,
) -> None:
    if total <= 0:
        value = end
    else:
        ratio = max(0.0, min(1.0, current / total))
        value = start + int((end - start) * ratio)
    report_progress(phase, value, 100, message)


@dataclass(frozen=True)
class TextBlock:
    kind: str
    start: int
    end: int
    role: str | None = None


@dataclass(frozen=True)
class XlsxCell:
    element: ET.Element
    part_name: str
    text: str
    start: int
    end: int
    role: str | None = None
    sheet_name: str | None = None
    row: int | None = None
    column: int | None = None
    is_formula: bool = False


@dataclass(frozen=True)
class XlsxTextLayout:
    cells: list[XlsxCell]
    blocks: list[TextBlock]
    text: str
    sheet_roots: dict[str, ET.Element]
    workbook: dict


_GENERATED_TOKEN_PATTERN = re.compile(r"^(?:【[^【】]+\d+】|\{\{[^{}\r\n]+?\d+\}\})$")
_DEFAULT_SHEET_NAME_RE = re.compile(r"^(?:Sheet\d*|工作表\d*|数据)$", re.IGNORECASE)
_DATE_FMT_IDS = {
    14, 15, 16, 17, 22, 27, 30, 31, 36, 45, 46, 47, 50, 51, 54, 57, 58,
}
_DATE_FORMAT_HINTS = ("yyyy", "yy", "m/d", "d-m", "mmm", "年", "月")
_EXCEL_EPOCH = datetime(1899, 12, 30)
WORKBOOK_STYLE_VERSION = 2
# SpreadsheetML theme indices differ from the DrawingML color scheme order.
_DEFAULT_THEME_COLORS = {
    "lt1": "FFFFFF",
    "dk1": "000000",
    "lt2": "E7E6E6",
    "dk2": "44546A",
    "accent1": "4472C4",
    "accent2": "ED7D31",
    "accent3": "A5A5A5",
    "accent4": "FFC000",
    "accent5": "5B9BD5",
    "accent6": "70AD47",
    "hlink": "0563C1",
    "folHlink": "954F72",
}
_INDEXED_COLORS = [
    "000000",
    "FFFFFF",
    "FF0000",
    "00FF00",
    "0000FF",
    "FFFF00",
    "FF00FF",
    "00FFFF",
    "000000",
    "FFFFFF",
    "FF0000",
    "00FF00",
    "0000FF",
    "FFFF00",
    "FF00FF",
    "00FFFF",
    "800000",
    "008000",
    "000080",
    "808000",
    "800080",
    "008080",
    "C0C0C0",
    "808080",
    "9999FF",
    "993366",
    "FFFFCC",
    "CCFFFF",
    "660066",
    "FF8080",
    "0066CC",
    "CCCCFF",
    "000080",
    "FF00FF",
    "FFFF00",
    "00FFFF",
    "800080",
    "800000",
    "008080",
    "0000FF",
    "00CCFF",
    "CCFFFF",
    "CCFFCC",
    "FFFF99",
    "99CCFF",
    "FF99CC",
    "CC99FF",
    "FFCC99",
    "3366FF",
    "33CCCC",
    "99CC00",
    "FFCC00",
    "FF9900",
    "FF6600",
    "666699",
    "969696",
    "003366",
    "339966",
    "003300",
    "333300",
    "993300",
    "993366",
    "333399",
    "333333",
]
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


def extract_xlsx_text(input_path: Path) -> str:
    layout = _build_xlsx_text_layout(input_path)
    return _layout_to_extract_text(layout.text)


def extract_xlsx_redaction_text(input_path: Path) -> str:
    return _build_xlsx_text_layout(input_path).text


def extract_xlsx_workbook(input_path: Path) -> dict:
    return _build_xlsx_text_layout(input_path).workbook


def extract_xlsx_preview_html(input_path: Path) -> str:
    return workbook_to_preview_html(extract_xlsx_workbook(input_path))


def read_xlsx_document(input_path: Path) -> tuple[str, dict]:
    layout = _build_xlsx_text_layout(input_path)
    return layout.text, layout.workbook


def workbook_to_preview_html(workbook: dict) -> str:
    sheets = workbook.get("sheets") or []
    if not sheets:
        return (
            '<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8">'
            "<title>Excel 预览</title></head><body><p>空工作簿</p></body></html>"
        )
    radios: list[str] = []
    labels: list[str] = []
    bodies: list[str] = []
    selected: list[str] = []
    visible: list[str] = []
    for index, sheet in enumerate(sheets):
        name = _html_escape(sheet.get("name") or f"Sheet{index + 1}")
        checked = " checked" if index == 0 else ""
        radios.append(f'<input type="radio" name="sheet" id="s{index}"{checked}>')
        labels.append(f'<label for="s{index}">{name}</label>')
        bodies.append(_sheet_to_preview_html(sheet, index))
        selected.append(
            f"#s{index}:checked ~ .tabs label[for=s{index}]{{background:#fff;border-color:#c5c5c5;}}"
        )
        visible.append(f"#s{index}:checked ~ #p{index}{{display:block;}}")
    return f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8"><title>Excel 预览</title>
<style>
html,body{{margin:0;height:100%;background:#fff;font-family:"Microsoft YaHei","PingFang SC",sans-serif;}}
input[name=sheet]{{position:absolute;opacity:0;pointer-events:none;}}
.tabs{{display:flex;flex-wrap:wrap;gap:0;background:#f3f3f3;border-bottom:1px solid #c5c5c5;padding:0 8px;}}
.tabs label{{padding:6px 12px;font-size:12px;cursor:pointer;border:1px solid transparent;border-bottom:0;}}
.sheet{{display:none;overflow:auto;height:calc(100% - 32px);}}
{"".join(selected)}
{"".join(visible)}
table{{border-collapse:collapse;table-layout:fixed;font-size:12px;}}
th.rh,th.ch{{background:#f3f3f3;color:#666;font-size:11px;text-align:center;border:1px solid #d4d4d4;}}
td{{border:1px solid #d4d4d4;padding:2px 6px;vertical-align:bottom;white-space:pre-wrap;overflow-wrap:anywhere;}}
</style></head>
<body>
{"".join(radios)}
<div class="tabs">{"".join(labels)}</div>
{"".join(bodies)}
</body></html>"""


def _sheet_to_preview_html(sheet: dict, index: int) -> str:
    columns = sheet.get("columns") or []
    rows = sheet.get("rows") or []
    width = len(columns) or 1
    colgroup = "".join(
        f'<col style="width:{0 if col.get("hidden") else int(col.get("width") or 72)}px">'
        for col in columns
    ) or '<col style="width:72px">'
    heads = "".join(f'<th class="ch">{_html_escape(_column_letter(i))}</th>' for i in range(width))
    body_rows: list[str] = []
    for row in rows:
        if row.get("hidden"):
            continue
        height = row.get("height")
        height_style = f' style="height:{int(height)}px"' if height else ""
        cells_html: list[str] = []
        for cell in row.get("cells") or []:
            style = _cell_css(cell.get("style") or {})
            colspan = int(cell.get("colspan") or 1)
            rowspan = int(cell.get("rowspan") or 1)
            span = ""
            if colspan > 1:
                span += f' colspan="{colspan}"'
            if rowspan > 1:
                span += f' rowspan="{rowspan}"'
            runs = cell.get("runs")
            if runs:
                inner = "".join(
                    f'<span style="{_cell_css(run.get("style") or {})}">{_html_escape(run.get("text") or "")}</span>'
                    if run.get("style")
                    else _html_escape(run.get("text") or "")
                    for run in runs
                )
            else:
                inner = _html_escape(cell.get("text") or "")
            cells_html.append(
                f'<td{span} style="{style}">{inner}</td>'
            )
        body_rows.append(
            f'<tr{height_style}><th class="rh">{int(row.get("number") or 0)}</th>{"".join(cells_html)}</tr>'
        )
    return (
        f'<section class="sheet" id="p{index}"><table><colgroup>'
        f'<col style="width:36px">{colgroup}</colgroup>'
        f'<thead><tr><th class="ch"></th>{heads}</tr></thead>'
        f'<tbody>{"".join(body_rows)}</tbody></table></section>'
    )


def _cell_css(style: dict) -> str:
    parts: list[str] = []
    if style.get("background"):
        parts.append(f"background:{style['background']}")
    if style.get("color"):
        parts.append(f"color:{style['color']}")
    if style.get("bold") is True:
        parts.append("font-weight:700")
    elif style.get("bold") is False:
        parts.append("font-weight:400")
    if style.get("italic") is True:
        parts.append("font-style:italic")
    elif style.get("italic") is False:
        parts.append("font-style:normal")
    decorations: list[str] = []
    if style.get("underline"):
        decorations.append("underline")
    if style.get("strike"):
        decorations.append("line-through")
    if decorations:
        parts.append(f"text-decoration:{' '.join(decorations)}")
    if style.get("fontSize"):
        parts.append(f"font-size:{style['fontSize']}px")
    if style.get("fontFamily"):
        parts.append(f'font-family:"{_html_escape(style["fontFamily"])}"')
    align = style.get("align")
    if align and align != "general":
        parts.append(f"text-align:{align}")
    if style.get("valign"):
        parts.append(f"vertical-align:{style['valign']}")
    rotation = style.get("textRotation")
    if rotation == 255:
        parts.append("writing-mode:vertical-rl")
        parts.append("text-orientation:upright")
        parts.append("white-space:nowrap")
        parts.append("overflow:visible")
    elif "wrap" in style or "align" in style or "background" in style or "borders" in style:
        parts.append("white-space:pre-wrap" if style.get("wrap") else "white-space:pre")
    borders = style.get("borders") or {}
    for side in ("top", "right", "bottom", "left"):
        if borders.get(side):
            val = str(borders[side])
            parts.append(f"border-{side}:{val if ' ' in val else f'1px solid {val}'}")
    return ";".join(parts)


def _html_escape(value: str) -> str:
    return (
        str(value)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def _column_letter(index: int) -> str:
    value = index + 1
    label = ""
    while value > 0:
        value, remainder = divmod(value - 1, 26)
        label = chr(65 + remainder) + label
    return label


def extract_xlsx_markdown(input_path: Path) -> str:
    shared_strings, sheets = _read_workbook(input_path)
    date_styles = _load_date_style_indexes(input_path)
    blocks: list[str] = []
    for name, _part_name, root in sheets:
        table = _sheet_to_markdown(root, shared_strings, date_styles)
        if not table:
            continue
        if len(sheets) > 1 or not _DEFAULT_SHEET_NAME_RE.fullmatch(name.strip()):
            blocks.append(f"## {name}\n\n{table}")
        else:
            blocks.append(table)
    return "\n\n".join(blocks).strip()


@dataclass
class XlsxRedactionResult:
    redaction_map: RedactionMap
    source_text: str
    workbook: dict
    redacted_text: str
    redacted_workbook: dict
    hints: list[EntityItem]


def redact_xlsx(
    input_path: Path,
    output_path: Path,
    source_file: str | None = None,
    enable_raner: bool = False,
    profile: str | None = None,
    entity_types: object | None = None,
    redaction_mode: str = "placeholder",
) -> RedactionMap:
    return redact_xlsx_result(
        input_path,
        output_path,
        source_file=source_file,
        enable_raner=enable_raner,
        profile=profile,
        entity_types=entity_types,
        redaction_mode=redaction_mode,
    ).redaction_map


def redact_xlsx_result(
    input_path: Path,
    output_path: Path,
    source_file: str | None = None,
    enable_raner: bool = False,
    profile: str | None = None,
    entity_types: object | None = None,
    redaction_mode: str = "placeholder",
    output_policy: object | None = None,
    column_rules: object | None = None,
    *,
    write_output: bool = True,
) -> XlsxRedactionResult:
    """Detect, write, and build both grids from a single workbook parse."""
    policy = normalize_output_policy(output_policy)
    rules = normalize_column_rules(column_rules)
    report_progress("xlsx_read", 1, 100, "正在读取工作簿")
    layout = _build_xlsx_text_layout(input_path)
    hints = _hints_from_layout(layout)
    protected, forced = _plan_column_rules(layout, rules)
    blocks = [block for block in layout.blocks if (block.start, block.end) not in protected]
    items = _detect_xlsx_items(
        layout.text,
        blocks,
        enable_raner=enable_raner,
        entity_types=entity_types,
    )
    report_progress("xlsx_finalize", 79, 100, "正在合并并校验识别结果")
    placeholder_text, redaction_map = redact_text_with_items(
        layout.text,
        items,
        source_file=source_file or str(input_path),
        merge_contract_fields=False,
        profile=profile,
        entity_types=entity_types,
        pure_model=bool(enable_raner),
    )
    if protected:
        # Finalisation can add blacklist/alias occurrences from the complete
        # source. Explicit column decisions must also win over those additions.
        ranges = sorted(protected)
        ends = [end for _start, end in ranges]
        def allowed(item):
            index = bisect_left(ends, item.start + 1)
            return index >= len(ranges) or ranges[index][0] >= item.end
        redaction_map.items = [item for item in redaction_map.items if allowed(item)]
        from ...domain.lexicon import get_lexicon, token_aliases, _TOKEN_PATTERN
        lexicon = get_lexicon()
        avoid_tokens = {alias for match in _TOKEN_PATTERN.finditer(layout.text) for alias in token_aliases(match.group(0))}
        mapped = [replace(item, redacted_text=lexicon.assign(item.entity_type, item.original_text, avoid_tokens=avoid_tokens or None, persist=False)) for item in forced]
        redaction_map.items = sorted(redaction_map.items + mapped, key=lambda item: item.start)
        lexicon.remember_items(mapped)
        placeholder_text = _apply_replacements_to_text(layout.text, [(item.start, item.end, item.redacted_text) for item in redaction_map.items])
    report_progress("xlsx_finalize", 84, 100, "识别结果校验完成")
    redaction_map.redaction_mode = normalize_mode(redaction_mode)
    redaction_map.column_rules = rules
    configure_output_policy(redaction_map, policy)
    replacements = [
        (item.start, item.end, item.redacted_text)
        for item in rendered_items(redaction_map.items, redaction_map.redaction_mode)
    ]
    report_progress("xlsx_write", 85, 100, "正在生成脱敏工作簿")
    changed_parts, updated = _apply_replacements_to_cells(layout.cells, replacements)
    if write_output:
        report_progress("xlsx_write", 88, 100, "正在写入脱敏工作簿")
        _write_xlsx_with_xml_parts(
            input_path,
            output_path,
            {name: layout.sheet_roots[name] for name in changed_parts},
        )
        report_progress("xlsx_scrub", 90, 100, "正在清理工作簿隐藏信息")
        scrub_office_package(output_path, redaction_map)
        report_progress("xlsx_scrub", 92, 100, "工作簿脱敏完成，正在生成预览")
    redacted_text = (
        placeholder_text
        if redaction_map.redaction_mode == "placeholder" and not redaction_map.output_policy
        else _apply_replacements_to_text(layout.text, replacements)
    )
    return XlsxRedactionResult(
        redaction_map=redaction_map,
        source_text=layout.text,
        workbook=layout.workbook,
        redacted_text=redacted_text,
        redacted_workbook=_workbook_with_updated_cells(layout.workbook, layout.cells, updated),
        hints=hints,
    )


def _hints_from_layout(layout: XlsxTextLayout) -> list[EntityItem]:
    hints: list[EntityItem] = []
    for block in share_cpu_with_previews(layout.blocks):
        block_text = layout.text[block.start : block.end]
        if not block_text.strip():
            continue
        for hint in detect_empty_field_hints(block_text):
            hints.append(
                _offset_xlsx_item(
                    hint,
                    block.start,
                    role=block.role,
                    item_id=f"EMPTY_FIELD_{len(hints) + 1:04d}",
                )
            )
    return hints


def detect_xlsx_empty_field_hints(input_path: Path) -> list[EntityItem]:
    return _hints_from_layout(_build_xlsx_text_layout(input_path))


def read_xlsx_views(input_path: Path) -> tuple[str, dict, list[EntityItem]]:
    layout = _build_xlsx_text_layout(input_path)
    return layout.text, layout.workbook, _hints_from_layout(layout)


def restore_xlsx(input_path: Path, output_path: Path, redaction_map: RedactionMap) -> None:
    layout = _build_xlsx_text_layout(input_path)
    replacements = token_replacements_from_map(layout.text, redaction_map)
    changed_parts, _updated = _apply_replacements_to_cells(layout.cells, replacements)
    _write_xlsx_with_xml_parts(
        input_path,
        output_path,
        {name: layout.sheet_roots[name] for name in changed_parts},
    )


def export_redacted_xlsx(
    input_path: Path, output_path: Path, redaction_map: RedactionMap
) -> None:
    layout = _build_xlsx_text_layout(input_path)
    replacements = rendered_replacements(layout.text, redaction_map)
    changed_parts, _updated = _apply_replacements_to_cells(layout.cells, replacements)
    _write_xlsx_with_xml_parts(
        input_path,
        output_path,
        {name: layout.sheet_roots[name] for name in changed_parts},
    )
    scrub_office_package(output_path, redaction_map)


def _build_xlsx_text_layout(input_path: Path, *, include_workbook: bool = True) -> XlsxTextLayout:
    try:
        return _build_xlsx_text_layout_body(input_path, include_workbook=include_workbook)
    except MemoryError as exc:
        raise RuntimeError("有一个工作表过大，无法处理，请拆分后重试。") from exc


def _build_xlsx_text_layout_body(input_path: Path, *, include_workbook: bool = True) -> XlsxTextLayout:
    style_bundle = _load_style_bundle(input_path)
    shared_strings, shared_string_runs, sheets, workbook_root = _read_workbook_with_root(
        input_path,
        theme_colors=style_bundle.get("theme_colors"),
        indexed_colors=style_bundle.get("indexed_colors"),
        include_runs=include_workbook,
    )
    date_styles = style_bundle["date_styles"]
    cells: list[XlsxCell] = []
    blocks: list[TextBlock] = []
    parts: list[str] = []
    cursor = 0
    workbook_sheets: list[dict] = []

    def add_text(text: str) -> None:
        nonlocal cursor
        if not text:
            return
        parts.append(text)
        cursor += len(text)

    for sheet_index, (name, part_name, root, sheet_el) in enumerate(sheets):
        _report_xlsx_progress(
            "xlsx_read",
            sheet_index,
            len(sheets),
            1,
            8,
            f"正在读取第 {sheet_index + 1}/{len(sheets)} 个工作表",
        )
        if sheet_index:
            add_text("\n")
        sheet_start = cursor
        if len(sheets) > 1 or not _DEFAULT_SHEET_NAME_RE.fullmatch(name.strip()):
            start = cursor
            add_text(name)
            if sheet_el is not None and cursor > start:
                cells.append(
                    XlsxCell(
                        element=sheet_el,
                        part_name="xl/workbook.xml",
                        text=name,
                        start=start,
                        end=cursor,
                        role=None,
                    )
                )
                blocks.append(
                    TextBlock(kind="sheet_name", start=start, end=cursor, role=None)
                )
            add_text("\n")

        xml_rows = _iter_rows(root)
        party_columns = infer_party_columns(
            xml_rows, shared_strings, date_styles, style_bundle
        )
        merges = _parse_merges(root)
        if any((r2 - r1 + 1) * (c2 - c1 + 1) > _MAX_SHEET_CELLS for r1, c1, r2, c2 in merges):
            raise RuntimeError("合并单元格范围超过 200 万格，请缩小有效区域后处理。")
        covered = _covered_merge_cells(merges) if include_workbook else set()
        merge_span = {
            (row, col): (max_col - col + 1, max_row - row + 1)
            for row, col, max_row, max_col in merges
        }
        row_map = _row_map(xml_rows)
        width, height = _used_extent(root, row_map, merges)
        if width * height > _MAX_SHEET_CELLS:
            raise RuntimeError("表格有效区域超过 200 万格，请拆分或清理远端格式单元格后处理。")
        sheet_rows: list[dict] = []
        col_styles = _parse_column_styles(root, width) if include_workbook else []

        for row_index in share_cpu_with_previews(range(height)):
            row_el = row_map.get(row_index)
            cells_by_col = _row_cells_by_col(row_el)
            visual_cells: list[dict] = []
            for col in share_cpu_with_previews(range(width)):
                if col:
                    add_text("\t")
                cell = cells_by_col.get(col)
                text = _cell_text(cell, shared_strings, date_styles, style_bundle) if cell is not None else ""
                start = cursor
                add_text(text)
                if cell is not None and cursor > start:
                    role = party_columns.get(col) if row_index > 0 else None
                    cells.append(
                        XlsxCell(
                            element=cell,
                            part_name=part_name,
                            text=text,
                            start=start,
                            end=cursor,
                            role=role,
                            sheet_name=name,
                            row=row_index + 1,
                            column=col,
                            is_formula=cell.find(FORMULA_TAG) is not None,
                        )
                    )
                    blocks.append(
                        TextBlock(kind="table_cell", start=start, end=cursor, role=role)
                    )
                if not include_workbook or (row_index, col) in covered:
                    continue
                colspan, rowspan = merge_span.get((row_index, col), (1, 1))
                cell_payload: dict = {
                    "c": col,
                    "text": text,
                    "start": start,
                    "end": cursor,
                    "colspan": colspan,
                    "rowspan": rowspan,
                    "style": _cell_style(
                        cell,
                        style_bundle,
                        row_el=row_el,
                        col_style_idx=col_styles[col] if col < len(col_styles) else None,
                    ),
                }
                runs = _cell_runs(cell, shared_string_runs, style_bundle)
                if runs and "".join(run["text"] for run in runs) == text:
                    cell_payload["runs"] = runs
                visual_cells.append(cell_payload)
            add_text("\n")
            if include_workbook:
                sheet_rows.append(
                    {
                        "number": row_index + 1,
                        "height": _row_height_px(row_el, root),
                        "hidden": _is_hidden(row_el),
                        "cells": visual_cells,
                    }
                )

        for hf_tag_name in _HEADER_FOOTER_TAG_NAMES:
            for hf_el in root.iter(f"{{{SPREADSHEET_NAMESPACE}}}{hf_tag_name}"):
                hf_text = hf_el.text or ""
                if not hf_text.strip():
                    continue
                start = cursor
                add_text(hf_text)
                cells.append(
                    XlsxCell(
                        element=hf_el,
                        part_name=part_name,
                        text=hf_text,
                        start=start,
                        end=cursor,
                        role=None,
                    )
                )
                blocks.append(
                    TextBlock(kind="header_footer", start=start, end=cursor, role=None)
                )
                add_text("\n")

        if include_workbook:
            workbook_sheets.append(
                {
                    "name": name,
                    "start": sheet_start,
                    "end": cursor,
                    "columns": _parse_columns(root, width),
                    "rows": sheet_rows,
                }
            )

    report_progress("xlsx_read", 8, 100, "工作簿读取完成")
    sheet_roots = {part_name: root for _name, part_name, root, _sheet_el in sheets}
    if workbook_root is not None:
        sheet_roots["xl/workbook.xml"] = workbook_root
    return XlsxTextLayout(
        cells=cells,
        blocks=blocks,
        text="".join(parts),
        sheet_roots=sheet_roots,
        workbook={"styleVersion": WORKBOOK_STYLE_VERSION, "sheets": workbook_sheets},
    )


def _plan_column_rules(layout: XlsxTextLayout, rules: list[dict]) -> tuple[set[tuple[int, int]], list[EntityItem]]:
    """O(cells + matched columns × rules); excluded cells never reach regex or NER."""
    if not rules:
        return set(), []
    header_rows = {rule["header_row"] for rule in rules}
    headers = {(cell.sheet_name, cell.row, cell.column): cell.text.strip() for cell in layout.cells if cell.row in header_rows}
    by_column: dict[tuple[str, int], list[dict]] = {}
    protected: set[tuple[int, int]] = set()
    for rule in rules:
        matcher = compile_header_pattern(rule["header"]["match"], rule["header"]["pattern"])
        for (sheet, row, col), text in headers.items():
            if row == rule["header_row"] and (not rule["sheets"] or sheet in rule["sheets"]) and matcher(text):
                by_column.setdefault((sheet, col), []).append(rule)
    forced = []
    for cell in layout.cells:
        candidates = by_column.get((cell.sheet_name, cell.column), ())
        if not candidates:
            continue
        if cell.is_formula or any(cell.row == rule["header_row"] for rule in candidates):
            protected.add((cell.start, cell.end))
            continue
        rule = next((rule for rule in candidates if rule["start_row"] <= cell.row <= rule["end_row"]), None)
        if rule is None:
            continue
        protected.add((cell.start, cell.end))
        if rule["action"] == "redact" and cell.text.strip():
            forced.append(EntityItem(id=f"COLUMN_{len(forced) + 1:06d}", original_text=cell.text, redacted_text="", entity_type=rule["entity_type"], source="column_rule", confidence=1.0, start=cell.start, end=cell.end, confirmed=True, role=cell.role, rule_id=rule["id"]))
    return protected, forced


def infer_party_columns(
    rows: list[ET.Element],
    shared_strings: list[str],
    date_styles: set[int] | None = None,
    style_bundle: dict | None = None,
) -> dict[int, str]:
    if not rows:
        return {}
    columns: dict[int, str] = {}
    for cell in _iter_row_cells(rows[0]):
        compact = re.sub(
            r"\s+",
            "",
            _cell_text(cell, shared_strings, date_styles, style_bundle),
        )
        for keyword, role in _PARTY_COLUMN_KEYWORDS:
            if keyword in compact:
                columns[_cell_col_index(cell)] = role
                break
    return columns


def _detect_xlsx_items(
    flat_text: str,
    blocks: list[TextBlock],
    *,
    enable_raner: bool,
    entity_types: object | None = None,
) -> list[EntityItem]:
    from ...domain.lexicon import LocalLexicon, bind_lexicon, reset_lexicon
    from pathlib import Path

    allowed = normalize_entity_types(entity_types)
    model_types = configured_ner_supported_types(enable_raner=enable_raner)
    recognizer = (
        ConfiguredNERRecognizer(enable_raner=enable_raner)
        if model_types and (allowed is None or model_types.intersection(allowed))
        else None
    )
    items: list[EntityItem] = []
    model_blocks: list[TextBlock] = []
    # Identical cells (repeated names, codes, notes) share one regex pass.
    seen_rules: dict[str, list[EntityItem]] = {}

    scratch_token = bind_lexicon(LocalLexicon(Path(":memory:")))
    try:
        for block_index, block in enumerate(blocks):
            if block_index % 400 == 0:
                raise_if_cancelled()
                _report_xlsx_progress(
                    "xlsx_rules",
                    block_index,
                    len(blocks),
                    8,
                    18,
                    f"正在扫描单元格 {block_index}/{len(blocks)}",
                )
            block_text = flat_text[block.start : block.end]
            if block.kind == "header_footer":
                block_text = _EXCEL_HF_CODE_RE.sub(lambda m: " " * len(m.group(0)), block_text)
            if not block_text.strip():
                continue
            detected = seen_rules.get(block_text)
            if detected is None:
                detected = detect_entities(block_text, entity_types=allowed)
                seen_rules[block_text] = detected
            if recognizer is not None:
                model_blocks.append(block)
            if detected:
                items.extend(
                    _offset_xlsx_item(item, block.start, role=block.role) for item in detected
                )
    finally:
        reset_lexicon(scratch_token)

    report_progress("xlsx_rules", 18, 100, "规则扫描完成")
    if recognizer is not None:
        items.extend(_detect_xlsx_model_batches(recognizer, flat_text, model_blocks))
    else:
        report_progress("xlsx_model", 70, 100, "敏感信息识别完成")
    from ...recognition.rules.format_rules import detect_tabular_bare_money

    items.extend(detect_tabular_bare_money(flat_text, blocks, allowed))
    report_progress("xlsx_merge", 72, 100, "正在合并表格识别结果")
    propagated = _propagate_xlsx_cell_entities(flat_text, blocks, items)
    report_progress("xlsx_merge", 78, 100, "表格识别结果合并完成")
    return propagated


class _AcNode:
    __slots__ = ("next", "fail", "out")

    def __init__(self) -> None:
        self.next: dict[str, _AcNode] = {}
        self.fail: _AcNode | None = None
        self.out: list[str] = []


def _aho_build(words: list[str]) -> _AcNode:
    """Aho-Corasick over the distinct cell values that should repeat across the sheet."""
    from collections import deque

    root = _AcNode()
    for word in words:
        node = root
        for ch in word:
            nxt = node.next.get(ch)
            if nxt is None:
                nxt = _AcNode()
                node.next[ch] = nxt
            node = nxt
        node.out.append(word)
    queue: deque[_AcNode] = deque()
    for node in root.next.values():
        node.fail = root
        queue.append(node)
    while queue:
        current = queue.popleft()
        for ch, nxt in current.next.items():
            queue.append(nxt)
            fail = current.fail
            while fail is not None and ch not in fail.next:
                fail = fail.fail
            nxt.fail = fail.next[ch] if fail is not None and ch in fail.next else root
            if nxt.fail is not None and nxt.fail.out:
                nxt.out = nxt.out + nxt.fail.out
    return root


def _aho_find(root: _AcNode, text: str):
    node = root
    for index, ch in enumerate(text):
        while node is not root and ch not in node.next:
            node = node.fail if node.fail is not None else root
        node = node.next.get(ch, root)
        for word in node.out:
            yield index - len(word) + 1, word


def _propagate_xlsx_cell_entities(
    flat_text: str,
    blocks: list[TextBlock],
    items: list[EntityItem],
) -> list[EntityItem]:
    """Propagate any entity detected in an Excel cell across all cells in the workbook."""
    if not items or not blocks:
        return items
    by_value: dict[str, EntityItem] = {}
    for item in sorted(
        items,
        key=lambda x: (len(x.original_text or ""), float(x.confidence or 0.0)),
        reverse=True,
    ):
        val = (item.original_text or "").strip()
        compact = re.sub(r"\s+", "", val)
        if not val or val != item.original_text or len(compact) < 2:
            continue
        if item.entity_type == "EMPTY_FIELD":
            continue
        by_value.setdefault(val, item)

    if not by_value:
        return items

    from ...domain.redaction_config import has_valid_numeric_boundary

    existing_spans = {(item.start, item.end) for item in items}
    additions: list[EntityItem] = []
    alnum_values = {val for val in by_value if re.fullmatch(r"[A-Za-z0-9._%+\-@]+", val)}
    root = _aho_build(list(by_value))

    for block_index, block in enumerate(blocks):
        if block_index % 400 == 0:
            raise_if_cancelled()
        cell_text = flat_text[block.start : block.end]
        if not cell_text or not cell_text.strip():
            continue
        for idx, val in _aho_find(root, cell_text):
            if idx < 0:
                continue
            end_idx = idx + len(val)
            if not has_valid_numeric_boundary(cell_text, idx, end_idx):
                continue
            if val in alnum_values:
                before = cell_text[idx - 1] if idx > 0 else ""
                after = cell_text[end_idx] if end_idx < len(cell_text) else ""
                if (before and before.isalnum()) or (after and after.isalnum()):
                    continue
            abs_start = block.start + idx
            abs_end = block.start + end_idx
            if (abs_start, abs_end) in existing_spans:
                continue
            proto = by_value[val]
            additions.append(
                _offset_xlsx_item(
                    replace(
                        proto,
                        id="",
                        source="repeat-consistency",
                        start=idx,
                        end=end_idx,
                        confirmed=False,
                    ),
                    block.start,
                    role=block.role,
                )
            )
            existing_spans.add((abs_start, abs_end))

    return items + additions


# Across a line break the model reads neighbouring cells as one entity (常青 + 采购部) and the
# cross-cell span is dropped, losing the name; 。 ends the sentence for it.
_MODEL_CELL_SEPARATOR = "。"


def _model_block_text(flat_text: str, block: TextBlock) -> str:
    text = flat_text[block.start : block.end]
    if block.kind == "header_footer":
        text = _EXCEL_HF_CODE_RE.sub(lambda m: " " * len(m.group(0)), text)
    return text


def _detect_xlsx_model_batches(
    recognizer: ConfiguredNERRecognizer,
    flat_text: str,
    blocks: list[TextBlock],
) -> list[EntityItem]:
    """Run RaNER once per distinct cell text, then stamp the hits onto every copy."""
    groups: dict[str, list[TextBlock]] = {}
    order: list[str] = []
    for block in blocks:
        text = _model_block_text(flat_text, block)
        if not text.strip():
            continue
        if text not in groups:
            groups[text] = []
            order.append(text)
        groups[text].append(block)

    limit = max(64, int(getattr(recognizer, "max_chunk_size", 450)))
    batches: list[list[str]] = []
    current: list[str] = []
    current_length = 0
    for text in order:
        extra = len(text) + (len(_MODEL_CELL_SEPARATOR) if current else 0)
        if current and current_length + extra > limit:
            batches.append(current)
            current = []
            current_length = 0
            extra = len(text)
        current.append(text)
        current_length += extra
    if current:
        batches.append(current)

    items: list[EntityItem] = []
    for batch_index, batch in enumerate(batches):
        _report_xlsx_progress(
            "xlsx_model",
            batch_index,
            len(batches),
            18,
            70,
            f"正在识别第 {batch_index + 1}/{len(batches)} 批单元格",
        )
        parts: list[str] = []
        windows: list[tuple[int, int, str]] = []
        cursor = 0
        for text in batch:
            if parts:
                parts.append(_MODEL_CELL_SEPARATOR)
                cursor += len(_MODEL_CELL_SEPARATOR)
            start = cursor
            parts.append(text)
            cursor += len(text)
            windows.append((start, cursor, text))
        for item in recognizer.detect("".join(parts)):
            owner = next(
                (
                    (start, text)
                    for start, end, text in windows
                    if start <= item.start < item.end <= end
                ),
                None,
            )
            if owner is None:
                continue
            local_start, text = owner
            local_item = replace(
                item,
                start=item.start - local_start,
                end=item.end - local_start,
            )
            for block in groups[text]:
                items.append(_offset_xlsx_item(local_item, block.start, role=block.role))
        _report_xlsx_progress(
            "xlsx_model",
            batch_index + 1,
            len(batches),
            18,
            70,
            "敏感信息识别完成"
            if batch_index + 1 == len(batches)
            else f"已识别 {batch_index + 1}/{len(batches)} 批单元格",
        )
    if not batches:
        report_progress("xlsx_model", 70, 100, "敏感信息识别完成")
    return items


def _offset_xlsx_item(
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


def _apply_replacements_to_cells(
    cells: list[XlsxCell], replacements: list[tuple[int, int, str]]
) -> tuple[set[str], dict[tuple[int, int], str]]:
    changed_parts: set[str] = set()
    updated: dict[tuple[int, int], str] = {}
    if not replacements or not cells:
        return changed_parts, updated
    sorted_repl = sorted(replacements, key=lambda item: (item[0], item[1]))
    repl_ends = [item[1] for item in sorted_repl]
    n_repl = len(sorted_repl)
    for cell in cells:
        idx = bisect_left(repl_ends, cell.start + 1)
        overlapping: list[tuple[int, int, str]] = []
        while idx < n_repl and sorted_repl[idx][0] < cell.end:
            if sorted_repl[idx][1] > cell.start:
                overlapping.append(sorted_repl[idx])
            idx += 1
        if not overlapping:
            continue

        new_text = cell.text
        formula_pairs: list[tuple[str, str]] = []
        for start, end, replacement in sorted(overlapping, key=lambda item: item[0], reverse=True):
            local_start = max(start, cell.start) - cell.start
            local_end = min(end, cell.end) - cell.start
            orig_slice = cell.text[local_start:local_end]
            if orig_slice and orig_slice != replacement:
                formula_pairs.append((orig_slice, replacement))
            new_text = new_text[:local_start] + replacement + new_text[local_end:]

        if new_text != cell.text:
            _set_cell_text(cell.element, new_text, formula_pairs=formula_pairs)
            changed_parts.add(cell.part_name)
            updated[(cell.start, cell.end)] = new_text
    return changed_parts, updated


def _apply_replacements_to_text(text: str, replacements: list[tuple[int, int, str]]) -> str:
    if not replacements:
        return text
    ordered = sorted(replacements, key=lambda item: (item[0], item[1]))
    valid = [item for item in ordered if 0 <= item[0] <= item[1] <= len(text)]
    if any(current[0] < previous[1] for previous, current in zip(valid, valid[1:])):
        out = text
        for start, end, replacement in reversed(valid):
            out = out[:start] + replacement + out[end:]
        return out
    parts: list[str] = []
    cursor = 0
    for start, end, replacement in valid:
        parts.append(text[cursor:start])
        parts.append(replacement)
        cursor = end
    parts.append(text[cursor:])
    return "".join(parts)


def _workbook_with_updated_cells(
    workbook: dict,
    cells: list[XlsxCell],
    updated: dict[tuple[int, int], str],
) -> dict:
    """Project replacement text onto the grid without parsing the written xlsx again."""
    by_span = {(cell.start, cell.end): updated.get((cell.start, cell.end), cell.text) for cell in cells}
    name_cells = [cell for cell in cells if cell.part_name == "xl/workbook.xml"]
    sheets = workbook.get("sheets") or []
    name_index = 0
    sheets_out: list[dict] = []
    changed = False
    for sheet in sheets:
        name = sheet.get("name") or ""
        if name_index < len(name_cells) and (
            len(sheets) > 1 or not _DEFAULT_SHEET_NAME_RE.fullmatch(str(name).strip())
        ):
            name_cell = name_cells[name_index]
            name_index += 1
            name = by_span.get((name_cell.start, name_cell.end), name)
        rows_out: list[dict] = []
        rows_changed = False
        for row in sheet.get("rows") or []:
            row_cells = row.get("cells") or []
            cells_out: list[dict] = []
            row_changed = False
            for cell in row_cells:
                new_text = by_span.get((cell.get("start"), cell.get("end")))
                if new_text is not None and new_text != cell.get("text"):
                    cells_out.append({**cell, "text": new_text})
                    row_changed = True
                else:
                    cells_out.append(cell)
            if row_changed:
                rows_out.append({**row, "cells": cells_out})
                rows_changed = True
            else:
                rows_out.append(row)
        if rows_changed or name != sheet.get("name"):
            sheets_out.append({**sheet, "name": name, "rows": rows_out})
            changed = True
        else:
            sheets_out.append(sheet)
    if not changed:
        return workbook
    return {**workbook, "sheets": sheets_out}


def _set_cell_text(
    cell: ET.Element,
    text: str,
    *,
    formula_pairs: list[tuple[str, str]] | None = None,
) -> None:
    if cell.tag == SHEET_TAG:
        cell.set("name", text)
        return
    if cell.tag in _HEADER_FOOTER_TAGS:
        cell.text = text
        return
    formula = cell.find(FORMULA_TAG)
    if formula is not None:
        if formula.text and formula_pairs:
            updated_formula = formula.text
            for orig_slice, replacement in formula_pairs:
                if orig_slice in updated_formula:
                    updated_formula = updated_formula.replace(orig_slice, replacement)
            formula.text = updated_formula
        cell.set("t", "str")
        for child in list(cell):
            if child.tag in {VALUE_TAG, INLINE_TAG}:
                cell.remove(child)
        val_node = ET.SubElement(cell, VALUE_TAG)
        val_node.text = text
        if text != (text.strip() if text else text) or "\n" in text or "\r" in text:
            val_node.set(XML_SPACE, "preserve")
        return
    cell.set("t", "inlineStr")
    for child in list(cell):
        if child.tag in {VALUE_TAG, INLINE_TAG, FORMULA_TAG}:
            cell.remove(child)
    inline = ET.SubElement(cell, INLINE_TAG)
    node = ET.SubElement(inline, TEXT_TAG)
    node.text = text
    if text != (text.strip() if text else text) or "\n" in text or "\r" in text:
        node.set(XML_SPACE, "preserve")


def _cell_text(
    cell: ET.Element,
    shared_strings: list[str],
    date_styles: set[int] | None = None,
    style_bundle: dict | None = None,
) -> str:
    cell_type = cell.get("t")
    if cell_type == "s":
        value = cell.find(VALUE_TAG)
        if value is None or not (value.text or "").strip():
            return ""
        try:
            index = int(value.text)
        except ValueError:
            return ""
        if 0 <= index < len(shared_strings):
            return shared_strings[index]
        return ""
    if cell_type == "inlineStr":
        inline = cell.find(INLINE_TAG)
        if inline is None:
            return ""
        return "".join(node.text or "" for node in inline.iter(TEXT_TAG))
    value = cell.find(VALUE_TAG)
    raw = value.text or "" if value is not None else ""
    if raw and cell_type in {None, "n", "str"}:
        style_index = _style_index(cell)
        xf = _style_xf(style_bundle, style_index)
        if xf and (
            (date_styles and style_index in date_styles)
            or _is_date_format(xf.get("num_fmt_id") or 0, xf.get("num_fmt") or "")
        ):
            try:
                return _excel_serial_to_text(float(raw), xf.get("num_fmt") or "")
            except ValueError:
                return raw
        if style_index is not None and date_styles and style_index in date_styles:
            try:
                return _excel_serial_to_text(float(raw))
            except ValueError:
                return raw
    return raw


def _style_index(cell: ET.Element) -> int | None:
    raw = cell.get("s")
    if not raw:
        return None
    try:
        return int(raw)
    except ValueError:
        return None


def _style_xf(style_bundle: dict | None, style_index: int | None) -> dict | None:
    if style_bundle is None or style_index is None:
        return None
    xfs = style_bundle.get("cell_xfs") or []
    if 0 <= style_index < len(xfs):
        return xfs[style_index]
    return None


def _excel_serial_to_text(value: float, format_code: str = "") -> str:
    moment = _EXCEL_EPOCH + timedelta(days=value)
    code = format_code or ""
    if "年" in code and "月" in code:
        if abs(value - int(value)) < 1e-9:
            return f"{moment.year}年{moment.month}月{moment.day}日"
        return f"{moment.year}年{moment.month}月{moment.day}日 {moment.strftime('%H:%M')}"
    if abs(value - int(value)) < 1e-9:
        return moment.strftime("%Y-%m-%d")
    return moment.strftime("%Y-%m-%d %H:%M")


def _load_date_style_indexes(input_path: Path) -> set[int]:
    return _load_style_bundle(input_path)["date_styles"]


def _is_date_format(fmt_id: int, format_code: str) -> bool:
    if fmt_id in _DATE_FMT_IDS:
        return True
    code = format_code.lower()
    return bool(code) and any(hint in code for hint in _DATE_FORMAT_HINTS)


def _sheet_grid(rows: list[ET.Element]) -> tuple[list[dict[int, ET.Element]], int]:
    parsed: list[dict[int, ET.Element]] = []
    width = 1
    for row in rows:
        cells_by_col: dict[int, ET.Element] = {}
        for cell in _iter_row_cells(row):
            index = _cell_col_index(cell)
            cells_by_col[index] = cell
            width = max(width, index + 1)
        parsed.append(cells_by_col)
    return parsed, width


def _iter_rows(root: ET.Element) -> list[ET.Element]:
    sheet_data = root.find(SHEET_DATA_TAG)
    if sheet_data is None:
        return [row for row in root.iter(ROW_TAG)]
    return [row for row in sheet_data if row.tag == ROW_TAG]


def _iter_row_cells(row: ET.Element) -> list[ET.Element]:
    cells = [cell for cell in row if cell.tag == CELL_TAG]
    return sorted(cells, key=_cell_col_index)


def _cell_col_index(cell: ET.Element | str) -> int:
    ref = cell.get("r") if isinstance(cell, ET.Element) else cell
    letters = "".join(char for char in (ref or "") if char.isalpha())
    if not letters:
        return 0
    index = 0
    for char in letters.upper():
        index = index * 26 + (ord(char) - 64)
    return index - 1


def _sheet_to_markdown(
    root: ET.Element,
    shared_strings: list[str],
    date_styles: set[int] | None = None,
) -> str:
    rows: list[list[str]] = []
    xml_rows = _iter_rows(root)
    if not xml_rows:
        return ""

    width = 1
    parsed: list[dict[int, str]] = []
    for row in xml_rows:
        values: dict[int, str] = {}
        for cell in _iter_row_cells(row):
            index = _cell_col_index(cell)
            values[index] = _escape_table_cell(_cell_text(cell, shared_strings, date_styles))
            width = max(width, index + 1)
        parsed.append(values)

    for values in parsed:
        rows.append([values.get(index, "") for index in range(width)])

    if not any(any(cell for cell in row) for row in rows):
        return ""

    header = rows[0]
    separator = ["---"] * width
    body = rows[1:]
    lines = [
        "| " + " | ".join(header) + " |",
        "| " + " | ".join(separator) + " |",
    ]
    lines.extend("| " + " | ".join(row) + " |" for row in body)
    return "\n".join(lines)


def _escape_table_cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")


def _layout_to_extract_text(text: str) -> str:
    cleaned = text.replace("\t", "\n")
    return "\n".join(line for line in cleaned.splitlines() if line.strip())


def _row_map(rows: list[ET.Element]) -> dict[int, ET.Element]:
    mapping: dict[int, ET.Element] = {}
    fallback = 0
    for row in rows:
        raw = row.get("r")
        if raw:
            try:
                index = int(raw) - 1
            except ValueError:
                index = fallback
        else:
            index = fallback
        mapping[index] = row
        fallback = index + 1
    return mapping


def _row_cells_by_col(row: ET.Element | None) -> dict[int, ET.Element]:
    if row is None:
        return {}
    cells: dict[int, ET.Element] = {}
    next_index = 0
    for cell in row:
        if cell.tag != CELL_TAG:
            continue
        if cell.get("r"):
            index = _cell_col_index(cell)
        else:
            index = next_index
        cells[index] = cell
        next_index = index + 1
    return cells


def _used_extent(
    root: ET.Element,
    row_map: dict[int, ET.Element],
    merges: list[tuple[int, int, int, int]],
) -> tuple[int, int]:
    width = 1
    height = 1
    for row_index, row in share_cpu_with_previews(row_map.items()):
        height = max(height, row_index + 1)
        for col in _row_cells_by_col(row):
            width = max(width, col + 1)
    for row, col, max_row, max_col in merges:
        height = max(height, max_row + 1)
        width = max(width, max_col + 1)
        height = max(height, row + 1)
        width = max(width, col + 1)
    dimension = root.find(DIMENSION_TAG)
    ref = dimension.get("ref") if dimension is not None else None
    if ref:
        _r1, _c1, max_row, max_col = _parse_a1_range(ref)
        if max_row + 1 <= height + 32 and max_col + 1 <= width + 16:
            height = max(height, max_row + 1)
            width = max(width, max_col + 1)
    return width, height


def _parse_merges(root: ET.Element) -> list[tuple[int, int, int, int]]:
    merges: list[tuple[int, int, int, int]] = []
    for node in root.iter(MERGE_CELL_TAG):
        ref = node.get("ref")
        if not ref:
            continue
        merges.append(_parse_a1_range(ref))
    return merges


def _covered_merge_cells(
    merges: list[tuple[int, int, int, int]],
) -> set[tuple[int, int]]:
    covered: set[tuple[int, int]] = set()
    for row, col, max_row, max_col in merges:
        for r in range(row, max_row + 1):
            for c in range(col, max_col + 1):
                if (r, c) != (row, col):
                    covered.add((r, c))
    return covered


def _parse_a1_range(ref: str) -> tuple[int, int, int, int]:
    start, end = ref.split(":", 1) if ":" in ref else (ref, ref)
    row1, col1 = _a1_to_row_col(start)
    row2, col2 = _a1_to_row_col(end)
    return min(row1, row2), min(col1, col2), max(row1, row2), max(col1, col2)


def _a1_to_row_col(cell_ref: str) -> tuple[int, int]:
    letters = "".join(char for char in cell_ref if char.isalpha())
    digits = "".join(char for char in cell_ref if char.isdigit())
    row = int(digits) - 1 if digits else 0
    return row, _cell_col_index(letters or "A")


def _parse_columns(root: ET.Element, width: int) -> list[dict]:
    default_width = 8.43
    fmt = root.find(SHEET_FORMAT_TAG)
    if fmt is not None and fmt.get("defaultColWidth"):
        try:
            default_width = float(fmt.get("defaultColWidth") or default_width)
        except ValueError:
            pass
    widths = [default_width] * width
    hidden = [False] * width
    for col in root.iter(COL_TAG):
        try:
            start = int(col.get("min") or 1) - 1
            end = int(col.get("max") or start + 1) - 1
        except ValueError:
            continue
        try:
            col_width = float(col.get("width") or default_width)
        except ValueError:
            col_width = default_width
        is_hidden = _is_hidden(col)
        for index in range(max(0, start), min(width, end + 1)):
            widths[index] = col_width
            hidden[index] = is_hidden
    return [
        {"width": _col_width_px(value), "hidden": flag}
        for value, flag in zip(widths, hidden)
    ]


def _col_width_px(width: float) -> int:
    if width <= 0:
        return 24
    return max(24, round(width * 8))


def _row_height_px(row: ET.Element | None, root: ET.Element) -> int:
    default_pt = 15.0
    fmt = root.find(SHEET_FORMAT_TAG)
    if fmt is not None and fmt.get("defaultRowHeight"):
        try:
            default_pt = float(fmt.get("defaultRowHeight") or default_pt)
        except ValueError:
            pass
    if row is not None and row.get("ht"):
        try:
            default_pt = float(row.get("ht") or default_pt)
        except ValueError:
            pass
    return max(18, round(default_pt * 96 / 72))


def _is_hidden(node: ET.Element | None) -> bool:
    if node is None:
        return False
    return node.get("hidden") in {"1", "true"}


def _parse_column_styles(root: ET.Element, width: int) -> list[int | None]:
    styles: list[int | None] = [None] * width
    for col in root.iter(COL_TAG):
        raw_style = col.get("style")
        if raw_style is None:
            continue
        try:
            style_idx = int(raw_style)
            start = int(col.get("min") or 1) - 1
            end = int(col.get("max") or start + 1) - 1
        except ValueError:
            continue
        for index in range(max(0, start), min(width, end + 1)):
            styles[index] = style_idx
    return styles


def _cell_style(
    cell: ET.Element | None,
    style_bundle: dict,
    *,
    row_el: ET.Element | None = None,
    col_style_idx: int | None = None,
) -> dict:
    styles = style_bundle.get("cell_xfs") or []
    if not styles:
        return {}
    raw = cell.get("s") if cell is not None else None
    if raw is None and row_el is not None and row_el.get("customFormat") in {"1", "true"}:
        raw = row_el.get("s")
    if raw is None and col_style_idx is not None:
        index = col_style_idx
    elif raw is not None:
        try:
            index = int(raw)
        except ValueError:
            return {}
    elif cell is not None:
        index = 0
    else:
        return {}
    if index < 0 or index >= len(styles):
        return {}
    return styles[index].get("style") or {}


def _load_indexed_colors(root: ET.Element) -> list[str]:
    colors_node = root.find(f"{{{SPREADSHEET_NAMESPACE}}}colors")
    if colors_node is None:
        return list(_INDEXED_COLORS)
    indexed_node = colors_node.find(f"{{{SPREADSHEET_NAMESPACE}}}indexedColors")
    if indexed_node is None:
        return list(_INDEXED_COLORS)
    custom: list[str] = []
    for item in indexed_node:
        if item.tag != f"{{{SPREADSHEET_NAMESPACE}}}rgbColor":
            continue
        rgb = item.get("rgb")
        if rgb:
            custom.append(_normalize_rgb(rgb).lstrip("#"))
        else:
            custom.append("000000")
    return custom or list(_INDEXED_COLORS)


def _load_style_bundle(input_path: Path) -> dict:
    empty = {
        "date_styles": set(),
        "cell_xfs": [],
        "num_fmt_ids": set(),
        "theme_colors": list(_DEFAULT_THEME_COLORS.values()),
        "indexed_colors": list(_INDEXED_COLORS),
    }
    try:
        with zipfile.ZipFile(input_path) as archive:
            names = set(archive.namelist())
            theme_colors = _load_theme_colors(archive, names)
            if "xl/styles.xml" not in names:
                empty["theme_colors"] = theme_colors
                return empty
            root = ET.fromstring(archive.read("xl/styles.xml"))
    except (zipfile.BadZipFile, KeyError, ET.ParseError, EOFError, OSError) as exc:
        raise ValueError("无法读取 Excel 表格：文件已损坏或不是有效的 .xlsx 格式") from exc

    indexed_colors = _load_indexed_colors(root)
    custom_formats: dict[int, str] = {}
    for node in root.iter(f"{{{SPREADSHEET_NAMESPACE}}}numFmt"):
        try:
            fmt_id = int(node.get("numFmtId") or 0)
        except ValueError:
            continue
        custom_formats[fmt_id] = str(node.get("formatCode") or "")

    fonts = [
        _parse_font(node, theme_colors, indexed_colors)
        for node in _xf_children(root, "fonts", "font")
    ]
    fills = [
        _parse_fill(node, theme_colors, indexed_colors)
        for node in _xf_children(root, "fills", "fill")
    ]
    borders = [
        _parse_border(node, theme_colors, indexed_colors)
        for node in _xf_children(root, "borders", "border")
    ]

    style_xfs = [
        _compose_cell_style(xf, fonts, fills, borders)
        for xf in _xf_children(root, "cellStyleXfs", "xf")
    ]
    date_styles: set[int] = set()
    cell_xfs: list[dict] = []
    for index, xf in enumerate(_xf_children(root, "cellXfs", "xf")):
        try:
            fmt_id = int(xf.get("numFmtId") or 0)
        except ValueError:
            fmt_id = 0
        format_code = custom_formats.get(fmt_id, "")
        if _is_date_format(fmt_id, format_code):
            date_styles.add(index)
        parent = _indexed(style_xfs, xf.get("xfId"))
        style = _compose_cell_style(xf, fonts, fills, borders, parent=parent)
        cell_xfs.append(
            {
                "num_fmt": format_code or str(fmt_id),
                "num_fmt_id": fmt_id,
                "style": style,
            }
        )
    return {
        "date_styles": date_styles,
        "cell_xfs": cell_xfs,
        "num_fmt_ids": set(custom_formats) | _DATE_FMT_IDS,
        "theme_colors": theme_colors,
        "indexed_colors": indexed_colors,
    }


def _xf_children(root: ET.Element, parent: str, child: str) -> list[ET.Element]:
    node = root.find(f"{{{SPREADSHEET_NAMESPACE}}}{parent}")
    if node is None:
        return []
    return [item for item in node if item.tag == f"{{{SPREADSHEET_NAMESPACE}}}{child}"]


def _compose_cell_style(
    xf: ET.Element,
    fonts: list[dict],
    fills: list[dict],
    borders: list[dict],
    parent: dict | None = None,
) -> dict:
    style: dict = dict(parent or {})
    if _should_apply(xf, "applyFont", xf.get("fontId")):
        font = _indexed(fonts, xf.get("fontId"))
        for key in ("bold", "italic", "underline", "strike", "fontFamily", "fontSize", "color"):
            style.pop(key, None)
        style.update(font)
    if _should_apply(xf, "applyFill", xf.get("fillId")):
        fill = _indexed(fills, xf.get("fillId"))
        style.pop("background", None)
        style.update(fill)
    if _should_apply(xf, "applyBorder", xf.get("borderId")):
        border = _indexed(borders, xf.get("borderId"))
        if border:
            style["borders"] = border
        else:
            style.pop("borders", None)
    alignment = xf.find(f"{{{SPREADSHEET_NAMESPACE}}}alignment")
    if alignment is not None and xf.get("applyAlignment") != "0":
        horizontal = alignment.get("horizontal")
        vertical = alignment.get("vertical")
        if horizontal:
            style["align"] = horizontal
        if vertical:
            style["valign"] = "middle" if vertical == "center" else vertical
        if alignment.get("wrapText") in {"1", "true"}:
            style["wrap"] = True
        rotation = alignment.get("textRotation")
        if rotation is not None:
            try:
                style["textRotation"] = int(rotation)
            except ValueError:
                pass
    return style


def _should_apply(xf: ET.Element, flag: str, raw_id: str | None) -> bool:
    applied = xf.get(flag)
    if applied == "0":
        return False
    if applied == "1":
        return True
    return raw_id not in {None, "0"} or xf.get("xfId") in {None, "0"}


def _indexed(items: list[dict], raw: str | None) -> dict:
    if raw is None or not items:
        return {}
    try:
        index = int(raw)
    except ValueError:
        return {}
    if 0 <= index < len(items):
        return items[index]
    return {}


def _xml_bool(node: ET.Element | None) -> bool | None:
    if node is None:
        return None
    val = node.get("val")
    if val is None:
        return True
    return val.strip().lower() not in {"0", "false", "off", "none"}


def _parse_font(
    node: ET.Element,
    theme_colors: list[str],
    indexed_colors: list[str] | None = None,
    *,
    is_run: bool = False,
) -> dict:
    style: dict = {}
    bold = _xml_bool(node.find(f"{{{SPREADSHEET_NAMESPACE}}}b"))
    if bold is True or (is_run and bold is False):
        style["bold"] = bold
    italic = _xml_bool(node.find(f"{{{SPREADSHEET_NAMESPACE}}}i"))
    if italic is True or (is_run and italic is False):
        style["italic"] = italic
    underline = _xml_bool(node.find(f"{{{SPREADSHEET_NAMESPACE}}}u"))
    if underline is True:
        style["underline"] = True
    strike = _xml_bool(node.find(f"{{{SPREADSHEET_NAMESPACE}}}strike"))
    if strike is True:
        style["strike"] = True
    name = node.find(f"{{{SPREADSHEET_NAMESPACE}}}name")
    if name is None:
        name = node.find(f"{{{SPREADSHEET_NAMESPACE}}}rFont")
    if name is not None and name.get("val"):
        style["fontFamily"] = name.get("val")
    size = node.find(f"{{{SPREADSHEET_NAMESPACE}}}sz")
    if size is not None and size.get("val"):
        try:
            style["fontSize"] = round(float(size.get("val") or 11) * 96 / 72, 1)
        except ValueError:
            pass
    color = _color_to_hex(node.find(f"{{{SPREADSHEET_NAMESPACE}}}color"), theme_colors, indexed_colors)
    if color:
        style["color"] = color
    return style


def _parse_fill(
    node: ET.Element,
    theme_colors: list[str],
    indexed_colors: list[str] | None = None,
) -> dict:
    pattern = node.find(f"{{{SPREADSHEET_NAMESPACE}}}patternFill")
    if pattern is None:
        return {}
    kind = pattern.get("patternType") or ""
    if kind in {"", "none"}:
        return {}
    fg = _color_to_hex(pattern.find(f"{{{SPREADSHEET_NAMESPACE}}}fgColor"), theme_colors, indexed_colors)
    bg = _color_to_hex(pattern.find(f"{{{SPREADSHEET_NAMESPACE}}}bgColor"), theme_colors, indexed_colors)
    if kind == "gray125" and not fg and not bg:
        return {}
    color = fg or bg
    if not color:
        return {}
    return {"background": color}


_BORDER_CSS = {
    "thin": "1px solid",
    "hair": "1px solid",
    "medium": "2px solid",
    "thick": "3px solid",
    "dashed": "1px dashed",
    "mediumDashed": "2px dashed",
    "dashDot": "1px dashed",
    "mediumDashDot": "2px dashed",
    "dashDotDot": "1px dashed",
    "mediumDashDotDot": "2px dashed",
    "slantDashDot": "2px dashed",
    "dotted": "1px dotted",
    "double": "3px double",
}


def _parse_border(
    node: ET.Element,
    theme_colors: list[str],
    indexed_colors: list[str] | None = None,
) -> dict:
    borders: dict[str, str] = {}
    for side in ("left", "right", "top", "bottom"):
        child = node.find(f"{{{SPREADSHEET_NAMESPACE}}}{side}")
        style_name = child.get("style") if child is not None else None
        if not style_name or style_name == "none":
            continue
        color = _color_to_hex(child.find(f"{{{SPREADSHEET_NAMESPACE}}}color"), theme_colors, indexed_colors) or "#000000"
        prefix = _BORDER_CSS.get(style_name)
        borders[side] = f"{prefix} {color}" if prefix and prefix != "1px solid" else color
    return borders


def _color_to_hex(
    node: ET.Element | None,
    theme_colors: list[str],
    indexed_colors: list[str] | None = None,
) -> str | None:
    if node is None:
        return None
    if node.get("auto") in {"1", "true"}:
        return None
    rgb = node.get("rgb")
    if rgb:
        return _normalize_rgb(rgb)
    theme = node.get("theme")
    if theme is not None:
        try:
            color = theme_colors[int(theme)]
        except (ValueError, IndexError):
            return None
        tint = node.get("tint")
        if tint:
            try:
                color = _apply_tint(color, float(tint))
            except ValueError:
                pass
        return f"#{color}"
    indexed = node.get("indexed")
    if indexed is not None:
        try:
            index = int(indexed)
        except ValueError:
            return None
        # OOXML system auto colors: 64=foreground, 65=background, 81=tooltip.
        if index in {64, 65, 81}:
            return None
        palette = indexed_colors if indexed_colors is not None else _INDEXED_COLORS
        if 0 <= index < len(palette):
            return f"#{palette[index]}"
    return None


def _normalize_rgb(value: str) -> str:
    cleaned = value.strip().lstrip("#")
    if len(cleaned) == 8:
        cleaned = cleaned[2:]
    return f"#{cleaned.upper()}"


def _apply_tint(rgb: str, tint: float) -> str:
    cleaned = rgb.lstrip("#")
    r = int(cleaned[0:2], 16) / 255.0
    g = int(cleaned[2:4], 16) / 255.0
    b = int(cleaned[4:6], 16) / 255.0
    h, l, s = colorsys.rgb_to_hls(r, g, b)
    if tint < 0:
        l = l * (1.0 + tint)
    else:
        l = l * (1.0 - tint) + tint
    nr, ng, nb = colorsys.hls_to_rgb(h, max(0.0, min(1.0, l)), s)
    red, green, blue = round(nr * 255), round(ng * 255), round(nb * 255)
    return f"{max(0, min(red, 255)):02X}{max(0, min(green, 255)):02X}{max(0, min(blue, 255)):02X}"


def _load_theme_colors(archive: zipfile.ZipFile, names: set[str]) -> list[str]:
    theme_name = next((name for name in names if name.startswith("xl/theme/theme")), "")
    if not theme_name:
        return list(_DEFAULT_THEME_COLORS.values())
    root = ET.fromstring(archive.read(theme_name))
    scheme = root.find(f".//{{{DRAWING_NS}}}clrScheme")
    if scheme is None:
        return list(_DEFAULT_THEME_COLORS.values())
    colors: list[str] = []
    for name, default in _DEFAULT_THEME_COLORS.items():
        sys_color = scheme.find(f"{{{DRAWING_NS}}}{name}/{{{DRAWING_NS}}}sysClr")
        srgb = scheme.find(f"{{{DRAWING_NS}}}{name}/{{{DRAWING_NS}}}srgbClr")
        if sys_color is not None:
            colors.append(sys_color.get("lastClr") or default)
        elif srgb is not None:
            colors.append(srgb.get("val") or default)
        else:
            colors.append(default)
    return colors


def _is_date_format_code(format_code: str, known_ids: set[int]) -> bool:
    if not format_code:
        return False
    if format_code.isdigit() and int(format_code) in known_ids:
        return True
    return _is_date_format(0, format_code)


def _read_workbook(input_path: Path) -> tuple[list[str], list[tuple[str, str, ET.Element]]]:
    shared_strings, _runs, sheets, _workbook_root = _read_workbook_with_root(input_path)
    return shared_strings, [(name, part_name, root) for name, part_name, root, _sheet_el in sheets]


def _read_workbook_with_root(
    input_path: Path,
    *,
    theme_colors: list[str] | None = None,
    indexed_colors: list[str] | None = None,
    include_runs: bool = False,
) -> tuple[list[str], list[list[dict] | None], list[tuple[str, str, ET.Element, ET.Element | None]], ET.Element | None]:
    try:
        with zipfile.ZipFile(input_path) as archive:
            names = set(archive.namelist())
            shared_strings, shared_runs = _load_shared_strings_with_runs(
                archive,
                names,
                theme_colors=theme_colors,
                indexed_colors=indexed_colors,
                include_runs=include_runs,
            )
            sheets, workbook_root = _load_sheets_with_elements(archive, names)
    except (zipfile.BadZipFile, KeyError, ET.ParseError, EOFError, OSError) as exc:
        raise ValueError("无法读取 Excel 表格：文件已损坏或不是有效的 .xlsx 格式") from exc
    if not sheets:
        raise ValueError("无法读取 Excel 表格：文件已损坏或不包含工作表")
    return shared_strings, shared_runs, sheets, workbook_root


def _read_shared_strings_root(input_path: Path) -> tuple[ET.Element | None, str | None]:
    try:
        with zipfile.ZipFile(input_path) as archive:
            for name in archive.namelist():
                if name == "xl/sharedStrings.xml":
                    return ET.fromstring(archive.read(name)), name
    except (zipfile.BadZipFile, KeyError, ET.ParseError, EOFError, OSError) as exc:
        raise ValueError("无法读取 Excel 表格：文件已损坏或不是有效的 .xlsx 格式") from exc
    return None, None


def _parse_rich_runs(
    container: ET.Element | None,
    theme_colors: list[str],
    indexed_colors: list[str] | None = None,
) -> list[dict] | None:
    if container is None:
        return None
    run_tag = f"{{{SPREADSHEET_NAMESPACE}}}r"
    rpr_tag = f"{{{SPREADSHEET_NAMESPACE}}}rPr"
    run_nodes = container.findall(run_tag)
    if not run_nodes:
        return None
    runs: list[dict] = []
    has_style = False
    for r in run_nodes:
        r_text = "".join(node.text or "" for node in r.findall(TEXT_TAG))
        if not r_text:
            continue
        rpr = r.find(rpr_tag)
        r_style = _parse_font(rpr, theme_colors, indexed_colors, is_run=True) if rpr is not None else {}
        if r_style:
            has_style = True
            runs.append({"text": r_text, "style": r_style})
        else:
            runs.append({"text": r_text})
    return runs if has_style and runs else None


def _cell_runs(
    cell: ET.Element | None,
    shared_string_runs: list[list[dict] | None],
    style_bundle: dict,
) -> list[dict] | None:
    if cell is None:
        return None
    kind = cell.get("t") or ""
    if kind == "s":
        value = cell.find(VALUE_TAG)
        if value is None or not value.text:
            return None
        try:
            idx = int(value.text)
        except ValueError:
            return None
        if 0 <= idx < len(shared_string_runs):
            return shared_string_runs[idx]
        return None
    if kind == "inlineStr":
        return _parse_rich_runs(
            cell.find(INLINE_TAG),
            style_bundle.get("theme_colors") or list(_DEFAULT_THEME_COLORS.values()),
            style_bundle.get("indexed_colors"),
        )
    return None


def _load_shared_strings(archive: zipfile.ZipFile, names: set[str]) -> list[str]:
    strings, _runs = _load_shared_strings_with_runs(archive, names, include_runs=False)
    return strings


def _load_shared_strings_with_runs(
    archive: zipfile.ZipFile,
    names: set[str],
    *,
    theme_colors: list[str] | None = None,
    indexed_colors: list[str] | None = None,
    include_runs: bool = False,
) -> tuple[list[str], list[list[dict] | None]]:
    if "xl/sharedStrings.xml" not in names:
        return [], []
    root = ET.fromstring(archive.read("xl/sharedStrings.xml"))
    si_nodes = root.findall(SI_TAG) or list(root.iter(SI_TAG))
    strings: list[str] = []
    runs: list[list[dict] | None] = []
    t_colors = theme_colors or list(_DEFAULT_THEME_COLORS.values())
    for si in si_nodes:
        strings.append("".join(node.text or "" for node in si.iter(TEXT_TAG)))
        if include_runs:
            runs.append(_parse_rich_runs(si, t_colors, indexed_colors))
    return strings, runs


def _load_sheets(
    archive: zipfile.ZipFile, names: set[str]
) -> list[tuple[str, str, ET.Element]]:
    sheets, _workbook = _load_sheets_with_elements(archive, names)
    return [(name, part_name, root) for name, part_name, root, _sheet_el in sheets]


def _load_sheets_with_elements(
    archive: zipfile.ZipFile, names: set[str]
) -> tuple[list[tuple[str, str, ET.Element, ET.Element | None]], ET.Element | None]:
    sheets: list[tuple[str, str, ET.Element, ET.Element | None]] = []
    rels = _load_workbook_rels(archive, names)
    workbook: ET.Element | None = None
    if "xl/workbook.xml" in names:
        workbook = ET.fromstring(archive.read("xl/workbook.xml"))
        for sheet in workbook.iter(SHEET_TAG):
            name = sheet.get("name") or f"Sheet{len(sheets) + 1}"
            rid = sheet.get(RID_ATTR)
            target = rels.get(rid or "")
            part_name = _resolve_sheet_part(target)
            if part_name and part_name in names:
                sheets.append((name, part_name, ET.fromstring(archive.read(part_name)), sheet))
    if sheets:
        return sheets, workbook

    for part_name in sorted(names):
        if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", part_name):
            sheets.append((Path(part_name).stem, part_name, ET.fromstring(archive.read(part_name)), None))
    return sheets, workbook


def _load_workbook_rels(archive: zipfile.ZipFile, names: set[str]) -> dict[str, str]:
    rels_name = "xl/_rels/workbook.xml.rels"
    if rels_name not in names:
        return {}
    root = ET.fromstring(archive.read(rels_name))
    mapping: dict[str, str] = {}
    for rel in root.iter(RELATIONSHIP_TAG):
        rel_id = rel.get("Id")
        target = rel.get("Target")
        if rel_id and target:
            mapping[rel_id] = target
    return mapping


def _resolve_sheet_part(target: str | None) -> str | None:
    if not target:
        return None
    cleaned = target.replace("\\", "/").lstrip("/")
    if cleaned.startswith("xl/"):
        return cleaned
    return f"xl/{cleaned}"


def _write_xlsx_with_xml_parts(
    input_path: Path, output_path: Path, roots: dict[str, ET.Element]
) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = output_path.with_suffix(output_path.suffix + ".tmp")

    with zipfile.ZipFile(input_path, "r") as source:
        roots = dict(roots)
        # Changed cells become inline strings. Scrub unused old shared-string
        # entries so a ZIP reader cannot recover removed sensitive cell values.
        if "xl/sharedStrings.xml" in source.namelist():
            shared = roots.get("xl/sharedStrings.xml")
            if shared is None: shared = ET.fromstring(source.read("xl/sharedStrings.xml"))
            used = set()
            for name in source.namelist():
                if not re.fullmatch(r"xl/worksheets/[^/]+\.xml", name): continue
                sheet = roots.get(name)
                if sheet is None: sheet = ET.fromstring(source.read(name))
                for cell in sheet.iter(CELL_TAG):
                    if cell.get("t") == "s":
                        value = cell.find(VALUE_TAG)
                        if value is not None and value.text: used.add(int(value.text))
            for index, si in enumerate(shared.findall(SI_TAG)):
                if index not in used:
                    for child in list(si): si.remove(child)
                    ET.SubElement(si, TEXT_TAG).text = ""
            roots["xl/sharedStrings.xml"] = shared
        with zipfile.ZipFile(tmp_path, "w", compression=zipfile.ZIP_DEFLATED) as target:
            for item in source.infolist():
                if item.filename in roots:
                    continue
                target.writestr(item, source.read(item.filename))
            names = set(source.namelist())
            for name, root in roots.items():
                original = source.read(name) if name in names else None
                target.writestr(name, serialize_part(root, original))

    shutil.move(tmp_path, output_path)


def highlight_xlsx(input_path: Path, output_path: Path, items, *, side="original"):
    """Highlight copies only; the downloadable workbook keeps its original styles."""
    from ..docx.docx_io import _redacted_highlight_spans
    layout = _build_xlsx_text_layout(input_path, include_workbook=False)
    applied = [x for x in items if x.original_text and x.original_text != x.redacted_text]
    ranges = _redacted_highlight_spans(layout.text, applied) if side == "redacted" else [(x.start, x.end, x.entity_type) for x in applied]
    sorted_ranges = sorted(ranges, key=lambda item: (item[0], item[1]))
    range_ends = [item[1] for item in sorted_ranges]
    n_ranges = len(sorted_ranges)
    changed = set()
    style_root = _read_highlight_styles(input_path)
    style_cache: dict[tuple[int, str], int] = {}
    fill_cache: dict[str, int] = {}
    for cell in layout.cells:
        if cell.element.tag in _HEADER_FOOTER_TAGS or cell.element.tag == SHEET_TAG:
            continue
        idx = bisect_left(range_ends, cell.start + 1)
        matches = []
        while idx < n_ranges and sorted_ranges[idx][0] < cell.end:
            a, b, entity_type = sorted_ranges[idx]
            if b > cell.start:
                matches.append((max(a, cell.start) - cell.start, min(b, cell.end) - cell.start, entity_type))
            idx += 1
        if not matches: continue
        # An inline rich string has no residual numeric format (e.g. ;;;), which
        # can otherwise make replacement tokens invisible in Office.
        _set_cell_text(cell.element, cell.text)
        if style_root is not None:
            base_style = _parse_style_index(cell.element.get("s"))
            highlighted_style = _highlight_cell_style(
                style_root,
                base_style,
                highlight_fill(matches[0][2]),
                style_cache,
                fill_cache,
            )
            if highlighted_style is not None:
                cell.element.set("s", str(highlighted_style))
        changed.add(cell.part_name)
    roots = {name: layout.sheet_roots[name] for name in changed}
    if style_root is not None and style_cache:
        roots["xl/styles.xml"] = style_root
    _write_xlsx_with_xml_parts(input_path, output_path, roots)


def _read_highlight_styles(input_path: Path) -> ET.Element | None:
    with zipfile.ZipFile(input_path) as archive:
        if "xl/styles.xml" not in archive.namelist():
            return None
        return ET.fromstring(archive.read("xl/styles.xml"))


def _parse_style_index(raw: str | None) -> int:
    try:
        return max(0, int(raw or 0))
    except (TypeError, ValueError):
        return 0


def _highlight_cell_style(
    root: ET.Element,
    base_index: int,
    color: str,
    style_cache: dict[tuple[int, str], int],
    fill_cache: dict[str, int],
) -> int | None:
    ns = SPREADSHEET_NAMESPACE
    fills = root.find(f"{{{ns}}}fills")
    cell_xfs = root.find(f"{{{ns}}}cellXfs")
    if fills is None or cell_xfs is None:
        return None
    existing_xfs = list(cell_xfs)
    if not existing_xfs:
        existing_xfs.append(
            ET.SubElement(
                cell_xfs,
                f"{{{ns}}}xf",
                numFmtId="0",
                fontId="0",
                fillId="0",
                borderId="0",
                xfId="0",
            )
        )
    if base_index >= len(existing_xfs):
        base_index = 0
    key = (base_index, color)
    if key in style_cache:
        return style_cache[key]
    if color not in fill_cache:
        fill_id = len(list(fills))
        fill = ET.SubElement(fills, f"{{{ns}}}fill")
        pattern = ET.SubElement(fill, f"{{{ns}}}patternFill", patternType="solid")
        ET.SubElement(pattern, f"{{{ns}}}fgColor", rgb=f"FF{color}")
        ET.SubElement(pattern, f"{{{ns}}}bgColor", indexed="64")
        fills.set("count", str(fill_id + 1))
        fill_cache[color] = fill_id
    clone = copy.deepcopy(existing_xfs[base_index])
    clone.set("fillId", str(fill_cache[color]))
    clone.set("applyFill", "1")
    cell_xfs.append(clone)
    cell_xfs.set("count", str(len(list(cell_xfs))))
    style_index = len(list(cell_xfs)) - 1
    style_cache[key] = style_index
    return style_index
