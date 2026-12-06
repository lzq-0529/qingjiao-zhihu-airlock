from __future__ import annotations

import json
import time
import uuid
from pathlib import Path
from typing import Any, Callable
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


DEFAULT_BASE_URL = "https://paddleocr.aistudio-app.com"
JOBS_PATH = "/api/v2/ocr/jobs"
DEFAULT_MODEL = "PaddleOCR-VL-1.6"
DEFAULT_POLL_SECONDS = 3.0
DEFAULT_TIMEOUT_SECONDS = 600
TOKEN_HELP = "请到 https://aistudio.baidu.com/account/accessToken 复制 Access Token。"
DOC_MODELS = {
    "PaddleOCR-VL-1.6",
    "PaddleOCR-VL-1.5",
    "PaddleOCR-VL",
    "PP-StructureV3",
}


class PaddleOCRAPIError(RuntimeError):
    pass


def extract_local_file(
    path: Path,
    *,
    token: str,
    base_url: str = DEFAULT_BASE_URL,
    model: str = DEFAULT_MODEL,
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
    poll_seconds: float = DEFAULT_POLL_SECONDS,
    request_json: Callable[..., dict[str, Any]] | None = None,
    download_text: Callable[[str], str] | None = None,
    sleeper: Callable[[float], None] | None = None,
) -> dict[str, Any]:
    """Upload a local file to the official PaddleOCR jobs API and return markdown."""
    source = Path(path)
    if not source.is_file():
        raise PaddleOCRAPIError(f"找不到要解析的文件：{source}")
    if source.stat().st_size <= 0:
        raise PaddleOCRAPIError("文件是空的，PaddleOCR 官方 API 无法解析")

    http_json = request_json or _request_json
    fetch_text = download_text or _get_text
    sleep = sleeper or time.sleep
    jobs_url = _jobs_url(base_url)
    headers = {"Authorization": f"Bearer {token.strip()}", "Accept": "*/*"}
    submitted = http_json(
        "POST",
        jobs_url,
        headers=headers,
        multipart=_file_multipart(source, model),
    )
    job_id = str(_payload_data(submitted).get("jobId") or submitted.get("jobId") or "").strip()
    if not job_id:
        raise PaddleOCRAPIError("PaddleOCR 官方 API 没有返回任务 ID")

    deadline = time.time() + timeout_seconds
    last_state = "pending"
    while time.time() < deadline:
        polled = http_json("GET", f"{jobs_url}/{job_id}", headers=headers)
        data = _payload_data(polled)
        last_state = str(data.get("state") or last_state)
        if last_state == "done":
            markdown, ocr_pages = _resources_from_result(data, fetch_text)
            progress = data.get("extractProgress") or {}
            return {
                "markdown": markdown,
                "ocr_pages": ocr_pages,
                "job_id": job_id,
                "total_pages": int(progress.get("totalPages") or progress.get("extractedPages") or 0),
                "model": model,
            }
        if last_state == "failed":
            raise PaddleOCRAPIError(str(data.get("errorMsg") or "PaddleOCR 官方 API 解析失败").strip())
        sleep(poll_seconds)

    raise PaddleOCRAPIError(f"PaddleOCR 官方 API 解析超时（最后状态：{last_state}）")


def _jobs_url(base_url: str) -> str:
    base = str(base_url or DEFAULT_BASE_URL).rstrip("/")
    if base.endswith(JOBS_PATH):
        return base
    return f"{base}{JOBS_PATH}"


def _file_multipart(path: Path, model: str) -> tuple[bytes, str]:
    optional = {
        "useDocOrientationClassify": False,
        "useDocUnwarping": False,
        "useChartRecognition": False,
        "prettifyMarkdown": True,
    }
    if model not in DOC_MODELS:
        optional = {
            "useDocOrientationClassify": False,
            "useDocUnwarping": False,
            "useTextlineOrientation": False,
        }
    suffix = path.suffix.lower()
    content_type = "application/pdf" if suffix == ".pdf" else "application/octet-stream"
    return _encode_multipart(
        {
            "model": model,
            "optionalPayload": json.dumps(optional, ensure_ascii=False),
        },
        [("file", path.name, path.read_bytes(), content_type)],
    )


def _encode_multipart(
    fields: dict[str, str],
    files: list[tuple[str, str, bytes, str]],
) -> tuple[bytes, str]:
    boundary = f"----szzz{uuid.uuid4().hex}"
    chunks: list[bytes] = []
    for name, value in fields.items():
        chunks.extend(
            [
                f"--{boundary}".encode(),
                f'Content-Disposition: form-data; name="{name}"'.encode(),
                b"",
                value.encode("utf-8"),
            ]
        )
    for name, filename, content, content_type in files:
        chunks.extend(
            [
                f"--{boundary}".encode(),
                f'Content-Disposition: form-data; name="{name}"; filename="{filename}"'.encode(),
                f"Content-Type: {content_type}".encode(),
                b"",
                content,
            ]
        )
    chunks.append(f"--{boundary}--".encode())
    chunks.append(b"")
    return b"\r\n".join(chunks), f"multipart/form-data; boundary={boundary}"


def _payload_data(payload: dict[str, Any]) -> dict[str, Any]:
    code = payload.get("code")
    if code not in {0, "0", 200, "200", None}:
        raise PaddleOCRAPIError(_friendly_error(payload))
    data = payload.get("data")
    if isinstance(data, dict):
        return data
    if any(key in payload for key in ("jobId", "state", "resultUrl")):
        return payload
    raise PaddleOCRAPIError(_friendly_error(payload) or "PaddleOCR 官方 API 返回格式异常")


def _markdown_from_result(data: dict[str, Any], fetch_text: Callable[[str], str]) -> str:
    return _resources_from_result(data, fetch_text)[0]


def _resources_from_result(
    data: dict[str, Any],
    fetch_text: Callable[[str], str],
) -> tuple[str, list[dict[str, Any]]]:
    urls = data.get("resultUrl") or {}
    markdown_url = str(urls.get("markdownUrl") or "").strip()
    json_url = str(urls.get("jsonUrl") or "").strip()
    markdown = ""
    ocr_pages: list[dict[str, Any]] = []
    if markdown_url:
        markdown = fetch_text(markdown_url).strip()
    if json_url:
        raw = fetch_text(json_url)
        if not markdown:
            markdown = _markdown_from_jsonl(raw)
        ocr_pages = _ocr_pages_from_jsonl(raw)
    if not markdown:
        raise PaddleOCRAPIError("PaddleOCR 官方 API 完成了任务，但没有返回可用文本")
    return markdown, ocr_pages


def _markdown_from_jsonl(raw: str) -> str:
    pages: list[str] = []
    for line in raw.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            payload = json.loads(line)
        except json.JSONDecodeError:
            continue
        result = payload.get("result") if isinstance(payload, dict) else None
        if not isinstance(result, dict):
            result = payload if isinstance(payload, dict) else {}
        for item in result.get("layoutParsingResults") or []:
            markdown = item.get("markdown") if isinstance(item, dict) else None
            text = ""
            if isinstance(markdown, dict):
                text = str(markdown.get("text") or "").strip()
            elif isinstance(markdown, str):
                text = markdown.strip()
            if text:
                pages.append(text)
        if pages:
            continue
        texts = _ocr_texts(result) or _ocr_texts(payload)
        if texts:
            pages.append("\n".join(texts))
    return "\n\n".join(pages).strip()


def _ocr_texts(payload: dict[str, Any]) -> list[str]:
    pruned = payload.get("prunedResult")
    if isinstance(pruned, dict) and pruned.get("rec_texts"):
        return [str(item).strip() for item in pruned["rec_texts"] if str(item).strip()]
    texts: list[str] = []
    for page in payload.get("ocrResults") or payload.get("pages") or []:
        if not isinstance(page, dict):
            continue
        inner = page.get("prunedResult") or page
        if isinstance(inner, dict) and inner.get("rec_texts"):
            texts.extend(str(item).strip() for item in inner["rec_texts"] if str(item).strip())
    return texts


def _ocr_pages_from_jsonl(raw: str) -> list[dict[str, Any]]:
    pages: list[dict[str, Any]] = []
    for line in raw.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            payload = json.loads(line)
        except json.JSONDecodeError:
            continue
        result = payload.get("result") if isinstance(payload, dict) else None
        if not isinstance(result, dict):
            result = payload if isinstance(payload, dict) else {}
        layouts = result.get("layoutParsingResults") or []
        if layouts:
            for page_index, layout in enumerate(layouts):
                if not isinstance(layout, dict):
                    continue
                pruned = layout.get("prunedResult") or {}
                if not isinstance(pruned, dict):
                    pruned = {}
                width, height = _page_dimensions(pruned, result, page_index)
                pages.append(
                    {
                        "width": width,
                        "height": height,
                        "blocks": _layout_blocks(pruned),
                        # Paragraph blocks carry the markdown; only the
                        # recognition lines can place a field on the page.
                        "lines": _recognition_blocks(pruned),
                    }
                )
            continue
        for page_index, ocr_result in enumerate(result.get("ocrResults") or []):
            if not isinstance(ocr_result, dict):
                continue
            pruned = ocr_result.get("prunedResult") or ocr_result
            if not isinstance(pruned, dict):
                continue
            width, height = _page_dimensions(pruned, result, page_index)
            lines = _recognition_blocks(pruned)
            pages.append(
                {
                    "width": width,
                    "height": height,
                    "blocks": lines,
                    "lines": lines,
                }
            )
    return pages


def _page_dimensions(
    page: dict[str, Any],
    result: dict[str, Any],
    page_index: int = 0,
) -> tuple[float, float]:
    width = _positive_number(page.get("width"))
    height = _positive_number(page.get("height"))
    if width and height:
        return width, height
    shape = page.get("input_img_shape") or page.get("image_shape") or []
    if isinstance(shape, (list, tuple)) and len(shape) >= 2:
        height = _positive_number(shape[0])
        width = _positive_number(shape[1])
    data_info = result.get("dataInfo") or {}
    if isinstance(data_info, dict):
        # PP-OCRv6 reports the rendered size per page, not on dataInfo itself.
        pages = data_info.get("pages")
        if isinstance(pages, list) and page_index < len(pages):
            entry = pages[page_index]
            if isinstance(entry, dict):
                width = width or _positive_number(entry.get("width"))
                height = height or _positive_number(entry.get("height"))
        width = width or _positive_number(data_info.get("width"))
        height = height or _positive_number(data_info.get("height"))
    return width, height


def _layout_blocks(page: dict[str, Any]) -> list[dict[str, Any]]:
    blocks: list[dict[str, Any]] = []
    for item in page.get("parsing_res_list") or []:
        if not isinstance(item, dict):
            continue
        text = str(item.get("block_content") or "").strip()
        bbox = _valid_bbox(item.get("block_bbox") or item.get("bbox"))
        if text and bbox:
            blocks.append({"text": text, "bbox": bbox})
    return blocks or _recognition_blocks(page)


def _recognition_blocks(page: dict[str, Any]) -> list[dict[str, Any]]:
    texts = page.get("rec_texts") or []
    boxes = page.get("rec_boxes") or page.get("dt_boxes") or []
    blocks: list[dict[str, Any]] = []
    if isinstance(texts, list) and isinstance(boxes, list):
        for text, box in zip(texts, boxes):
            bbox = _valid_bbox(box)
            value = str(text or "").strip()
            if value and bbox:
                blocks.append({"text": value, "bbox": bbox})
    if blocks:
        return blocks
    for value in page.values():
        if isinstance(value, dict):
            nested = _recognition_blocks(value)
            if nested:
                return nested
    return []


def _valid_bbox(raw: Any) -> list[float] | None:
    if not isinstance(raw, (list, tuple)) or len(raw) != 4:
        return None
    try:
        x0, y0, x1, y1 = (float(value) for value in raw)
    except (TypeError, ValueError):
        return None
    if x1 <= x0 or y1 <= y0:
        return None
    return [x0, y0, x1, y1]


def _positive_number(raw: Any) -> float:
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return 0.0
    return value if value > 0 else 0.0


def _friendly_error(payload: dict[str, Any]) -> str:
    msg = str(
        payload.get("errorMsg")
        or payload.get("msg")
        or payload.get("message")
        or (payload.get("data") or {}).get("errorMsg")
        or ""
    ).strip()
    code = str(payload.get("code") or "")
    if code in {"401", "403", "10001"} or "token" in msg.lower() or "auth" in msg.lower():
        return f"PaddleOCR Access Token 无效。{TOKEN_HELP}"
    if msg:
        return f"PaddleOCR 官方 API：{msg}"
    return "PaddleOCR 官方 API 调用失败"


def _request_json(
    method: str,
    url: str,
    *,
    headers: dict[str, str],
    json_body: dict[str, Any] | None = None,
    multipart: tuple[bytes, str] | None = None,
    timeout: float = 120,
) -> dict[str, Any]:
    raw = _http(
        method,
        url,
        headers=headers,
        json_body=json_body,
        multipart=multipart,
        timeout=timeout,
    )
    if not raw:
        return {}
    try:
        payload = json.loads(raw.decode("utf-8"))
    except json.JSONDecodeError as exc:
        raise PaddleOCRAPIError("PaddleOCR 官方 API 返回了无法解析的内容") from exc
    if not isinstance(payload, dict):
        raise PaddleOCRAPIError("PaddleOCR 官方 API 返回格式异常")
    return payload


def _get_text(url: str) -> str:
    return _http("GET", url, headers={"Accept": "*/*"}, timeout=180).decode("utf-8", errors="replace")


def _http(
    method: str,
    url: str,
    *,
    headers: dict[str, str],
    json_body: dict[str, Any] | None = None,
    multipart: tuple[bytes, str] | None = None,
    timeout: float = 120,
) -> bytes:
    payload = None
    hdrs = dict(headers)
    if json_body is not None:
        payload = json.dumps(json_body).encode("utf-8")
        hdrs.setdefault("Content-Type", "application/json")
    elif multipart is not None:
        payload, content_type = multipart
        hdrs["Content-Type"] = content_type
    request = Request(url, data=payload, headers=hdrs, method=method)
    try:
        with urlopen(request, timeout=timeout) as response:
            return response.read()
    except HTTPError as exc:
        detail = exc.read()
        try:
            parsed = json.loads(detail.decode("utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError):
            parsed = {"msg": detail.decode("utf-8", errors="replace") or exc.reason}
        if isinstance(parsed, dict):
            raise PaddleOCRAPIError(_friendly_error(parsed)) from exc
        raise PaddleOCRAPIError(f"PaddleOCR 官方 API HTTP {exc.code}") from exc
    except URLError as exc:
        raise PaddleOCRAPIError(f"无法连接 PaddleOCR 官方 API：{exc.reason}") from exc
