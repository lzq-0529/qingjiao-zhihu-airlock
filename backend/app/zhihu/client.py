"""Official Zhihu Open Platform (developer.zhihu.com) HTTP client.

Verified live against https://developer.zhihu.com/docs:
- Auth headers:
  - `Authorization: Bearer <ZHIHU_ACCESS_SECRET>`
  - `X-Request-Timestamp: <unix_seconds>`
  - `Content-Type: application/json`
- Zhida Agent (`POST /v1/chat/completions`):
  - Uses `stream: true` (SSE `text/event-stream`) so deep reasoning models
    (`zhida-thinking-1p5`, `zhida-agent`) never hit the upstream 504 gateway timeout.
  - Sends a single `role: "user"` message (combining instructions + redacted payload),
    which matches Zhihu Zhida's supported message schema cleanly.
- Zhihu Search (`GET /api/v1/content/zhihu_search`):
  - Query params: `Query`, `Count` (1..10), `SortBy` (`VoteUpCount:desc`).
  - Response envelope: `{"Code": 0, "Message": "success", "Data": {"Items": [...]}}`.
- Quota (`GET /api/v1/quota`):
  - Response envelope: `{"Code": 0, "Message": "success", "Data": [...]}`.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import threading
import time
from typing import Any
from urllib.parse import quote

import httpx

DEFAULT_API_BASE = "https://developer.zhihu.com"
DEFAULT_ZHIDA_BASE = "https://developer.zhihu.com"
DEFAULT_ZHIDA_MODEL = "zhida-thinking-1p5"

_CACHE_LOCK = threading.Lock()
_ZHIDA_CACHE: dict[str, tuple[float, str]] = {}
_SEARCH_CACHE: dict[str, tuple[float, list[dict[str, Any]]]] = {}
_QUOTA_CACHE: tuple[float, dict[str, Any]] | None = None
_CACHE_LOADED_PATH: str | None = None

_ZHIDA_CACHE_TTL_S = 72 * 3600
_SEARCH_CACHE_TTL_S = 72 * 3600
_QUOTA_CACHE_TTL_S = 60.0


def _cache_file_path() -> Path:
    from ..core.config import data_dir

    return data_dir() / "zhihu_api_cache.json"


def _ensure_disk_cache_loaded_locked() -> None:
    global _CACHE_LOADED_PATH
    path = _cache_file_path()
    key = str(path)
    if _CACHE_LOADED_PATH == key:
        return
    _CACHE_LOADED_PATH = key
    if not path.is_file():
        return
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        now = time.time()
        for k, v in (raw.get("zhida") or {}).items():
            if isinstance(v, list) and len(v) == 2 and now - float(v[0]) < _ZHIDA_CACHE_TTL_S:
                _ZHIDA_CACHE[str(k)] = (float(v[0]), str(v[1]))
        for k, v in (raw.get("search") or {}).items():
            if isinstance(v, list) and len(v) == 2 and now - float(v[0]) < _SEARCH_CACHE_TTL_S:
                _SEARCH_CACHE[str(k)] = (float(v[0]), list(v[1]))
    except Exception:
        pass


def _persist_disk_cache_locked() -> None:
    try:
        path = _cache_file_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        now = time.time()
        payload = {
            "zhida": {k: [ts, val] for k, (ts, val) in _ZHIDA_CACHE.items() if now - ts < _ZHIDA_CACHE_TTL_S},
            "search": {k: [ts, val] for k, (ts, val) in _SEARCH_CACHE.items() if now - ts < _SEARCH_CACHE_TTL_S},
        }
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)
    except Exception:
        pass

_REFUSAL_MARKERS = (
    "非常抱歉，我目前无法针对您的问题提供更多信息",
    "抱歉，我无法回答这个问题",
)


class ZhihuApiError(RuntimeError):
    """Raised when an upstream Zhihu Open Platform request fails."""


def _normalize_sort_by(sort_by: str) -> str:
    raw = (sort_by or "").strip()
    if not raw:
        return "VoteUpCount:desc"
    if ":" in raw:
        return raw
    return f"{raw}:desc"


def _parse_zhida_sse_lines(lines: Any) -> str:
    chunks: list[str] = []
    for raw_line in lines:
        line = str(raw_line or "").strip()
        if not line or not line.startswith("data:"):
            continue
        data_str = line[5:].strip()
        if not data_str or data_str == "[DONE]":
            if data_str == "[DONE]":
                break
            continue
        try:
            obj = json.loads(data_str)
        except ValueError:
            continue
        if isinstance(obj, dict) and obj.get("Code") not in (None, 0):
            raise ZhihuApiError(str(obj.get("Message") or f"Zhihu error code {obj.get('Code')}"))
        choices = obj.get("choices") if isinstance(obj, dict) else None
        if not isinstance(choices, list) or not choices:
            continue
        first = choices[0] if isinstance(choices[0], dict) else {}
        delta = first.get("delta") if isinstance(first.get("delta"), dict) else {}
        piece = delta.get("content")
        if isinstance(piece, str) and piece:
            chunks.append(piece)
            continue
        msg = first.get("message") if isinstance(first.get("message"), dict) else {}
        if isinstance(msg.get("content"), str) and msg["content"]:
            chunks.append(msg["content"])
    return "".join(chunks).strip()


def _parse_zhida_json(data: Any) -> str:
    if not isinstance(data, dict):
        return ""
    if data.get("Code") not in (None, 0):
        raise ZhihuApiError(str(data.get("Message") or f"Zhihu error code {data.get('Code')}"))
    choices = data.get("choices") or []
    if choices and isinstance(choices[0], dict):
        msg = choices[0].get("message") or {}
        content = msg.get("content") or choices[0].get("text")
        if isinstance(content, str) and content.strip():
            return content.strip()
    for key in ("data", "Data"):
        box = data.get(key)
        if isinstance(box, dict):
            content = box.get("content") or box.get("answer") or box.get("Content")
            if isinstance(content, str) and content.strip():
                return content.strip()
    return ""


class ZhihuOpenClient:
    """Thin, transparent HTTP client for Zhihu Zhida Agent and Zhihu Search APIs."""

    def __init__(
        self,
        *,
        access_secret: str | None = None,
        api_base: str | None = None,
        zhida_base: str | None = None,
        default_model: str | None = None,
        timeout: float = 120.0,
    ) -> None:
        self.access_secret = (
            access_secret
            if access_secret is not None
            else os.environ.get("ZHIHU_ACCESS_SECRET", "").strip()
        )
        self.api_base = (
            api_base or os.environ.get("ZHIHU_API_BASE", "").strip() or DEFAULT_API_BASE
        ).rstrip("/")
        self.zhida_base = (
            zhida_base or os.environ.get("ZHIHU_ZHIDA_BASE", "").strip() or DEFAULT_ZHIDA_BASE
        ).rstrip("/")
        self.default_model = (
            default_model
            or os.environ.get("ZHIHU_ZHIDA_MODEL", "").strip()
            or DEFAULT_ZHIDA_MODEL
        )
        self.timeout = timeout

    @property
    def is_live(self) -> bool:
        return bool(self.access_secret)

    def _headers(self, oauth_token: str | None = None) -> dict[str, str]:
        headers = {
            "Authorization": f"Bearer {self.access_secret}",
            "X-Request-Timestamp": str(int(time.time())),
            "Content-Type": "application/json",
        }
        if oauth_token:
            headers["X-OAuth-Token"] = oauth_token
        return headers

    def get_quota(self) -> dict[str, Any] | None:
        global _QUOTA_CACHE
        if not self.is_live:
            return None
        now = time.time()
        with _CACHE_LOCK:
            if _QUOTA_CACHE and now - _QUOTA_CACHE[0] < _QUOTA_CACHE_TTL_S:
                return _QUOTA_CACHE[1]
        url = f"{self.api_base}/api/v1/quota"
        try:
            with httpx.Client(timeout=10.0) as client:
                resp = client.get(
                    url,
                    params={"APIIDs": "zhida_openai,zhihu_search"},
                    headers=self._headers(),
                )
            if resp.status_code >= 400:
                return None
            raw = resp.json()
            if raw.get("Code") not in (None, 0):
                return None
            rows = raw.get("Data") or raw.get("data") or []
            summary: dict[str, Any] = {}
            for row in rows:
                if not isinstance(row, dict):
                    continue
                api_id = str(row.get("APIID") or "").strip()
                if api_id:
                    summary[api_id] = {
                        "total": _safe_int(row.get("TotalQuota")),
                        "used": _safe_int(row.get("TotalUsed")),
                        "remaining": _safe_int(row.get("RemainingQuota")),
                    }
            with _CACHE_LOCK:
                _QUOTA_CACHE = (now, summary)
            return summary
        except Exception:
            return None

    def status(self, *, include_quota: bool = False) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "configured": self.is_live,
            "mode": "live" if self.is_live else "offline_replay",
            "api_base": self.api_base,
            "zhida_model": self.default_model,
            "endpoints": {
                "zhida": f"{self.zhida_base}/v1/chat/completions",
                "zhihu_search": f"{self.api_base}/api/v1/content/zhihu_search",
                "quota": f"{self.api_base}/api/v1/quota",
            },
            "hint": (
                "已连接知乎数据开放平台实时 API（Access Secret 已就绪）"
                if self.is_live
                else "当前为免密钥离线演示模式；配置环境变量 ZHIHU_ACCESS_SECRET 后立即切换实时知乎直答与知乎搜索 API。"
            ),
        }
        if include_quota and self.is_live:
            quota = self.get_quota()
            if quota is not None:
                payload["quota"] = quota
        return payload

    def get_cached_zhida(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        model: str | None = None,
    ) -> str | None:
        chosen_model = (model or self.default_model).strip() or self.default_model
        combined_user = (
            f"{system_prompt.strip()}\n\n{user_prompt.strip()}"
            if system_prompt.strip()
            else user_prompt.strip()
        )
        cache_key = hashlib.sha256(f"{chosen_model}\n{combined_user}".encode("utf-8")).hexdigest()
        now = time.time()
        with _CACHE_LOCK:
            _ensure_disk_cache_loaded_locked()
            cached = _ZHIDA_CACHE.get(cache_key)
            if cached and now - cached[0] < _ZHIDA_CACHE_TTL_S:
                return cached[1]
        return None

    def call_zhida(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        model: str | None = None,
        use_cache: bool = True,
    ) -> str:
        if not self.is_live:
            raise ZhihuApiError("ZHIHU_ACCESS_SECRET is not configured")

        chosen_model = (model or self.default_model).strip() or self.default_model
        combined_user = (
            f"{system_prompt.strip()}\n\n{user_prompt.strip()}"
            if system_prompt.strip()
            else user_prompt.strip()
        )
        cache_key = hashlib.sha256(f"{chosen_model}\n{combined_user}".encode("utf-8")).hexdigest()
        now = time.time()
        if use_cache:
            with _CACHE_LOCK:
                _ensure_disk_cache_loaded_locked()
                cached = _ZHIDA_CACHE.get(cache_key)
                if cached and now - cached[0] < _ZHIDA_CACHE_TTL_S:
                    return cached[1]

        url = f"{self.zhida_base}/v1/chat/completions"
        models_to_try = [chosen_model]
        if chosen_model != "zhida-fast-1p5":
            models_to_try.append(chosen_model)  # 1 retry on transient empty SSE stream

        content = ""
        last_exc: Exception | None = None
        for attempt_idx, try_model in enumerate(models_to_try):
            payload = {
                "model": try_model,
                "messages": [{"role": "user", "content": combined_user}],
                "stream": True,
            }
            try:
                with httpx.Client(timeout=self.timeout) as client:
                    with client.stream("POST", url, json=payload, headers=self._headers()) as resp:
                        if resp.status_code >= 400:
                            body = resp.read().decode("utf-8", errors="replace")[:240]
                            raise ZhihuApiError(f"知乎直答接口返回 HTTP {resp.status_code}: {body}")
                        ct = (resp.headers.get("content-type") or "").lower()
                        if "event-stream" in ct:
                            content = _parse_zhida_sse_lines(resp.iter_lines())
                        else:
                            raw_body = resp.read().decode("utf-8", errors="replace")
                            content = _parse_zhida_json(json.loads(raw_body))
                if content:
                    break
            except httpx.HTTPError as exc:
                last_exc = ZhihuApiError(f"连接知乎直答接口失败: {exc}")
                if attempt_idx + 1 >= len(models_to_try):
                    raise last_exc from exc
            except ValueError as exc:
                last_exc = ZhihuApiError(f"解析知乎直答响应失败: {exc}")
                if attempt_idx + 1 >= len(models_to_try):
                    raise last_exc from exc

        if not content:
            if last_exc is not None:
                raise last_exc
            raise ZhihuApiError("知乎直答返回结构中未找到有效文本内容")
        if any(marker in content for marker in _REFUSAL_MARKERS) and len(content) < 120:
            raise ZhihuApiError(f"知乎直答触发安全拒答回执：{content}")

        if use_cache:
            with _CACHE_LOCK:
                _ensure_disk_cache_loaded_locked()
                _ZHIDA_CACHE[cache_key] = (time.time(), content)
                _persist_disk_cache_locked()
        return content

    def zhihu_search(
        self,
        query: str,
        *,
        count: int = 5,
        sort_by: str = "VoteUpCount:desc",
        use_cache: bool = True,
    ) -> list[dict[str, Any]]:
        if not self.is_live:
            raise ZhihuApiError("ZHIHU_ACCESS_SECRET is not configured")

        norm_sort = _normalize_sort_by(sort_by)
        norm_count = min(max(int(count), 1), 10)
        cache_key = f"{query.strip()}|{norm_count}|{norm_sort}"
        now = time.time()
        if use_cache:
            with _CACHE_LOCK:
                _ensure_disk_cache_loaded_locked()
                cached = _SEARCH_CACHE.get(cache_key)
                if cached and now - cached[0] < _SEARCH_CACHE_TTL_S:
                    return list(cached[1])

        url = f"{self.api_base}/api/v1/content/zhihu_search"
        params = {
            "Query": query,
            "Count": norm_count,
            "SortBy": norm_sort,
        }
        try:
            with httpx.Client(timeout=20.0) as client:
                resp = client.get(url, params=params, headers=self._headers())
        except httpx.HTTPError as exc:
            raise ZhihuApiError(f"连接知乎搜索接口失败: {exc}") from exc

        if resp.status_code >= 400:
            raise ZhihuApiError(
                f"知乎搜索接口返回 HTTP {resp.status_code}: {resp.text[:240]}"
            )

        raw = resp.json()
        if isinstance(raw, dict) and raw.get("Code") not in (None, 0):
            raise ZhihuApiError(
                str(raw.get("Message") or f"知乎搜索业务错误 Code={raw.get('Code')}")
            )

        items = _extract_search_items(raw)
        normalized: list[dict[str, Any]] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            title = str(item.get("Title") or item.get("title") or "").strip()
            body = str(
                item.get("ContentText")
                or item.get("content_text")
                or item.get("excerpt")
                or item.get("content")
                or ""
            ).strip()
            link = str(item.get("Url") or item.get("url") or "").strip()
            author = str(
                item.get("AuthorName") or item.get("author_name") or "知乎专业答主"
            ).strip()
            badge = str(
                item.get("AuthorBadgeText")
                or item.get("AuthorBadge")
                or item.get("Headline")
                or item.get("author_badge")
                or ""
            ).strip()
            votes = _safe_int(item.get("VoteUpCount") or item.get("vote_up_count"))
            comments = _safe_int(item.get("CommentCount") or item.get("comment_count"))
            if not title and not body:
                continue
            normalized.append(
                {
                    "title": title or "知乎高赞实务回答",
                    "author_name": author,
                    "author_badge": badge,
                    "vote_up_count": votes,
                    "comment_count": comments,
                    "excerpt": (body[:220] + "…") if len(body) > 220 else body,
                    "url": link or f"https://www.zhihu.com/search?type=content&q={quote(query)}",
                }
            )
        if use_cache and normalized:
            with _CACHE_LOCK:
                _ensure_disk_cache_loaded_locked()
                _SEARCH_CACHE[cache_key] = (time.time(), list(normalized))
                _persist_disk_cache_locked()
        return normalized


def _extract_search_items(raw: Any) -> list[Any]:
    if isinstance(raw, list):
        return raw
    if not isinstance(raw, dict):
        return []
    for key in ("items", "Items", "list", "List", "results", "Results"):
        if isinstance(raw.get(key), list):
            return raw[key]
    for box_key in ("Data", "data"):
        data = raw.get(box_key)
        if isinstance(data, list):
            return data
        if isinstance(data, dict):
            for key in ("items", "Items", "list", "List", "results", "Results"):
                if isinstance(data.get(key), list):
                    return data[key]
    return []


def _safe_int(value: Any) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def clear_zhihu_caches() -> None:
    global _QUOTA_CACHE, _CACHE_LOADED_PATH
    with _CACHE_LOCK:
        _ZHIDA_CACHE.clear()
        _SEARCH_CACHE.clear()
        _QUOTA_CACHE = None
        _CACHE_LOADED_PATH = None


def get_zhihu_client() -> ZhihuOpenClient:
    return ZhihuOpenClient()
