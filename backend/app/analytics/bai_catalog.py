from __future__ import annotations

import json
import os
import re
import threading
import time
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Callable
from urllib.request import Request, urlopen


DEFAULT_PROMOTIONS_URL = "https://docs.b.ai/llmservice/promotions-and-pricing-notices/"
CATALOG_TTL_SECONDS = 24 * 60 * 60
_CACHE_LOCK = threading.Lock()


class _PromotionSections(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.sections: list[tuple[str, str]] = []
        self._title: list[str] = []
        self._body: list[str] = []
        self._in_heading = False

    def handle_starttag(self, tag: str, _attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() == "h3":
            self._finish()
            self._in_heading = True

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() == "h3":
            self._in_heading = False

    def handle_data(self, data: str) -> None:
        target = self._title if self._in_heading else self._body
        target.append(data)

    def close(self) -> None:
        super().close()
        self._finish()

    def _finish(self) -> None:
        title = " ".join(self._title).strip()
        if title:
            self.sections.append((title, " ".join(self._body)))
        self._title = []
        self._body = []


def free_promotion_names(page_html: str) -> list[str]:
    parser = _PromotionSections()
    parser.feed(page_html)
    parser.close()
    result: list[str] = []
    for title, body in parser.sections:
        text = re.sub(r"\s+", " ", body).strip().lower()
        if "api" in text and re.search(r"\bbilled at\s+0\s+credits\b", text):
            result.append(re.sub(r"\s+", " ", title).strip())
    return result


def match_promotions_to_model_ids(names: list[str], model_ids: list[str]) -> list[dict[str, str]]:
    def normalized(value: str) -> str:
        return re.sub(r"[^a-z0-9]+", "", str(value).lower())

    by_normalized = {normalized(model_id): model_id for model_id in model_ids if model_id}
    matches: list[dict[str, str]] = []
    for name in names:
        model_id = by_normalized.get(normalized(name))
        if model_id and all(item["id"] != model_id for item in matches):
            matches.append({"id": model_id, "name": name})
    return matches


def discover_free_models(
    api_key: str,
    base_url: str,
    promotions_url: str = DEFAULT_PROMOTIONS_URL,
    *,
    open_url: Callable[..., Any] = urlopen,
    timeout: float = 20,
) -> list[dict[str, str]]:
    promotions_request = Request(promotions_url, headers={"User-Agent": "szzz-redact-desk/1.0"})
    with open_url(promotions_request, timeout=timeout) as response:
        promotions_html = response.read().decode("utf-8", errors="replace")

    models_request = Request(
        f"{base_url.rstrip('/')}/models",
        headers={"Authorization": f"Bearer {api_key}", "Accept": "application/json"},
    )
    with open_url(models_request, timeout=timeout) as response:
        payload = json.loads(response.read().decode("utf-8"))
    model_ids = [str(item.get("id") or "") for item in payload.get("data", []) if isinstance(item, dict)]
    return match_promotions_to_model_ids(free_promotion_names(promotions_html), model_ids)


def daily_free_models(
    api_key: str,
    base_url: str,
    cache_path: Path,
    *,
    promotions_url: str | None = None,
    now: float | None = None,
    ttl_seconds: int = CATALOG_TTL_SECONDS,
    discover: Callable[..., list[dict[str, str]]] = discover_free_models,
) -> dict[str, Any]:
    timestamp = time.time() if now is None else now
    cached = _read_cache(cache_path)
    checked_at = float(cached.get("checked_at") or 0)
    if checked_at and timestamp - checked_at < ttl_seconds:
        return {**cached, "stale": False}

    with _CACHE_LOCK:
        cached = _read_cache(cache_path)
        checked_at = float(cached.get("checked_at") or 0)
        if checked_at and timestamp - checked_at < ttl_seconds:
            return {**cached, "stale": False}

        source_url = promotions_url or os.environ.get("SZZZ_BAI_PROMOTIONS_URL") or DEFAULT_PROMOTIONS_URL
        try:
            models = discover(api_key, base_url, source_url)
        except Exception:
            if checked_at:
                return {**cached, "stale": True}
            return {"checked_at": 0, "models": [], "stale": True}

        snapshot = {
            "checked_at": timestamp,
            "models": models,
            "source": source_url,
        }
        _write_cache(cache_path, snapshot)
        return {**snapshot, "stale": False}


def _read_cache(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return payload if isinstance(payload, dict) else {}


def _write_cache(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.chmod(0o600)
    temporary.replace(path)
