from __future__ import annotations

import os
import re
import tempfile
import threading
from pathlib import Path
from typing import Any

from ...core.job_progress import report_progress
from ...ocr.markup_text import html_markup_to_text

try:
    import fitz  # PyMuPDF
except ImportError:  # pragma: no cover - exercised in environments without PDF deps
    fitz = None  # type: ignore[assignment]

try:
    from pypdf import PdfReader
except ImportError:  # pragma: no cover - exercised in environments without PDF deps
    PdfReader = None  # type: ignore[assignment]

try:
    import pymupdf4llm
except ImportError:  # pragma: no cover - exercised in environments without PDF deps
    pymupdf4llm = None  # type: ignore[assignment]


def _project_root() -> Path:
    from ...core.runtime_paths import app_root

    return app_root()


def _configure_paddleocr_cache() -> Path:
    """Store PaddleX / PaddleOCR model weights under the project tree."""
    cache_dir = _project_root() / ".model_cache" / "paddleocr"
    cache_dir.mkdir(parents=True, exist_ok=True)
    os.environ.setdefault("PADDLE_PDX_CACHE_HOME", str(cache_dir))
    return cache_dir


_ocr_singleton: Any = None

_CJK = r"\u3400-\u4dbf\u4e00-\u9fff"
_LINE_END_PUNCT = "。！？；;：:，,、）)]》\"'."
_ASCII_WORD_CHARS = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_")
_MARKDOWN_LINE_PREFIX_RE = re.compile(r"^(\s*(?:#{1,6}|[-*+]|>\s*|\d+[.)])\s+)(.*)$")
_PAGE_NUMBER_LINE_RE = re.compile(
    r"^\s*(?:[-—–]?\s*)?(?:第\s*)?\d{1,4}\s*(?:页)?(?:\s*/\s*\d{1,4}|\s*共\s*\d{1,4}\s*页)?(?:\s*[-—–])?\s*$",
    re.IGNORECASE,
)
_EN_PAGE_NUMBER_LINE_RE = re.compile(r"^\s*page\s+\d{1,4}(?:\s+of\s+\d{1,4})?\s*$", re.IGNORECASE)
_CONTINUATION_PREFIXES = (
    "公司",
    "责任公司",
    "有限公司",
    "法院",
    "检察院",
    "事务所",
    "银行",
    "住所地",
    "地址",
)
_CONTINUATION_SUFFIXES = (
    "有限",
    "有限责任",
    "股份",
    "科技",
    "投资",
    "管理",
    "咨询",
    "律师",
    "人民",
    "中级",
    "高级",
)
_FIELD_CONTINUATION_LABELS = (
    "姓名",
    "名称",
    "人名",
    "联系人",
    "联系电话",
    "电话",
    "手机",
    "手机号",
    "电子邮箱",
    "邮箱",
    "负责人",
    "代表人",
    "法定代表人",
    "授权代表",
    "身份证号",
    "身份证号码",
    "证件号码",
    "统一社会信用代码",
    "社会信用代码",
    "税务编号",
    "案号",
    "金额",
    "合同金额",
    "付款金额",
    "签署日期",
    "日期",
    "住所地",
    "住址",
    "地址",
)


def _get_paddle_ocr() -> Any:
    global _ocr_singleton
    if _ocr_singleton is not None:
        return _ocr_singleton
    try:
        from paddleocr import PaddleOCR
    except ImportError as exc:
        raise RuntimeError(_pdf_ocr_install_message()) from exc

    _configure_paddleocr_cache()
    _ocr_singleton = PaddleOCR(
        use_doc_orientation_classify=False,
        use_doc_unwarping=False,
        use_textline_orientation=False,
        text_recognition_model_name="PP-OCRv5_mobile_rec",
        text_detection_model_name="PP-OCRv5_mobile_det",
    )
    return _ocr_singleton


def _ensure_pdf_dependencies() -> None:
    if PdfReader is None:
        raise RuntimeError(
            "普通文字型 PDF 的基础依赖尚未安装。请进入项目的 backend 目录运行："
            ".venv/bin/python -m pip install -r requirements.txt "
            "-i https://pypi.tuna.tsinghua.edu.cn/simple"
        )


def _pdf_ocr_install_message(page_numbers: list[int] | None = None) -> str:
    page_hint = ""
    if page_numbers:
        pages = "、".join(str(page) for page in page_numbers)
        page_hint = f"（页码：{pages}）"
    from ...ocr.parse_settings import parse_status

    status = parse_status()
    if status["ocr_engine"] == "mineru":
        if status["mineru_configured"]:
            return (
                f"检测到图片型或扫描型 PDF{page_hint}。请在设置中打开「PDF OCR 兜底」，"
                "将使用管理员配置的 MinerU API 解析整份文档。"
            )
        return (
            f"检测到图片型或扫描型 PDF{page_hint}。当前解析引擎是 MinerU，"
            "但管理员还没有填写 Token。请到「系统管理」配置 MinerU Token，"
            "或改用 PaddleOCR 官方 API。"
        )
    if status["ocr_engine"] == "paddleocr_api":
        if status["paddleocr_configured"]:
            return (
                f"检测到图片型或扫描型 PDF{page_hint}。请在设置中打开「PDF OCR 兜底」，"
                "将使用管理员配置的 PaddleOCR 官方 API 解析整份文档。"
            )
        return (
            f"检测到图片型或扫描型 PDF{page_hint}。当前解析引擎是 PaddleOCR 官方 API，"
            "但管理员还没有填写 Access Token。请到「系统管理」配置，"
            "申请地址：https://aistudio.baidu.com/account/accessToken"
        )
    return (
        f"检测到图片型或扫描型 PDF{page_hint}，普通文字提取无法读取这些页面。\n\n"
        "PDF OCR 组件默认不安装。请进入项目的 backend 目录运行：\n"
        "macOS / Linux：.venv/bin/python -m pip install -r requirements-pdf.txt "
        "-i https://pypi.tuna.tsinghua.edu.cn/simple\n"
        "Windows：.venv\\Scripts\\python.exe -m pip install -r requirements-pdf.txt "
        "-i https://pypi.tuna.tsinghua.edu.cn/simple\n\n"
        "安装完成后重新启动工具，在设置中打开「PDF OCR 兜底」，再重新识别。"
        "若管理员已配置 PaddleOCR 官方 API 或 MinerU，打开 OCR 兜底后会走云端接口，不必再装本机 OCR。"
    )


def _extract_page_text_pypdf(reader: PdfReader, page_index: int) -> str:
    page = reader.pages[page_index]
    return page.extract_text() or ""


def _extract_text_pages_markdown(
    pdf_path: Path,
    reader: Any,
    doc: Any,
    page_indices: list[int],
) -> dict[int, str]:
    if not page_indices:
        return {}

    chunks: dict[int, str] = {}
    report_progress("pdf_extract", 0, len(page_indices), f"正在提取页面文字：已完成 0/{len(page_indices)} 页")
    if pymupdf4llm is not None:
        try:
            result = pymupdf4llm.to_markdown(
                str(pdf_path),
                pages=page_indices,
                page_chunks=True,
                use_ocr=False,
            )
        except Exception:
            result = []

        if isinstance(result, list):
            for fallback_index, chunk in zip(page_indices, result):
                page_number = None
                if isinstance(chunk, dict):
                    metadata = chunk.get("metadata") or {}
                    page_number = metadata.get("page_number")
                    text = _clean_extracted_markdown(str(chunk.get("text") or ""))
                else:
                    text = _clean_extracted_markdown(str(chunk or ""))
                try:
                    page_index = int(page_number) - 1 if page_number is not None else fallback_index
                except (TypeError, ValueError):
                    page_index = fallback_index
                if text:
                    chunks[page_index] = text
        elif isinstance(result, str) and len(page_indices) == 1:
            text = _clean_extracted_markdown(result)
            if text:
                chunks[page_indices[0]] = text

    for completed, page_index in enumerate(page_indices, start=1):
        if not chunks.get(page_index):
            if doc is not None:
                page = doc.load_page(page_index)
                fallback = _extract_text_page_markdown(page).strip()
            else:
                raw = _extract_page_text_pypdf(reader, page_index)
                fallback = _plain_text_to_markdown(raw).strip()
            if fallback:
                chunks[page_index] = _clean_extracted_markdown(fallback)
        report_progress("pdf_extract", completed, len(page_indices),
                        f"正在提取页面文字：已完成 {completed}/{len(page_indices)} 页")

    return chunks


_PICTURE_PLACEHOLDER_RE = re.compile(r"\*\*==>\s*picture\b[^\n]*?intentionally omitted\s*<==\*\*")


def _clean_extracted_markdown(text: str) -> str:
    # pymupdf4llm marks each skipped picture; the marker is not document text.
    text = _PICTURE_PLACEHOLDER_RE.sub("", text)
    lines = [
        _clean_extracted_markdown_line(line.rstrip())
        for line in text.splitlines()
        if not _looks_like_page_number_line(line)
    ]
    return _merge_extracted_markdown_blocks(lines).strip()


def _clean_extracted_markdown_line(line: str) -> str:
    line = line.replace("`", "")
    prefix = ""
    body = line
    match = _MARKDOWN_LINE_PREFIX_RE.match(line)
    if match:
        raw_prefix, body = match.groups()
        if not raw_prefix.lstrip().startswith(">"):
            prefix = raw_prefix

    cleaned: list[str] = []
    index = 0
    while index < len(body):
        char = body[index]
        if char not in {" ", "\t"}:
            cleaned.append(char)
            index += 1
            continue

        while index < len(body) and body[index] in {" ", "\t"}:
            index += 1

        previous = _previous_non_space(cleaned)
        current = body[index] if index < len(body) else ""
        if _should_keep_extracted_space(previous, current):
            cleaned.append(" ")

    return prefix + "".join(cleaned)


def _previous_non_space(chars: list[str]) -> str:
    for char in reversed(chars):
        if char not in {" ", "\t"}:
            return char
    return ""


def _should_keep_extracted_space(previous: str, current: str) -> bool:
    if not previous or not current:
        return False
    if previous in "%％" and current.isdigit():
        return True
    return previous in _ASCII_WORD_CHARS and current in _ASCII_WORD_CHARS


def _looks_like_page_number_line(line: str) -> bool:
    stripped = line.strip()
    if not stripped:
        return False
    return bool(_PAGE_NUMBER_LINE_RE.match(stripped) or _EN_PAGE_NUMBER_LINE_RE.match(stripped))


def _merge_extracted_markdown_blocks(lines: list[str]) -> str:
    blocks = _split_markdown_blocks(lines)
    if not blocks:
        return ""

    merged: list[str] = []
    for block in blocks:
        if merged and _should_merge_markdown_blocks(merged[-1], block):
            merged[-1] = _join_pdf_fragments(merged[-1], block)
        else:
            merged.append(block)
    return "\n\n".join(merged)


def _split_markdown_blocks(lines: list[str]) -> list[str]:
    blocks: list[str] = []
    buffer: list[str] = []
    for line in lines:
        stripped = line.strip()
        if not stripped:
            if buffer:
                blocks.append("\n".join(buffer).strip())
                buffer = []
            continue
        buffer.append(stripped)
    if buffer:
        blocks.append("\n".join(buffer).strip())
    return blocks


def _should_merge_markdown_blocks(previous: str, current: str) -> bool:
    previous = previous.strip()
    current = current.strip()
    if not previous or not current:
        return False
    previous_is_list = _looks_like_markdown_list_block(previous)
    current_is_structural = _looks_like_structural_markdown_block(current)
    if previous_is_list and not current_is_structural and not previous.endswith(tuple(_LINE_END_PUNCT)):
        return True
    if _looks_like_structural_markdown_block(previous) or current_is_structural:
        return False
    if _looks_like_heading_line(current) or _looks_like_standalone_field(current):
        return False
    if previous.endswith(tuple(_LINE_END_PUNCT)):
        return False
    return True


def _looks_like_structural_markdown_block(block: str) -> bool:
    first_line = block.splitlines()[0].strip()
    return first_line.startswith("#") or _looks_like_markdown_list_block(block)


def _looks_like_markdown_list_block(block: str) -> bool:
    first_line = block.splitlines()[0].strip()
    return first_line.startswith(("- ", "* ", "+ ")) or _looks_like_list_line(first_line)


def _render_page_to_png_bytes(pdf_path: Path, page_index: int, zoom: float = 2.0) -> bytes:
    if fitz is None:
        raise RuntimeError(_pdf_ocr_install_message([page_index + 1]))
    doc = fitz.open(pdf_path)
    try:
        page = doc.load_page(page_index)
        matrix = fitz.Matrix(zoom, zoom)
        pix = page.get_pixmap(matrix=matrix, alpha=False)
        return pix.tobytes("png")
    finally:
        doc.close()


def ocr_page_boxes(pdf_path: Path, page_index: int, zoom: float = 2.0) -> list[dict[str, float | str]]:
    """OCR one page and return text boxes in PDF user space."""
    if _uses_local_rapidocr():
        from ...ocr.engines.rapidocr_client import extract_local_file

        result = extract_local_file(pdf_path, pages=[page_index + 1])
        pages = result.get("ocr_pages") or []
        page = pages[page_index] if page_index < len(pages) else {}
        scale = float(page.get("scale") or 1.0) or 1.0
        boxes: list[dict[str, float | str]] = []
        for line in page.get("lines") or []:
            bbox = line.get("bbox") or []
            text = _normalize_ocr_line(str(line.get("text") or ""))
            if text and len(bbox) == 4:
                boxes.append(
                    {
                        "text": text,
                        "x_min": float(bbox[0]) / scale,
                        "x_max": float(bbox[2]) / scale,
                        "y_min": float(bbox[1]) / scale,
                        "y_max": float(bbox[3]) / scale,
                    }
                )
        return boxes
    png = _render_page_to_png_bytes(pdf_path, page_index, zoom)
    results = _ocr_predict_png(png)
    boxes: list[dict[str, float | str]] = []
    for entry in _extract_ocr_layout_entries(results):
        boxes.append(
            {
                "text": str(entry["text"]),
                "x_min": float(entry["x_min"]) / zoom,
                "x_max": float(entry["x_max"]) / zoom,
                "y_min": float(entry["y_min"]) / zoom,
                "y_max": float(entry["y_max"]) / zoom,
            }
        )
    return boxes


def _ocr_predict_png(image_bytes: bytes) -> Any:
    ocr = _get_paddle_ocr()
    with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tmp:
        tmp.write(image_bytes)
        tmp_path = tmp.name
    try:
        return ocr.predict(tmp_path)
    finally:
        Path(tmp_path).unlink(missing_ok=True)


_last_ocr_page_entry: dict[str, Any] | None = None
_ocr_thread_local = threading.local()


def _png_dimensions(image_bytes: bytes) -> tuple[int, int]:
    if len(image_bytes) >= 24 and image_bytes[:8] == b"\x89PNG\r\n\x1a\n":
        width = int.from_bytes(image_bytes[16:20], "big")
        height = int.from_bytes(image_bytes[20:24], "big")
        if width > 0 and height > 0:
            return width, height
    return 0, 0


def _ocr_png_bytes(image_bytes: bytes) -> str:
    global _last_ocr_page_entry
    _last_ocr_page_entry = None
    _ocr_thread_local.last_entry = None
    results = _ocr_predict_png(image_bytes)
    layout_entries = _extract_ocr_layout_entries(results)
    if layout_entries:
        merged = _layout_merge_ocr_entries(layout_entries)
        width, height = _png_dimensions(image_bytes)
        if width > 0 and height > 0:
            entry = {
                "width": width,
                "height": height,
                "text": merged,
                "lines": [
                    {
                        "text": str(item["text"]),
                        "bbox": [
                            float(item["x_min"]),
                            float(item["y_min"]),
                            float(item["x_max"]),
                            float(item["y_max"]),
                        ],
                    }
                    for item in layout_entries
                ],
            }
            _last_ocr_page_entry = entry
            _ocr_thread_local.last_entry = entry
        return merged

    lines: list[str] = []
    for block in results:
        if isinstance(block, dict) and block.get("rec_texts"):
            lines.extend(str(t) for t in block["rec_texts"])
    return "\n".join(lines)


def _extract_ocr_layout_entries(results: Any) -> list[dict[str, float | str]]:
    entries: list[dict[str, float | str]] = []
    for block in results:
        rec_texts = _as_ocr_sequence(_ocr_result_value(block, "rec_texts"))
        if len(rec_texts) == 0:
            continue
        rec_polys = _as_ocr_sequence(_ocr_result_value(block, "rec_polys"))
        rec_boxes = _as_ocr_sequence(_ocr_result_value(block, "rec_boxes"))

        for index, raw_text in enumerate(rec_texts):
            text = _normalize_ocr_line(str(raw_text))
            if not text:
                continue
            box = None
            if index < len(rec_polys):
                box = _box_from_ocr_points(rec_polys[index])
            if box is None and index < len(rec_boxes):
                box = _box_from_ocr_points(rec_boxes[index])
            if box is None:
                continue
            entries.append({"text": text, **box})
    return entries


def _ocr_result_value(block: Any, key: str) -> Any:
    if isinstance(block, dict):
        return block.get(key)
    try:
        return block[key]
    except Exception:
        return getattr(block, key, None)


def _as_ocr_sequence(value: Any) -> list[Any]:
    if value is None:
        return []
    if hasattr(value, "tolist"):
        value = value.tolist()
    if isinstance(value, list):
        return value
    if isinstance(value, tuple):
        return list(value)
    return []


def _box_from_ocr_points(points: Any) -> dict[str, float] | None:
    if hasattr(points, "tolist"):
        points = points.tolist()
    if not points:
        return None

    if isinstance(points, (list, tuple)) and len(points) == 4 and all(
        isinstance(value, (int, float)) for value in points
    ):
        x1, y1, x2, y2 = [float(value) for value in points]
        xs = [x1, x2]
        ys = [y1, y2]
    else:
        try:
            xs = [float(point[0]) for point in points]
            ys = [float(point[1]) for point in points]
        except (TypeError, ValueError, IndexError):
            return None

    x_min = min(xs)
    x_max = max(xs)
    y_min = min(ys)
    y_max = max(ys)
    if x_max <= x_min or y_max <= y_min:
        return None
    return {
        "x_min": x_min,
        "x_max": x_max,
        "y_min": y_min,
        "y_max": y_max,
        "width": x_max - x_min,
        "height": y_max - y_min,
        "center_y": (y_min + y_max) / 2,
    }


def _layout_merge_ocr_entries(entries: list[dict[str, float | str]]) -> str:
    rows = _cluster_ocr_entries_into_rows(entries)
    if not rows:
        return ""

    page_left = min(float(row["x_min"]) for row in rows)
    page_right = max(float(row["x_max"]) for row in rows)
    heights = [float(row["height"]) for row in rows if float(row["height"]) > 0]
    median_height = _median(heights) if heights else 12.0

    merged_lines: list[str] = []
    previous_row: dict[str, float | str] | None = None
    for row in rows:
        if previous_row and _should_merge_layout_rows(
            previous_row,
            row,
            page_left=page_left,
            page_right=page_right,
            median_height=median_height,
        ):
            merged_lines[-1] = _join_pdf_fragments(merged_lines[-1], str(row["text"]))
        else:
            merged_lines.append(str(row["text"]))
        previous_row = row

    return "\n".join(merged_lines)


def _cluster_ocr_entries_into_rows(
    entries: list[dict[str, float | str]]
) -> list[dict[str, float | str]]:
    ordered = sorted(entries, key=lambda entry: (float(entry["center_y"]), float(entry["x_min"])))
    heights = [float(entry["height"]) for entry in ordered if float(entry["height"]) > 0]
    median_height = _median(heights) if heights else 12.0
    row_threshold = max(3.0, median_height * 0.45)

    rows: list[list[dict[str, float | str]]] = []
    for entry in ordered:
        if rows:
            row_center = sum(float(item["center_y"]) for item in rows[-1]) / len(rows[-1])
            if abs(float(entry["center_y"]) - row_center) <= row_threshold:
                rows[-1].append(entry)
                continue
        rows.append([entry])

    return [_build_ocr_row(row_entries) for row_entries in rows]


def _build_ocr_row(entries: list[dict[str, float | str]]) -> dict[str, float | str]:
    ordered = sorted(entries, key=lambda entry: float(entry["x_min"]))
    text = str(ordered[0]["text"])
    for entry in ordered[1:]:
        text = _join_pdf_fragments(text, str(entry["text"]))

    x_min = min(float(entry["x_min"]) for entry in ordered)
    x_max = max(float(entry["x_max"]) for entry in ordered)
    y_min = min(float(entry["y_min"]) for entry in ordered)
    y_max = max(float(entry["y_max"]) for entry in ordered)
    return {
        "text": text,
        "x_min": x_min,
        "x_max": x_max,
        "y_min": y_min,
        "y_max": y_max,
        "height": y_max - y_min,
    }


def _should_merge_layout_rows(
    previous: dict[str, float | str],
    current: dict[str, float | str],
    *,
    page_left: float,
    page_right: float,
    median_height: float,
) -> bool:
    previous_text = str(previous["text"]).strip()
    current_text = str(current["text"]).strip()
    if not previous_text or not current_text:
        return False
    if previous_text.endswith(tuple(_LINE_END_PUNCT)):
        return False
    if _looks_like_heading_line(current_text) or _looks_like_list_line(current_text):
        return False
    if re.match(rf"^({'|'.join(map(re.escape, _FIELD_CONTINUATION_LABELS))})\s*[：:]", current_text):
        return False

    vertical_gap = float(current["y_min"]) - float(previous["y_max"])
    if vertical_gap < -median_height * 0.25:
        return False
    if vertical_gap > median_height * 1.25:
        return False

    x_delta = float(current["x_min"]) - float(previous["x_min"])
    if x_delta > median_height * 1.4:
        return False

    page_width = max(1.0, page_right - page_left)
    previous_right_gap = page_right - float(previous["x_max"])
    left_aligned = abs(x_delta) <= median_height * 1.2
    current_is_continuation = float(current["x_min"]) <= float(previous["x_min"]) + median_height * 1.2
    previous_nearly_full = previous_right_gap <= page_width * 0.22

    if _should_merge_ocr_lines(previous_text, current_text):
        return True
    if left_aligned and previous_nearly_full:
        return True
    if current_is_continuation and len(current_text) <= 28:
        return True
    return False


def normalize_ocr_text(text: str) -> str:
    """Conservatively remove OCR spacing noise before redaction.

    This intentionally avoids broad rewriting. It only fixes common OCR
    artifacts that directly hurt rule matching, then performs a narrow line
    merge for obvious organization-name breaks such as "有限\n公司".
    """
    normalized_lines = [_normalize_ocr_line(line) for line in text.splitlines()]
    merged_text = _merge_obvious_broken_lines(normalized_lines).strip()
    return _merge_known_split_person_names(merged_text).strip()


def _normalize_ocr_line(line: str) -> str:
    line = line.strip()
    if not line:
        return ""

    line = re.sub(rf"(?<=[{_CJK}])[ \t]+(?=[{_CJK}])", "", line)
    line = re.sub(r"([（(])\s+", r"\1", line)
    line = re.sub(r"\s+([）)])", r"\1", line)
    line = re.sub(r"\s*-\s*", "-", line)
    line = re.sub(r"\s+([，。；：、！？,.!?:;])", r"\1", line)

    line = re.sub(r"(?<!\d)(1[3-9](?:[ \t]*\d){9})(?!\d)", _compact_spaces, line)
    line = re.sub(
        r"(?<![\dXx])((?:\d[ \t]*){17}[\dXx])(?!(?:\d|[Xx]))",
        _compact_spaces,
        line,
    )
    line = re.sub(
        r"[（(]\s*\d{4}\s*[）)](?:\s*[\u4e00-\u9fff0-9]){2,30}?\s*号",
        _compact_spaces,
        line,
    )
    line = re.sub(r"(人民币|RMB|¥|USD|US\$|\$)\s+(?=\d)", r"\1", line)
    line = re.sub(r"(?<=\d)\s+(?=元|万元|亿元|千元)", "", line)
    line = re.sub(r"(?<=\d)\s+(?=年|月|日)", "", line)
    line = re.sub(r"(?<=年)\s+(?=\d)", "", line)
    line = re.sub(r"(?<=月)\s+(?=\d)", "", line)
    return line


def _compact_spaces(match: re.Match[str]) -> str:
    return re.sub(r"\s+", "", match.group(0))


def _merge_obvious_broken_lines(lines: list[str]) -> str:
    merged: list[str] = []
    for line in lines:
        if not line:
            if merged and merged[-1]:
                merged.append("")
            continue

        if merged and _should_merge_ocr_lines(merged[-1], line):
            merged[-1] = merged[-1] + line
        else:
            merged.append(line)

    return "\n".join(merged)


def _should_merge_ocr_lines(previous: str, current: str) -> bool:
    previous = previous.strip()
    current = current.strip()
    if not previous or not current:
        return False
    if _looks_like_label_only_continuation(previous, current):
        return True
    if previous.endswith(tuple(_LINE_END_PUNCT)):
        return False
    if re.match(r"^(第[一二三四五六七八九十百千万\d]+条|[一二三四五六七八九十]+、|\d+[.、])", current):
        return False
    if _looks_like_complete_person_field_before_new_name(previous, current):
        return False
    if _looks_like_field_value_continuation(previous, current):
        return True
    if _looks_like_identifier_continuation(previous, current):
        return True
    if any(previous.endswith(suffix) for suffix in _CONTINUATION_SUFFIXES):
        return True
    if any(current.startswith(prefix) for prefix in _CONTINUATION_PREFIXES):
        return True
    return False


def _looks_like_complete_person_field_before_new_name(previous: str, current: str) -> bool:
    if not re.search(r"(姓名|联系人|负责人|代表人|法定代表人|授权代表)\s*[：:]\s*[\u4e00-\u9fff]{2,4}$", previous):
        return False
    return bool(re.fullmatch(rf"[{_CJK}]{{1,2}}", current))


def _merge_known_split_person_names(text: str) -> str:
    known_names = _extract_known_person_names(text)
    if not known_names:
        return text

    result = text
    for name in sorted(known_names, key=len, reverse=True):
        result = _merge_split_name_variants(result, name)
    return result


def _extract_known_person_names(text: str) -> set[str]:
    try:
        from ...recognition.redactor import detect_entities
    except ImportError:
        names: set[str] = set()
    else:
        names = set()
        for item in detect_entities(text):
            if item.entity_type != "PERSON":
                continue
            value = str(item.original_text or "").strip()
            if 2 <= len(value) <= 4 and re.fullmatch(rf"[{_CJK}]{{2,4}}", value):
                names.add(value)

    names.update(_extract_known_split_cjk_candidates(text))
    return names


def _extract_known_split_cjk_candidates(text: str) -> set[str]:
    normalized_text = re.sub(r"[ \t\r\n]+", "", text)
    candidates: set[str] = set()
    for match in re.finditer(rf"([{_CJK}]{{1,3}})[ \t]*\n[ \t]*([{_CJK}]{{1,3}})", text):
        left, right = match.group(1), match.group(2)
        for left_size in range(1, min(3, len(left)) + 1):
            for right_size in range(1, min(3, len(right)) + 1):
                candidate = left[-left_size:] + right[:right_size]
                if not 2 <= len(candidate) <= 4:
                    continue
                compact_split = left[-left_size:] + right[:right_size]
                candidate_source = normalized_text.replace(compact_split, "", 1)
                if candidate in candidate_source:
                    candidates.add(candidate)
    return candidates


def _merge_split_name_variants(text: str, name: str) -> str:
    result = text
    chars = [re.escape(char) for char in name]
    for split_index in range(1, len(chars)):
        left = r"[ \t]*".join(chars[:split_index])
        right = r"[ \t]*".join(chars[split_index:])
        pattern = re.compile(left + r"[ \t]*\n[ \t]*" + right)
        result = pattern.sub(name, result)
    return result


def _looks_like_label_only_continuation(previous: str, current: str) -> bool:
    if not re.search(rf"({'|'.join(map(re.escape, _FIELD_CONTINUATION_LABELS))})\s*[：:]$", previous):
        return False
    if re.match(r"^(第[一二三四五六七八九十百千万\d]+条|[一二三四五六七八九十]+、|\d+[.、])", current):
        return False
    return bool(re.match(rf"^[{_CJK}A-Za-z0-9（(¥$]", current))


def _looks_like_field_value_continuation(previous: str, current: str) -> bool:
    if not any(label in previous[-24:] for label in _FIELD_CONTINUATION_LABELS):
        return False
    if re.match(rf"^({'|'.join(map(re.escape, _FIELD_CONTINUATION_LABELS))})\s*[：:]", current):
        return False
    if re.match(r"^[，。；：、！？,.!?:;）)]", current):
        return True
    if re.match(rf"^[{_CJK}A-Za-z0-9（(]", current) and len(current) <= 24:
        return True
    if re.match(rf"^[{_CJK}A-Za-z0-9（(][^。！？；;]{{0,30}}$", current):
        return True
    return False


def _looks_like_identifier_continuation(previous: str, current: str) -> bool:
    if re.search(r"(身份证号|身份证号码|证件号码|统一社会信用代码|社会信用代码|税务编号|案号)[：:：]?\s*[\dA-Za-z（(]*$", previous):
        return bool(re.match(r"^[\dA-Za-z）)、号-]", current))
    if re.search(r"(人民币|RMB|¥|USD|US\$|\$)?\s*\d[\d,.\-]*$", previous):
        return bool(re.match(r"^(\d|元|万元|亿元|千元|年|月|日)", current))
    if re.search(r"\d{4}年\d{0,2}$", previous):
        return bool(re.match(r"^\d{1,2}月", current))
    if re.search(r"\d{1,2}月\d{0,2}$", previous):
        return bool(re.match(r"^\d{1,2}日", current))
    return False


def extract_pdf_text(
    pdf_path: Path,
    *,
    enable_ocr: bool = False,
    min_chars_per_page: int = 20,
) -> tuple[str, dict[str, Any]]:
    """Extract text from a PDF.

    - Uses pypdf for the default text-layer extraction path. If the optional
      PDF bundle is installed, PyMuPDF4LLM improves layout reconstruction.
    - Pages with fewer than ``min_chars_per_page`` non-space characters are
      treated as image / scan pages. If ``enable_ocr`` is True, those pages are
      handled by the admin-selected engine: local PaddleOCR, or the whole file
      via MinerU official API.
    - If ``enable_ocr`` is False and any page needs OCR, raises ``ValueError``.

    Returns ``(full_text, meta)`` where ``meta`` includes page counts and which
    pages used OCR (1-based page numbers).
    """
    _ensure_pdf_dependencies()
    try:
        reader = PdfReader(str(pdf_path))
        if getattr(reader, "is_encrypted", False):
            raise ValueError(
                "PDF 已加密，当前版本不支持输入密码解密，请先在本地解密后再上传。"
            )
        page_count = len(reader.pages)
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError("无法读取 PDF：文件已损坏或不是有效的 PDF 格式") from exc

    if page_count == 0:
        return "", {
            "page_count": 0,
            "pages_using_ocr": [],
            "pages_text_only": [],
            "engine": "pypdf",
        }

    page_chunks_by_index: dict[int, str] = {}
    remote_ocr_pages: list[dict[str, Any]] = []
    local_rapidocr = enable_ocr and _uses_local_rapidocr()

    try:
        doc = fitz.open(pdf_path) if fitz is not None else None
    except Exception as exc:
        raise ValueError("无法读取 PDF：文件已损坏或不是有效的 PDF 格式") from exc
    try:
        text_page_indices, pages_using_ocr, needs_ocr_without_flag = _classify_pdf_pages(
            reader, doc, page_count,
            enable_ocr=enable_ocr,
            min_chars_per_page=min_chars_per_page,
            rescan_invisible_text=local_rapidocr,
        )
        pages_text_only = [index + 1 for index in text_page_indices]

        if local_rapidocr and pages_using_ocr:
            ocr_chunks, remote_ocr_pages = _rapidocr_pages(pdf_path, pages_using_ocr)
            page_chunks_by_index.update(ocr_chunks)
        elif enable_ocr and pages_using_ocr:
            remote = _extract_pdf_via_remote_engine(
                pdf_path, page_count=page_count, ocr_pages=pages_using_ocr
            )
            if remote is not None:
                return remote
            for completed, page_number in enumerate(pages_using_ocr):
                report_progress(
                    "pdf_ocr",
                    completed,
                    len(pages_using_ocr),
                    f"正在识别扫描页面：{page_number}/{page_count} 页",
                )
                try:
                    png = _render_page_to_png_bytes(pdf_path, page_number - 1)
                except MemoryError as exc:
                    raise RuntimeError(f"第 {page_number} 页过大，无法处理，请拆分该页后重试。") from exc
                _ocr_thread_local.last_entry = None
                ocr_text = normalize_ocr_text(_ocr_png_bytes(png))
                page_chunks_by_index[page_number - 1] = ocr_text
                page_entry = getattr(_ocr_thread_local, "last_entry", None)
                if page_entry:
                    if not remote_ocr_pages:
                        remote_ocr_pages = [{} for _ in range(page_count)]
                    remote_ocr_pages[page_number - 1] = {
                        **page_entry,
                        "text": ocr_text,
                    }

        if pages_using_ocr:
            report_progress("pdf_ocr", len(pages_using_ocr), len(pages_using_ocr),
                            f"扫描页面识别完成，共 {page_count} 页")
        page_chunks_by_index.update(
            _extract_text_pages_markdown(pdf_path, reader, doc, text_page_indices)
        )
        pages_with_image_text: list[int] = []
        if local_rapidocr and doc is not None:
            image_pages = _embedded_image_text(doc, text_page_indices, page_count=page_count)
            if image_pages:
                remote_ocr_pages = remote_ocr_pages or [{} for _ in range(page_count)]
                for index, entry in image_pages.items():
                    remote_ocr_pages[index] = entry
                    page_chunks_by_index[index] = (
                        page_chunks_by_index.get(index, "").rstrip() + "\n\n" + entry["text"]
                    )
                    pages_with_image_text.append(index + 1)
    finally:
        if doc is not None:
            doc.close()

    if needs_ocr_without_flag:
        raise ValueError(_pdf_ocr_install_message(needs_ocr_without_flag))

    full_text = _join_extracted_page_chunks(page_chunks_by_index, page_count)
    meta: dict[str, Any] = {
        "page_count": page_count,
        "pages_using_ocr": pages_using_ocr,
        "pages_text_only": pages_text_only,
        "engine": _pdf_engine_name(
            pages_text_only, pages_using_ocr, ocr_engine="rapidocr" if local_rapidocr else "paddleocr"
        ),
    }
    if remote_ocr_pages:
        meta["remote_ocr_pages"] = remote_ocr_pages
        meta["paddleocr_model"] = "rapidocr/PP-OCRv6"
    if pages_with_image_text:
        meta["pages_with_image_text"] = pages_with_image_text
    return full_text, meta


def _embedded_image_text(
    doc: Any, text_page_indices: list[int], *, page_count: int | None = None
) -> dict[int, dict[str, Any]]:
    from ...ocr.engines.rapidocr_client import RapidOcrError, recognize_page_images

    total_pages = page_count or len(doc)
    found: dict[int, dict[str, Any]] = {}
    for completed, index in enumerate(text_page_indices):
        report_progress("pdf_images", completed, len(text_page_indices),
                        f"正在检查页内图片：{index + 1}/{total_pages} 页")
        try:
            entry = recognize_page_images(doc[index])
        except RapidOcrError:
            return found
        if entry and entry.get("text", "").strip():
            found[index] = entry
    report_progress("pdf_images", len(text_page_indices), len(text_page_indices), "页内图片检查完成")
    return found


def _uses_local_rapidocr() -> bool:
    from ...ocr.parse_settings import uses_mineru, uses_paddleocr_api, uses_rapidocr

    return uses_rapidocr() and not uses_mineru() and not uses_paddleocr_api()


def _classify_pdf_pages(
    reader: Any,
    doc: Any,
    page_count: int,
    *,
    enable_ocr: bool,
    min_chars_per_page: int,
    rescan_invisible_text: bool,
) -> tuple[list[int], list[int], list[int]]:
    """Split pages into (text page indices, 1-based OCR pages, 1-based pages
    that need OCR but OCR is off). A scan whose only text is an invisible
    scanner OCR layer is rescanned when `rescan_invisible_text` is set, so the
    whole document gets the same recogniser and character geometry."""
    text_pages: list[int] = []
    ocr_pages: list[int] = []
    blocked: list[int] = []
    for index in range(page_count):
        report_progress("pdf_check", index, page_count, f"正在检查页面：已完成 {index}/{page_count} 页")
        try:
            collapsed = "".join(_extract_page_text_pypdf(reader, index).split())
        except MemoryError as exc:
            raise RuntimeError(f"第 {index + 1} 页过大，无法处理，请拆分该页后重试。") from exc
        if len(collapsed) > 2_000_000:
            raise RuntimeError(f"第 {index + 1} 页过大，无法处理，请拆分该页后重试。")
        has_text = len(collapsed) >= min_chars_per_page
        # A short phone number or a one-line note is still a real text PDF.
        # Keep the threshold for raster pages: a scan's page-number caption
        # must not make its image content bypass OCR.
        if collapsed and not has_text and doc is not None:
            has_text = not bool(doc[index].get_images())
        if has_text and not (rescan_invisible_text and _is_invisible_text_scan(doc, index)):
            text_pages.append(index)
        elif enable_ocr:
            ocr_pages.append(index + 1)
        else:
            blocked.append(index + 1)
    report_progress("pdf_check", page_count, page_count, f"页面检查完成，共 {page_count} 页")
    return text_pages, ocr_pages, blocked


def _is_invisible_text_scan(doc: Any, index: int) -> bool:
    if doc is None:
        return False
    try:
        page = doc[index]
        spans = page.get_texttrace()
        if not spans or not page.get_images():
            return False
        # Text render mode 3 (invisible) is how scanners lay OCR under an image.
        invisible_count = sum(1 for span in spans if span.get("type") == 3)
        if invisible_count == len(spans):
            return True
        if len(spans) >= 5 and invisible_count / len(spans) >= 0.85:
            page_area = float(page.rect.width) * float(page.rect.height)
            if page_area > 0:
                for info in page.get_images(full=True):
                    for rect in page.get_image_rects(info[0]) or ():
                        visible = rect & page.rect
                        if (visible.width * visible.height) / page_area >= 0.5:
                            return True
        return False
    except Exception:
        return False


def _rapidocr_pages(
    pdf_path: Path, ocr_pages: list[int]
) -> tuple[dict[int, str], list[dict[str, Any]]]:
    from ...ocr.engines.rapidocr_client import RapidOcrError, extract_local_file

    try:
        result = extract_local_file(pdf_path, pages=ocr_pages)
    except RapidOcrError as exc:
        raise ValueError(str(exc)) from exc
    remote_pages = list(result.get("ocr_pages") or [])
    chunks = {
        number - 1: str(remote_pages[number - 1].get("text") or "")
        for number in ocr_pages
        if number - 1 < len(remote_pages)
    }
    if not any(text.strip() for text in chunks.values()) and len(ocr_pages) == len(remote_pages):
        raise ValueError("本机 RapidOCR 没有识别出文本")
    return chunks, remote_pages


def _pdf_engine_name(
    pages_text_only: list[int], pages_using_ocr: list[int], *, ocr_engine: str = "paddleocr"
) -> str:
    if pymupdf4llm is not None:
        text_engine = "pymupdf4llm"
    elif fitz is not None:
        text_engine = "pymupdf"
    else:
        text_engine = "pypdf"
    if pages_text_only and pages_using_ocr:
        return f"{text_engine}+{ocr_engine}"
    if pages_using_ocr:
        return ocr_engine
    return text_engine


def _extract_pdf_via_remote_engine(
    pdf_path: Path,
    *,
    page_count: int,
    ocr_pages: list[int],
) -> tuple[str, dict[str, Any]] | None:
    from ...ocr.parse_settings import uses_mineru, uses_paddleocr_api

    if uses_mineru() or uses_paddleocr_api():
        report_progress("pdf_ocr_remote", 0, 0, "正在识别扫描页面…")
    if uses_mineru():
        return _extract_pdf_via_mineru(pdf_path, page_count=page_count, ocr_pages=ocr_pages)
    if uses_paddleocr_api():
        return _extract_pdf_via_paddleocr_api(pdf_path, page_count=page_count, ocr_pages=ocr_pages)
    return None


def _extract_pdf_via_paddleocr_api(
    pdf_path: Path,
    *,
    page_count: int,
    ocr_pages: list[int],
) -> tuple[str, dict[str, Any]]:
    from ...ocr.engines.paddleocr_client import PaddleOCRAPIError, extract_local_file
    from ...ocr.parse_settings import require_paddleocr_api

    settings = require_paddleocr_api()
    try:
        result = extract_local_file(
            pdf_path,
            token=settings.paddleocr_token,
            base_url=settings.paddleocr_base_url,
            model=settings.paddleocr_model,
        )
    except (PaddleOCRAPIError, RuntimeError) as exc:
        raise ValueError(str(exc)) from exc
    markdown = html_markup_to_text(str(result.get("markdown") or "")).strip()
    if not markdown:
        raise ValueError("PaddleOCR 官方 API 没有返回可用文本")
    total_pages = int(result.get("total_pages") or page_count or 0)
    return markdown, {
        "page_count": total_pages or page_count,
        "pages_using_ocr": ocr_pages or list(range(1, (total_pages or page_count) + 1)),
        "pages_text_only": [],
        "engine": "paddleocr_api",
        "remote_ocr_pages": result.get("ocr_pages") or [],
        "paddleocr_model": settings.paddleocr_model,
        "paddleocr_job_id": result.get("job_id") or "",
    }


def _extract_pdf_via_mineru(
    pdf_path: Path,
    *,
    page_count: int,
    ocr_pages: list[int],
) -> tuple[str, dict[str, Any]]:
    from ...ocr.engines.mineru_client import MinerUError, extract_local_file
    from ...ocr.parse_settings import require_mineru

    settings = require_mineru()
    try:
        result = extract_local_file(
            pdf_path,
            token=settings.mineru_token,
            base_url=settings.mineru_base_url,
            model=settings.mineru_model,
            is_ocr=True,
        )
    except (MinerUError, RuntimeError) as exc:
        raise ValueError(str(exc)) from exc
    markdown = html_markup_to_text(str(result.get("markdown") or "")).strip()
    if not markdown:
        raise ValueError("MinerU 没有返回可用文本")
    total_pages = int(result.get("total_pages") or page_count or 0)
    return markdown, {
        "page_count": total_pages or page_count,
        "pages_using_ocr": ocr_pages or list(range(1, (total_pages or page_count) + 1)),
        "pages_text_only": [],
        "engine": "mineru",
        "mineru_model": settings.mineru_model,
        "mineru_batch_id": result.get("batch_id") or "",
    }


def extract_pdf_markdown(
    pdf_path: Path,
    *,
    enable_ocr: bool = False,
    min_chars_per_page: int = 20,
) -> str:
    """Extract a readable Markdown approximation from a PDF.

    Text-layer pages work with pypdf by default. If the optional PDF bundle is
    installed, PyMuPDF4LLM keeps more paragraph, heading, list and simple table
    structure. OCR pages use conservative paragraph reconstruction.
    """
    _ensure_pdf_dependencies()
    try:
        reader = PdfReader(str(pdf_path))
    except Exception as exc:
        raise ValueError(f"无法读取 PDF：{exc}") from exc

    if getattr(reader, "is_encrypted", False):
        raise ValueError(
            "PDF 已加密，当前版本不支持输入密码解密，请先在本地解密后再上传。"
        )

    page_count = len(reader.pages)
    if page_count == 0:
        return ""

    page_chunks_by_index: dict[int, str] = {}
    local_rapidocr = enable_ocr and _uses_local_rapidocr()

    doc = fitz.open(pdf_path) if fitz is not None else None
    try:
        text_page_indices, pages_using_ocr, needs_ocr_without_flag = _classify_pdf_pages(
            reader, doc, page_count,
            enable_ocr=enable_ocr,
            min_chars_per_page=min_chars_per_page,
            rescan_invisible_text=local_rapidocr,
        )

        if local_rapidocr and pages_using_ocr:
            page_chunks_by_index.update(_rapidocr_pages(pdf_path, pages_using_ocr)[0])
        elif enable_ocr and pages_using_ocr:
            remote = _extract_pdf_via_remote_engine(
                pdf_path, page_count=page_count, ocr_pages=pages_using_ocr
            )
            if remote is not None:
                return remote[0]
            for completed, page_number in enumerate(pages_using_ocr):
                report_progress(
                    "pdf_ocr",
                    completed,
                    len(pages_using_ocr),
                    f"正在识别扫描页面：{page_number}/{page_count} 页",
                )
                try:
                    png = _render_page_to_png_bytes(pdf_path, page_number - 1)
                except MemoryError as exc:
                    raise RuntimeError(f"第 {page_number} 页过大，无法处理，请拆分该页后重试。") from exc
                ocr_text = normalize_ocr_text(_ocr_png_bytes(png))
                page_chunks_by_index[page_number - 1] = _plain_text_to_markdown(ocr_text)

        if pages_using_ocr:
            report_progress("pdf_ocr", len(pages_using_ocr), len(pages_using_ocr),
                            f"扫描页面识别完成，共 {page_count} 页")
        page_chunks_by_index.update(
            _extract_text_pages_markdown(pdf_path, reader, doc, text_page_indices)
        )
    finally:
        if doc is not None:
            doc.close()

    if needs_ocr_without_flag:
        raise ValueError(_pdf_ocr_install_message(needs_ocr_without_flag))

    return _join_extracted_page_chunks(page_chunks_by_index, page_count)


def _join_extracted_page_chunks(chunks_by_index: dict[int, str], page_count: int) -> str:
    joined = "\n\n".join(
        chunks_by_index[index].strip()
        for index in range(page_count)
        if chunks_by_index.get(index, "").strip()
    )
    return _merge_extracted_markdown_blocks(joined.splitlines()).strip()


def _extract_text_page_markdown(page: Any) -> str:
    try:
        page_dict = page.get_text("dict", sort=True)
    except TypeError:  # pragma: no cover - older PyMuPDF
        page_dict = page.get_text("dict")
    text_blocks = [
        block for block in page_dict.get("blocks", []) if block.get("type") == 0
    ]
    sizes = [
        float(span.get("size") or 0)
        for block in text_blocks
        for line in block.get("lines", [])
        for span in line.get("spans", [])
        if str(span.get("text") or "").strip() and float(span.get("size") or 0) > 0
    ]
    body_size = _median(sizes) if sizes else 0.0

    blocks: list[str] = []
    for block in text_blocks:
        line_entries = [
            entry
            for line in block.get("lines", [])
            if (entry := _pdf_line_to_markdown(line, body_size))["plain"]
        ]
        if not line_entries:
            continue

        if len(line_entries) == 1:
            entry = line_entries[0]
            text = entry["markdown"]
            if _looks_like_pdf_heading(entry, body_size):
                text = f"{'#' * entry['heading_level']} {text}"
            elif _looks_like_list_line(entry["plain"]):
                text = _normalize_list_line(text)
            blocks.append(text)
            continue

        paragraph_lines: list[str] = []
        for entry in line_entries:
            if _looks_like_pdf_heading(entry, body_size):
                if paragraph_lines:
                    blocks.append(_join_wrapped_lines(paragraph_lines))
                    paragraph_lines = []
                blocks.append(f"{'#' * entry['heading_level']} {entry['markdown']}")
            elif _looks_like_list_line(entry["plain"]):
                if paragraph_lines:
                    blocks.append(_join_wrapped_lines(paragraph_lines))
                    paragraph_lines = []
                blocks.append(_normalize_list_line(entry["markdown"]))
            else:
                paragraph_lines.append(entry["markdown"])
        if paragraph_lines:
            blocks.append(_join_wrapped_lines(paragraph_lines))

    return "\n\n".join(blocks).strip()


def _pdf_line_to_markdown(line: dict[str, Any], body_size: float) -> dict[str, Any]:
    spans = line.get("spans", [])
    markdown_parts: list[str] = []
    plain_parts: list[str] = []
    sizes: list[float] = []
    bold_count = 0

    for span in spans:
        text = str(span.get("text") or "")
        if not text:
            continue
        plain_parts.append(text)
        size = float(span.get("size") or 0)
        if size:
            sizes.append(size)
        bold = _is_pdf_bold_span(span)
        if bold and text.strip():
            bold_count += 1
            markdown_parts.append(_wrap_markdown_preserving_spaces(text, "**", "**"))
        else:
            markdown_parts.append(text)

    plain = "".join(plain_parts).strip()
    avg_size = sum(sizes) / len(sizes) if sizes else body_size
    return {
        "markdown": "".join(markdown_parts).strip(),
        "plain": plain,
        "avg_size": avg_size,
        "bold": bool(spans) and bold_count >= max(1, len(spans) // 2),
        "heading_level": 1 if avg_size >= body_size + 4 else 2,
    }


def _is_pdf_bold_span(span: dict[str, Any]) -> bool:
    font = str(span.get("font") or "").lower()
    return any(token in font for token in ("bold", "black", "heavy", "semibold", "demi"))


def _looks_like_pdf_heading(entry: dict[str, Any], body_size: float) -> bool:
    plain = str(entry["plain"]).strip()
    if not plain or len(plain) > 80:
        return False
    if _looks_like_list_line(plain):
        return False
    if plain.endswith(tuple(_LINE_END_PUNCT)):
        return False
    avg_size = float(entry["avg_size"])
    return avg_size >= body_size + 2 or bool(entry["bold"])


def _plain_text_to_markdown(text: str) -> str:
    paragraphs: list[str] = []
    buffer: list[str] = []

    def flush() -> None:
        nonlocal buffer
        if buffer:
            paragraphs.append(_join_wrapped_lines(buffer))
            buffer = []

    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            flush()
            continue
        if _looks_like_heading_line(line):
            flush()
            paragraphs.append(f"## {line}")
            continue
        if _looks_like_list_line(line):
            flush()
            paragraphs.append(_normalize_list_line(line))
            continue
        if _looks_like_standalone_field(line):
            flush()
            paragraphs.append(line)
            continue

        buffer.append(line)
        if line.endswith(tuple(_LINE_END_PUNCT)):
            flush()

    flush()
    return "\n\n".join(paragraphs).strip()


def _join_wrapped_lines(lines: list[str]) -> str:
    if not lines:
        return ""
    result = lines[0].strip()
    for line in lines[1:]:
        result = _join_pdf_fragments(result, line.strip())
    return result


def _join_pdf_fragments(left: str, right: str) -> str:
    if not left:
        return right
    if not right:
        return left
    if _is_ascii_word(left[-1]) and _is_ascii_word(right[0]):
        return f"{left} {right}"
    return left + right


def _is_ascii_word(char: str) -> bool:
    return char.isascii() and (char.isalnum() or char in ")]}")


def _looks_like_heading_line(line: str) -> bool:
    if len(line) > 40 or line.endswith(tuple(_LINE_END_PUNCT)):
        return False
    return bool(re.match(r"^(第[一二三四五六七八九十百千万\d]+[章节部分]|[一二三四五六七八九十]+、)", line))


def _looks_like_list_line(line: str) -> bool:
    return bool(re.match(r"^([一二三四五六七八九十]+、|\d+[.、]|[（(][一二三四五六七八九十\d]+[）)])", line.strip()))


def _normalize_list_line(line: str) -> str:
    if line.lstrip().startswith(("-", "*", "+")):
        return line
    return f"- {line}"


def _looks_like_standalone_field(line: str) -> bool:
    return bool(re.match(r"^[\u4e00-\u9fffA-Za-z0-9（）()]{1,16}[：:]", line))


def _wrap_markdown_preserving_spaces(text: str, prefix: str, suffix: str) -> str:
    leading = text[: len(text) - len(text.lstrip())]
    trailing = text[len(text.rstrip()) :]
    core = text.strip()
    if not core:
        return text
    return f"{leading}{prefix}{core}{suffix}{trailing}"


def _median(values: list[float]) -> float:
    ordered = sorted(values)
    mid = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[mid]
    return (ordered[mid - 1] + ordered[mid]) / 2
