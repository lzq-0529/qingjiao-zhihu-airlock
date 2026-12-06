from __future__ import annotations

import base64
import json
import re
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any

try:
    import fitz  # PyMuPDF
except ImportError:  # pragma: no cover
    fitz = None  # type: ignore[assignment]

try:
    from PIL import Image
except ImportError:  # pragma: no cover
    Image = None  # type: ignore[assignment]


TEMPLATE_PATH = Path(__file__).with_name("handwriting_templates.json")
DEFAULT_OLLAMA_URL = "http://127.0.0.1:11434/api/generate"
DEFAULT_OLLAMA_MODEL = "qwen3-vl:8b"


@dataclass(frozen=True)
class HandwritingField:
    name: str
    page: int
    box: tuple[float, float, float, float]


@dataclass(frozen=True)
class HandwritingTemplate:
    template_id: str
    label: str
    description: str
    fields: list[HandwritingField]


def load_handwriting_templates() -> dict[str, HandwritingTemplate]:
    from ..core import config

    if config.is_global_region():
        return {}
    raw = json.loads(TEMPLATE_PATH.read_text(encoding="utf-8"))
    templates: dict[str, HandwritingTemplate] = {}
    for template_id, payload in raw.items():
        fields = [
            HandwritingField(
                name=str(field["name"]),
                page=int(field["page"]),
                box=tuple(float(value) for value in field["box"]),  # type: ignore[arg-type]
            )
            for field in payload.get("fields", [])
        ]
        templates[template_id] = HandwritingTemplate(
            template_id=template_id,
            label=str(payload.get("label") or template_id),
            description=str(payload.get("description") or ""),
            fields=fields,
        )
    return templates


def extract_handwriting_by_template(
    input_path: Path,
    *,
    template_id: str,
    output_dir: Path | None = None,
    model: str = DEFAULT_OLLAMA_MODEL,
    render_scale: float = 3.0,
) -> dict[str, Any]:
    if fitz is None or Image is None:
        raise RuntimeError("手写模板提取需要 PyMuPDF 和 Pillow")

    templates = load_handwriting_templates()
    template = templates.get(template_id)
    if template is None:
        raise ValueError(f"未知手写模板：{template_id}")

    if output_dir is not None:
        output_dir.mkdir(parents=True, exist_ok=True)
        crops_dir = output_dir / "crops"
        crops_dir.mkdir(parents=True, exist_ok=True)
    else:
        crops_dir = None

    rows: list[dict[str, Any]] = []
    rendered_pages: dict[int, Any] = {}
    try:
        doc_ctx = fitz.open(input_path)
    except Exception as exc:
        raise ValueError("无法读取 PDF：文件已损坏或不是有效的 PDF 格式") from exc
    try:
        with doc_ctx as document:
            for field in template.fields:
                if field.page < 1 or field.page > document.page_count:
                    rows.append(_error_row(field, f"页码超出范围：{field.page}"))
                    continue

                image = rendered_pages.get(field.page)
                if image is None:
                    pix = document[field.page - 1].get_pixmap(
                        matrix=fitz.Matrix(render_scale, render_scale),
                        alpha=False,
                    )
                    image = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
                    rendered_pages[field.page] = image

                crop = _crop_normalized_box(image, field.box)
                crop_name = f"p{field.page:03d}_{_safe_name(field.name)}.png"
                crop_path = crops_dir / crop_name if crops_dir is not None else None
                if crop_path is not None:
                    crop.save(crop_path)
                    recognized = _recognize_crop(crop_path, field.name, model=model)
                else:
                    recognized = _recognize_crop_image(crop, field.name, model=model)

                crop_base64 = _image_to_base64(crop)
                rows.append(
                    {
                        "field": field.name,
                        "page": field.page,
                        "value": recognized.get("text", ""),
                        "status": "ok" if recognized.get("success") else "error",
                        "error": recognized.get("error", ""),
                        "crop": crop_name if crop_path is not None else "",
                        "crop_base64": crop_base64,
                    }
                )
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError("无法读取 PDF：文件已损坏或不是有效的 PDF 格式") from exc

    if output_dir is not None:
        _write_outputs(output_dir, input_path, template, rows)

    return {
        "template_id": template.template_id,
        "template_label": template.label,
        "source_file": input_path.name,
        "items": rows,
        "output_dir": "",
    }


def _error_row(field: HandwritingField, error: str) -> dict[str, Any]:
    return {
        "field": field.name,
        "page": field.page,
        "value": "",
        "status": "error",
        "error": error,
        "crop": "",
    }


def _crop_normalized_box(image: Any, box: tuple[float, float, float, float]) -> Any:
    width, height = image.size
    x1, y1, x2, y2 = box
    left = max(0, min(width - 1, int(width * x1)))
    top = max(0, min(height - 1, int(height * y1)))
    right = max(left + 1, min(width, int(width * x2)))
    bottom = max(top + 1, min(height, int(height * y2)))
    return _enhance_crop(image.crop((left, top, right, bottom)))


def _enhance_crop(crop: Any) -> Any:
    try:
        from PIL import ImageFilter, ImageOps
    except ImportError:
        return crop
    gray = ImageOps.grayscale(crop)
    gray = ImageOps.autocontrast(gray, cutoff=1)
    gray = gray.filter(ImageFilter.MedianFilter(size=3))
    return gray.filter(ImageFilter.UnsharpMask(radius=1.4, percent=160, threshold=3))


def _recognize_crop(path: Path, field_name: str, *, model: str) -> dict[str, Any]:
    return _call_ollama(path.read_bytes(), field_name, model=model)


def _recognize_crop_image(image: Any, field_name: str, *, model: str) -> dict[str, Any]:
    import io

    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return _call_ollama(buffer.getvalue(), field_name, model=model)


def _image_to_base64(image: Any) -> str:
    import io

    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return base64.b64encode(buffer.getvalue()).decode("ascii")


def _call_ollama(image_bytes: bytes, field_name: str, *, model: str) -> dict[str, Any]:
    prompt = (
        f"请识别图片中字段「{field_name}」对应的手写或填写内容。"
        "只输出字段值，不要解释；如果看不清，用[?]标记；不要凭空补全。"
    )
    payload = {
        "model": model,
        "prompt": prompt,
        "images": [base64.b64encode(image_bytes).decode("ascii")],
        "stream": False,
        "think": False,
        "options": {"temperature": 0, "num_predict": 500},
    }
    request = urllib.request.Request(
        DEFAULT_OLLAMA_URL,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=180) as response:
            data = json.loads(response.read().decode("utf-8"))
    except (OSError, urllib.error.URLError, TimeoutError) as exc:
        return {"success": False, "text": "", "error": f"Ollama 调用失败：{exc}"}

    text = _clean_ollama_response(str(data.get("response") or ""))
    return {"success": True, "text": text, "error": ""}


def _clean_ollama_response(text: str) -> str:
    cleaned = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", text)
    cleaned = cleaned.replace("...done thinking.", "")
    if "Thinking..." in cleaned:
        cleaned = cleaned.split("...done thinking.")[-1]
    return cleaned.strip().strip("`").strip()


def _write_outputs(
    output_dir: Path,
    input_path: Path,
    template: HandwritingTemplate,
    rows: list[dict[str, Any]],
) -> None:
    (output_dir / "handwriting_results.json").write_text(
        json.dumps(
            {
                "source_file": str(input_path),
                "template_id": template.template_id,
                "template_label": template.label,
                "items": rows,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    _write_markdown(output_dir / "handwriting_results.md", input_path, template, rows)
    _write_xlsx(output_dir / "handwriting_results.xlsx", rows)


def _write_markdown(
    output_path: Path,
    input_path: Path,
    template: HandwritingTemplate,
    rows: list[dict[str, Any]],
) -> None:
    lines = [
        "# 手写模板提取结果",
        "",
        f"- 源文件：{input_path}",
        f"- 模板：{template.label} (`{template.template_id}`)",
        "",
        "| 字段 | 页码 | 识别值 | 状态 | 裁剪图 | 错误 |",
        "|---|---:|---|---|---|---|",
    ]
    for row in rows:
        crop = Path(row["crop"]).name if row.get("crop") else ""
        lines.append(
            "| {field} | {page} | {value} | {status} | {crop} | {error} |".format(
                field=_escape_table(str(row.get("field") or "")),
                page=row.get("page") or "",
                value=_escape_table(str(row.get("value") or "")),
                status=_escape_table(str(row.get("status") or "")),
                crop=_escape_table(crop),
                error=_escape_table(str(row.get("error") or "")),
            )
        )
    output_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _write_xlsx(output_path: Path, rows: list[dict[str, Any]]) -> None:
    try:
        from openpyxl import Workbook
    except ImportError:
        return
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "handwriting"
    sheet.append(["字段", "页码", "识别值", "状态", "裁剪图", "错误"])
    for row in rows:
        sheet.append(
            [
                row.get("field", ""),
                row.get("page", ""),
                row.get("value", ""),
                row.get("status", ""),
                row.get("crop", ""),
                row.get("error", ""),
            ]
        )
    workbook.save(output_path)


def _safe_name(value: str) -> str:
    return re.sub(r"[^\w\u4e00-\u9fff.-]+", "_", value).strip("_") or "field"


def _escape_table(value: str) -> str:
    return value.replace("|", "\\|").replace("\n", "<br>")
