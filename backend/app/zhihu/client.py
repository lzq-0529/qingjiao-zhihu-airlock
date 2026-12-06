"""Official Zhihu Open Platform (developer.zhihu.com) HTTP client.

Auth headers per https://developer.zhihu.com/docs:
- `Authorization: Bearer <ZHIHU_ACCESS_SECRET>`
- `X-Request-Timestamp: <unix_seconds>`
- `Content-Type: application/json`
"""
from __future__ import annotations

import os
import time
from typing import Any
from urllib.parse import quote

import httpx

DEFAULT_API_BASE = "https://developer.zhihu.com"
DEFAULT_ZHIDA_BASE = "https://developer.zhihu.com"
DEFAULT_ZHIDA_MODEL = "zhida-thinking-1p5"


class ZhihuApiError(RuntimeError):
    """Raised when an upstream Zhihu Open Platform request fails."""


class ZhihuOpenClient:
    """Thin, transparent HTTP client for Zhihu Zhida Agent and Zhihu Search APIs."""

    def __init__(
        self,
        *,
        access_secret: str | None = None,
        api_base: str | None = None,
        zhida_base: str | None = None,
        default_model: str | None = None,
        timeout: float = 45.0,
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

    def status(self) -> dict[str, Any]:
        return {
            "configured": self.is_live,
            "mode": "live" if self.is_live else "offline_replay",
            "api_base": self.api_base,
            "zhida_model": self.default_model,
            "endpoints": {
                "zhida": f"{self.zhida_base}/v1/chat/completions",
                "zhihu_search": f"{self.api_base}/api/v1/content/zhihu_search",
            },
            "hint": (
                "已连接知乎数据开放平台实时 API（Access Secret 已就绪）"
                if self.is_live
                else "当前为免密钥离线演示模式；配置环境变量 ZHIHU_ACCESS_SECRET 后立即切换实时知乎直答与知乎搜索 API。"
            ),
        }

    def call_zhida(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        model: str | None = None,
    ) -> str:
        if not self.is_live:
            raise ZhihuApiError("ZHIHU_ACCESS_SECRET is not configured")

        chosen_model = (model or self.default_model).strip() or self.default_model
        url = f"{self.zhida_base}/v1/chat/completions"
        payload = {
            "model": chosen_model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "stream": False,
        }
        try:
            with httpx.Client(timeout=self.timeout) as client:
                resp = client.post(url, json=payload, headers=self._headers())
        except httpx.HTTPError as exc:
            raise ZhihuApiError(f"连接知乎直答接口失败: {exc}") from exc

        if resp.status_code >= 400:
            raise ZhihuApiError(
                f"知乎直答接口返回 HTTP {resp.status_code}: {resp.text[:240]}"
            )

        data = resp.json()
        choices = data.get("choices") or []
        if choices and isinstance(choices[0], dict):
            msg = choices[0].get("message") or {}
            content = msg.get("content") or choices[0].get("text")
            if isinstance(content, str) and content.strip():
                return content.strip()
        if isinstance(data.get("data"), dict):
            content = data["data"].get("content") or data["data"].get("answer")
            if isinstance(content, str) and content.strip():
                return content.strip()
        raise ZhihuApiError("知乎直答返回结构中未找到有效文本内容")

    def zhihu_search(
        self,
        query: str,
        *,
        count: int = 5,
        sort_by: str = "VoteUpCount",
    ) -> list[dict[str, Any]]:
        if not self.is_live:
            raise ZhihuApiError("ZHIHU_ACCESS_SECRET is not configured")

        url = f"{self.api_base}/api/v1/content/zhihu_search"
        params = {
            "Query": query,
            "Count": min(max(int(count), 1), 10),
            "SortBy": sort_by,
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
            badge = str(item.get("AuthorBadge") or item.get("author_badge") or "").strip()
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
        return normalized


def _extract_search_items(raw: Any) -> list[Any]:
    if isinstance(raw, list):
        return raw
    if not isinstance(raw, dict):
        return []
    for key in ("items", "Items", "list", "List", "results", "Results"):
        if isinstance(raw.get(key), list):
            return raw[key]
    data = raw.get("data")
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


def get_zhihu_client() -> ZhihuOpenClient:
    return ZhihuOpenClient()
