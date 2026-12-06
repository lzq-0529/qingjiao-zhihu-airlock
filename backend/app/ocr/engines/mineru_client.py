from __future__ import annotations

import io
import json
import time
import zipfile
from pathlib import Path
from typing import Any, Callable
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


DEFAULT_POLL_SECONDS = 2.0
DEFAULT_TIMEOUT_SECONDS = 480
MAX_UPLOAD_BYTES = 200 * 1024 * 1024
TOKEN_HELP = "请到 https://mineru.net/apiManage/token 创建 Token，并在系统管理里填写。"


class MinerUError(RuntimeError):
    pass


def extract_local_file(
    path: Path,
    *,
    token: str,
    base_url: str,
    model: str = "vlm",
    is_ocr: bool = True,
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
    poll_seconds: float = DEFAULT_POLL_SECONDS,
    request_json: Callable[..., dict[str, Any]] | None = None,
    upload_bytes: Callable[[str, bytes], None] | None = None,
    download_bytes: Callable[[str], bytes] | None = None,
    sleeper: Callable[[float], None] | None = None,
) -> dict[str, Any]:
    """Upload a local file to MinerU precision API and return markdown."""
    source = Path(path)
    if not source.is_file():
        raise MinerUError(f"找不到要解析的文件：{source}")
    size = source.stat().st_size
    if size <= 0:
        raise MinerUError("文件是空的，MinerU 无法解析")
    if size > MAX_UPLOAD_BYTES:
        raise MinerUError("文件超过 MinerU 限制（200MB），请拆分后再试")

    http_json = request_json or _request_json
    put_file = upload_bytes or _put_bytes
    fetch = download_bytes or _get_bytes
    sleep = sleeper or time.sleep
    base = str(base_url or "").rstrip("/")
    headers = {
        "Authorization": f"Bearer {token.strip()}",
        "Accept": "*/*",
    }
    applied = http_json(
        "POST",
        f"{base}/api/v4/file-urls/batch",
        headers=headers,
        body={
            "files": [{"name": source.name, "is_ocr": bool(is_ocr)}],
            "model_version": model or "vlm",
            "enable_table": True,
            "language": "ch",
        },
    )
    data = _payload_data(applied)
    batch_id = str(data.get("batch_id") or "").strip()
    urls = data.get("file_urls") or []
    if not batch_id or not urls:
        raise MinerUError("MinerU 没有返回上传地址，请稍后重试")
    put_file(str(urls[0]), source.read_bytes())

    deadline = time.time() + timeout_seconds
    last_state = "waiting-file"
    while time.time() < deadline:
        polled = http_json(
            "GET",
            f"{base}/api/v4/extract-results/batch/{batch_id}",
            headers=headers,
        )
        item = _first_result(_payload_data(polled))
        last_state = str(item.get("state") or last_state)
        if last_state == "done":
            zip_url = str(item.get("full_zip_url") or "").strip()
            if not zip_url:
                raise MinerUError("MinerU 解析完成但没有返回结果包")
            markdown = _markdown_from_zip(fetch(zip_url))
            progress = item.get("extract_progress") or {}
            return {
                "markdown": markdown,
                "batch_id": batch_id,
                "file_name": str(item.get("file_name") or source.name),
                "total_pages": int(progress.get("total_pages") or 0),
            }
        if last_state == "failed":
            raise MinerUError(str(item.get("err_msg") or "MinerU 解析失败").strip() or "MinerU 解析失败")
        sleep(poll_seconds)

    raise MinerUError(f"MinerU 解析超时（最后状态：{last_state}），请稍后重试或换更小的文件")


def _payload_data(payload: dict[str, Any]) -> dict[str, Any]:
    code = payload.get("code")
    if code not in {0, "0", None}:
        raise MinerUError(_friendly_error(payload))
    data = payload.get("data")
    if not isinstance(data, dict):
        raise MinerUError(_friendly_error(payload) or "MinerU 返回格式异常")
    return data


def _first_result(data: dict[str, Any]) -> dict[str, Any]:
    rows = data.get("extract_result")
    if isinstance(rows, dict):
        return rows
    if isinstance(rows, list) and rows:
        first = rows[0]
        if isinstance(first, dict):
            return first
    raise MinerUError("MinerU 还没有返回解析进度")


def _markdown_from_zip(blob: bytes) -> str:
    try:
        with zipfile.ZipFile(io.BytesIO(blob)) as archive:
            names = archive.namelist()
            preferred = [name for name in names if Path(name).name.lower() == "full.md"]
            fallback = [name for name in names if name.lower().endswith(".md")]
            chosen = (preferred or fallback or [None])[0]
            if not chosen:
                raise MinerUError("MinerU 结果包里没有 Markdown")
            return archive.read(chosen).decode("utf-8", errors="replace")
    except zipfile.BadZipFile as exc:
        raise MinerUError("MinerU 结果包损坏，请重试") from exc


def _friendly_error(payload: dict[str, Any]) -> str:
    code = str(payload.get("code") or "")
    msg = str(payload.get("msg") or payload.get("message") or "").strip()
    if code in {"A0202", "A0211"}:
        return f"MinerU Token 无效或已过期。{TOKEN_HELP}"
    if code == "-60018":
        return "今日 MinerU 解析额度已用完，请明天再试或更换账号 Token"
    if msg:
        return f"MinerU：{msg}"
    return "MinerU 接口调用失败"


def _request_json(
    method: str,
    url: str,
    *,
    headers: dict[str, str],
    body: dict[str, Any] | None = None,
    timeout: float = 60,
) -> dict[str, Any]:
    raw = _http(method, url, headers=headers, json_body=body, timeout=timeout)
    if not raw:
        return {}
    try:
        payload = json.loads(raw.decode("utf-8"))
    except json.JSONDecodeError as exc:
        raise MinerUError("MinerU 返回了无法解析的内容") from exc
    if not isinstance(payload, dict):
        raise MinerUError("MinerU 返回格式异常")
    return payload


def _put_bytes(url: str, data: bytes) -> None:
    raw = _http("PUT", url, headers={"Accept": "*/*"}, data=data, timeout=180)
    del raw


def _get_bytes(url: str) -> bytes:
    return _http("GET", url, headers={"Accept": "*/*"}, timeout=180)


def _http(
    method: str,
    url: str,
    *,
    headers: dict[str, str],
    data: bytes | None = None,
    json_body: dict[str, Any] | None = None,
    timeout: float = 60,
) -> bytes:
    payload = data
    hdrs = dict(headers)
    if json_body is not None:
        payload = json.dumps(json_body).encode("utf-8")
        hdrs.setdefault("Content-Type", "application/json")
    request = Request(url, data=payload, headers=hdrs, method=method)
    try:
        with urlopen(request, timeout=timeout) as response:
            return response.read()
    except HTTPError as exc:
        detail = exc.read()
        try:
            payload = json.loads(detail.decode("utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError):
            payload = {"msg": detail.decode("utf-8", errors="replace") or exc.reason}
        if isinstance(payload, dict):
            raise MinerUError(_friendly_error(payload)) from exc
        raise MinerUError(f"MinerU HTTP {exc.code}") from exc
    except URLError as exc:
        raise MinerUError(f"无法连接 MinerU：{exc.reason}") from exc
