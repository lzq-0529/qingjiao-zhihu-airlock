"""Search-engine side of 运营分析: crawler visits, plus Bing and Google traffic when keys exist.

Crawler visits come from the marketing site's own server (apps/china/website/scripts/serve_site.py
appends one JSON line per crawler request), because crawlers do not run the page script
that counts human visits. Bing numbers come from the Bing Webmaster API (API key). Google
numbers come from the Search Console API through a service account. Baidu and Toutiao
publish no traffic API, so for them only crawler visits and a dashboard link are shown.
"""

from __future__ import annotations

import base64
import ipaddress
import json
import os
import re
import socket
import threading
import time
import urllib.parse
import urllib.request
from collections import defaultdict
from concurrent.futures import Future, ThreadPoolExecutor, wait
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import analytics_settings
from .visitor_details import locate

CHINA = timezone(timedelta(hours=8))

# (User-Agent pattern, engine id). Order matters: specific names before generic ones.
CRAWLERS = (
    (r"Baiduspider", "baidu"),
    (r"Bytespider|ToutiaoSpider", "toutiao"),
    (r"Google-Extended", "gemini"),
    (r"Googlebot|Google-InspectionTool|GoogleOther|Storebot-Google|APIs-Google|AdsBot-Google", "google"),
    (r"bingbot|BingPreview|adidxbot|MicrosoftPreview", "bing"),
    (r"Sogou", "sogou"),
    (r"360Spider|HaoSouSpider", "so360"),
    (r"YisouSpider", "shenma"),
    (r"PetalBot", "petal"),
    (r"YandexBot|YandexRenderResourcesBot", "yandex"),
    (r"DuckDuckBot|DuckAssistBot", "duckduckgo"),
    (r"Bravebot", "brave"),
    (r"Applebot", "apple"),
    (r"SeznamBot", "seznam"),
    (r"GPTBot|OAI-SearchBot|ChatGPT-User", "openai"),
    (r"ClaudeBot|Claude-User|Claude-SearchBot|anthropic-ai", "anthropic"),
    (r"PerplexityBot|Perplexity-User", "perplexity"),
    (r"GrokBot|xAI-Bot|xAI-Crawler", "grok"),
    (r"ExaSearchBot|ExaUser", "exa"),
    (r"YouBot", "you"),
    (r"cohere-ai|cohere-training-data-crawler", "cohere"),
    (r"DeepSeekBot|DeepSeek", "deepseek"),
    (r"KimiBot|MoonshotBot", "kimi"),
    (r"MetasoBot|Metaso", "metaso"),
    (r"QwenBot|TongyiBot", "qwen"),
    (r"YuanbaoBot|HunyuanBot", "yuanbao"),
    (r"meta-externalagent|meta-externalfetcher|facebookexternalhit", "meta"),
    (r"Amazonbot", "amazon"),
    (r"CCBot", "commoncrawl"),
)

ENGINES = {
    "baidu": {"label": "百度搜索（网页 / 百度 App / 文心信源）", "group": "search", "category": "国内搜索", "region": "国内", "dashboard": "https://ziyuan.baidu.com/"},
    "shenma": {"label": "夸克 / 神马搜索（夸克 App / 夸克 PC / UC）", "group": "search", "category": "国内搜索", "region": "国内", "dashboard": "https://zhanzhang.sm.cn/"},
    "toutiao": {"label": "头条 / 抖音搜索（字节跳动 · 豆包 AI 信源）", "group": "search", "category": "国内搜索", "region": "国内", "dashboard": "https://zhanzhang.toutiao.com/"},
    "sogou": {"label": "搜狗搜索（腾讯生态 / 微信搜一搜外部信源）", "group": "search", "category": "国内搜索", "region": "国内", "dashboard": "https://zhanzhang.sogou.com/"},
    "so360": {"label": "360 搜索 / 纳米 AI 搜索", "group": "search", "category": "国内搜索", "region": "国内", "dashboard": "https://zhanzhang.so.com/"},
    "petal": {"label": "花瓣搜索（华为浏览器 / 小艺 AI 信源）", "group": "search", "category": "国内搜索", "region": "国内", "dashboard": "https://webmaster.petalsearch.com/"},
    "zhihu": {"label": "知乎生态（知乎搜索 / 专栏回答 / 知乎直达 AI）", "group": "search", "category": "内容与社区", "region": "国内", "dashboard": "https://www.zhihu.com/creator"},
    "wechat": {"label": "微信生态（搜一搜 / 公众号 / 私聊群聊转发）", "group": "search", "category": "内容与社区", "region": "国内", "dashboard": "https://open.weixin.qq.com/"},
    "xiaohongshu": {"label": "小红书（站内搜索 / 笔记评论引流）", "group": "search", "category": "内容与社区", "region": "国内", "dashboard": "https://creator.xiaohongshu.com/"},
    "google": {"label": "Google 搜索（含 Google AI Overviews）", "group": "search", "category": "海外搜索", "region": "海外", "dashboard": "https://search.google.com/search-console"},
    "bing": {"label": "必应 Bing（ChatGPT 搜索、Copilot 底层索引）", "group": "search", "category": "海外搜索", "region": "海外", "dashboard": "https://www.bing.com/webmasters"},
    "yandex": {"label": "Yandex 搜索", "group": "search", "category": "海外搜索", "region": "海外", "dashboard": "https://webmaster.yandex.com/"},
    "duckduckgo": {"label": "DuckDuckGo（含 DuckAssist AI）", "group": "search", "category": "海外搜索", "region": "海外", "dashboard": "https://duckduckgo.com/"},
    "brave": {"label": "Brave Search（独立索引 / Leo AI）", "group": "search", "category": "海外搜索", "region": "海外", "dashboard": "https://search.brave.com/"},
    "apple": {"label": "Apple（Siri / Spotlight / Apple Intelligence）", "group": "search", "category": "海外搜索", "region": "海外", "dashboard": "https://support.apple.com/zh-cn/119829"},
    "seznam": {"label": "Seznam 搜索", "group": "search", "category": "海外搜索", "region": "海外", "dashboard": "https://search.seznam.cz/"},
    "deepseek": {"label": "DeepSeek（深度求索 · 联网搜索）", "group": "ai", "category": "国内 AI 模型", "region": "国内", "dashboard": "https://chat.deepseek.com/"},
    "doubao": {"label": "豆包 AI（字节跳动 · 联网回答引用）", "group": "ai", "category": "国内 AI 模型", "region": "国内", "dashboard": "https://www.doubao.com/"},
    "qwen": {"label": "通义千问 / 夸克 AI（阿里大模型联网检索）", "group": "ai", "category": "国内 AI 模型", "region": "国内", "dashboard": "https://tongyi.aliyun.com/"},
    "kimi": {"label": "Kimi 智能助手（月之暗面 · 联网检索）", "group": "ai", "category": "国内 AI 模型", "region": "国内", "dashboard": "https://kimi.moonshot.cn/"},
    "yuanbao": {"label": "腾讯元宝（混元大模型 · 公众号/全网检索）", "group": "ai", "category": "国内 AI 模型", "region": "国内", "dashboard": "https://yuanbao.tencent.com/"},
    "metaso": {"label": "秘塔 AI 搜索（法律/学术深度检索）", "group": "ai", "category": "国内 AI 模型", "region": "国内", "dashboard": "https://metaso.cn/"},
    "yiyan": {"label": "文心一言 / 百度 AI 伙伴", "group": "ai", "category": "国内 AI 模型", "region": "国内", "dashboard": "https://yiyan.baidu.com/"},
    "chatglm": {"label": "智谱清言（ChatGLM 联网搜索）", "group": "ai", "category": "国内 AI 模型", "region": "国内", "dashboard": "https://chatglm.cn/"},
    "tiangong": {"label": "天工 AI 搜索（昆仑万维）", "group": "ai", "category": "国内 AI 模型", "region": "国内", "dashboard": "https://www.tiangong.cn/"},
    "openai": {"label": "OpenAI（GPTBot、OAI-SearchBot、ChatGPT）", "group": "ai", "category": "海外 AI 模型", "region": "海外", "dashboard": "https://platform.openai.com/docs/bots"},
    "exa": {"label": "Exa AI（Cursor / AI Agent 实时检索信源）", "group": "ai", "category": "海外 AI 模型", "region": "海外", "dashboard": "https://exa.ai/"},
    "perplexity": {"label": "Perplexity AI（实时问答引用引擎）", "group": "ai", "category": "海外 AI 模型", "region": "海外", "dashboard": "https://www.perplexity.ai/"},
    "anthropic": {"label": "Anthropic Claude（ClaudeBot / 联网搜索）", "group": "ai", "category": "海外 AI 模型", "region": "海外", "dashboard": "https://support.anthropic.com/en/articles/8896518"},
    "grok": {"label": "xAI Grok（GrokBot / X 实时检索）", "group": "ai", "category": "海外 AI 模型", "region": "海外", "dashboard": "https://grok.com/"},
    "gemini": {"label": "Google Gemini（Google-Extended / Gemini 联网）", "group": "ai", "category": "海外 AI 模型", "region": "海外", "dashboard": "https://gemini.google.com/"},
    "copilot": {"label": "Microsoft Copilot（必应 AI 对话）", "group": "ai", "category": "海外 AI 模型", "region": "海外", "dashboard": "https://copilot.microsoft.com/"},
    "meta": {"label": "Meta AI（Llama 联网与链接预览抓取）", "group": "ai", "category": "海外 AI 模型", "region": "海外", "dashboard": "https://www.meta.ai/"},
    "you": {"label": "You.com / Phind（开发者 AI 搜索）", "group": "ai", "category": "海外 AI 模型", "region": "海外", "dashboard": "https://you.com/"},
    "amazon": {"label": "Amazonbot（Alexa / Rufus AI 检索）", "group": "ai", "category": "海外 AI 模型", "region": "海外", "dashboard": "https://developer.amazon.com/amazonbot"},
    "cohere": {"label": "Cohere AI（企业 RAG 检索爬虫）", "group": "ai", "category": "海外 AI 模型", "region": "海外", "dashboard": "https://cohere.com/"},
    "commoncrawl": {"label": "Common Crawl（全球大模型训练语料库）", "group": "ai", "category": "海外 AI 模型", "region": "海外", "dashboard": "https://commoncrawl.org/"},
}
FEATURED = tuple(ENGINES.keys())

# Host-name endings each engine documents for checking that a crawler is really theirs: the
# IP's reverse DNS must end in one of these and resolve back to the same IP. Engines not
# listed publish no such rule, so their crawlers can only be taken at their word.
VERIFY_DNS = {
    "baidu": (".baidu.com", ".baidu.jp"),
    "google": (".googlebot.com", ".google.com", ".googleusercontent.com"),
    "bing": (".search.msn.com",),
    "yandex": (".yandex.ru", ".yandex.net", ".yandex.com"),
    "apple": (".applebot.apple.com",),
    "sogou": (".sogou.com",),
    "petal": (".petalsearch.com", ".aspiegel.com"),
}
VERIFY_TTL = 86400

_cache: dict[str, tuple[float, dict]] = {}
_cache_lock = threading.Lock()
CACHE_SECONDS = 1800
_verified: dict[tuple[str, str], tuple[float, str]] = {}
_verify_pending: dict[tuple[str, str], Future] = {}
_verify_lock = threading.Lock()
_verify_pool = ThreadPoolExecutor(max_workers=8, thread_name_prefix="crawler-dns")


def crawler_log_path() -> Path:
    configured = str(os.environ.get("SZZZ_CRAWLER_LOG") or "").strip()
    return Path(configured).expanduser() if configured else Path.home() / "sites" / "logs" / "crawlers.jsonl"


def engine_for(user_agent: str) -> str:
    for pattern, engine in CRAWLERS:
        if re.search(pattern, user_agent or "", re.IGNORECASE):
            return engine
    return ""


def _read_crawler_hits(since: datetime, limit_lines: int = 50000) -> list[dict]:
    path = crawler_log_path()
    if not path.is_file():
        return []
    with path.open("rb") as handle:
        handle.seek(0, os.SEEK_END)
        size = handle.tell()
        handle.seek(max(size - limit_lines * 400, 0))
        lines = handle.read().decode("utf-8", "replace").splitlines()
    hits = []
    for line in lines[-limit_lines:]:
        try:
            item = json.loads(line)
            when = datetime.fromisoformat(item["t"])
        except (ValueError, KeyError, TypeError):
            continue
        if when.tzinfo is None:
            when = when.replace(tzinfo=timezone.utc)
        if when < since:
            continue
        engine = item.get("engine") or engine_for(item.get("ua", ""))
        if not engine:
            continue
        hits.append({**item, "engine": engine, "when": when})
    return hits


def _check_crawler(ip: str, engine: str) -> str:
    """'verified' or 'fake' by forward-confirmed reverse DNS; '' when DNS gave no answer."""
    try:
        host = socket.gethostbyaddr(ip)[0].lower().rstrip(".")
    except socket.herror:
        return "fake"
    except OSError:
        return ""
    if not host.endswith(VERIFY_DNS[engine]):
        return "fake"
    try:
        addresses = {ipaddress.ip_address(info[4][0]) for info in socket.getaddrinfo(host, None)}
    except (OSError, ValueError):
        return ""
    return "verified" if ipaddress.ip_address(ip) in addresses else "fake"


def _run_check(key: tuple[str, str]) -> str:
    result = _check_crawler(*key)
    with _verify_lock:
        if result:
            _verified[key] = (time.monotonic(), result)
        _verify_pending.pop(key, None)
    return result


def verify_crawlers(pairs, budget: float = 5.0) -> dict[tuple[str, str], str]:
    """Check (ip, engine) pairs; checks that outlast the budget finish for the next report."""
    now = time.monotonic()
    results: dict[tuple[str, str], str] = {}
    futures = {}
    for key in dict.fromkeys(pairs):
        ip, engine = key
        if engine not in VERIFY_DNS:
            continue
        try:
            ipaddress.ip_address(ip)
        except ValueError:
            continue
        with _verify_lock:
            hit = _verified.get(key)
            if hit and now - hit[0] < VERIFY_TTL:
                results[key] = hit[1]
                continue
            future = _verify_pending.get(key)
            if future is None:
                future = _verify_pending[key] = _verify_pool.submit(_run_check, key)
        futures[future] = key
    if futures:
        done, _pending = wait(futures, timeout=budget)
        for future in done:
            if future.result():
                results[futures[future]] = future.result()
    return results


def crawler_report(days: int) -> dict:
    since = datetime.now(timezone.utc) - timedelta(days=days)
    hits = _read_crawler_hits(since)
    checks = verify_crawlers([(hit.get("ip", ""), hit["engine"]) for hit in hits])
    for hit in hits:
        hit["verified"] = checks.get((hit.get("ip", ""), hit["engine"]), "")
    per_engine: dict[str, dict] = defaultdict(
        lambda: {"hits": 0, "pages": set(), "first": None, "last": None, "verified": 0, "fake": 0}
    )
    for hit in hits:
        entry = per_engine[hit["engine"]]
        if hit["verified"] == "fake":
            entry["fake"] += 1
            continue
        entry["verified"] += hit["verified"] == "verified"
        entry["hits"] += 1
        entry["pages"].add(hit.get("path") or "/")
        entry["first"] = entry["first"] or hit["when"]
        entry["last"] = hit["when"]
    summary = {
        engine: {
            "hits": data["hits"],
            "pages": sorted(data["pages"])[:20],
            "page_count": len(data["pages"]),
            "first": data["first"].astimezone(CHINA).strftime("%m-%d %H:%M"),
            "last": data["last"].astimezone(CHINA).strftime("%m-%d %H:%M"),
            "verified": data["verified"],
            "checkable": engine in VERIFY_DNS,
        }
        for engine, data in per_engine.items()
        if data["hits"]
    }
    fakes = {engine: data["fake"] for engine, data in per_engine.items() if data["fake"]}
    recent = []
    for hit in reversed(hits[-300:]):
        place = locate(hit.get("ip", ""))
        recent.append(
            {
                "time": hit["when"].astimezone(CHINA).strftime("%m-%d %H:%M"),
                "engine": hit["engine"],
                "label": ENGINES.get(hit["engine"], {}).get("label", hit["engine"]),
                "path": hit.get("path", "/"),
                "status": hit.get("status"),
                "ip": hit.get("ip", ""),
                "place": " ".join(x for x in (place["country_name"], place["province"], place["city"], place["isp"]) if x),
                "user_agent": hit.get("ua", "")[:300],
                "verified": hit["verified"] or ("unchecked" if hit["engine"] not in VERIFY_DNS else "pending"),
            }
        )
    return {"available": crawler_log_path().is_file(), "summary": summary, "fakes": fakes, "recent": recent}


def _cached(key: str, loader):
    now = time.monotonic()
    with _cache_lock:
        hit = _cache.get(key)
        if hit and now - hit[0] < CACHE_SECONDS:
            return hit[1]
    try:
        data = loader()
    except Exception as exc:  # network and API failures are shown, not raised
        data = {"error": str(exc)[:300]}
    with _cache_lock:
        _cache[key] = (now, data)
    return data


def _get_json(url: str, headers: dict | None = None, data: bytes | None = None, method: str = "GET") -> dict:
    request = urllib.request.Request(url, data=data, headers=headers or {}, method=method)
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            return json.loads(response.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", "replace")[:300]
        raise RuntimeError(f"HTTP {exc.code}: {body}") from exc


def _bing_date(value: str) -> str:
    match = re.search(r"\((-?\d+)", value or "")
    if not match:
        return ""
    return datetime.fromtimestamp(int(match.group(1)) / 1000, timezone.utc).astimezone(CHINA).date().isoformat()


def bing_report(api_key: str, site_url: str, days: int) -> dict:
    def load():
        base = "https://ssl.bing.com/webmaster/api.svc/json/{}?" + urllib.parse.urlencode({"apikey": api_key, "siteUrl": site_url})
        traffic = _get_json(base.format("GetRankAndTrafficStats")).get("d") or []
        queries = _get_json(base.format("GetQueryStats")).get("d") or []
        try:
            crawl = _get_json(base.format("GetCrawlStats")).get("d") or []
        except RuntimeError:
            crawl = []
        return {"traffic": traffic, "queries": queries, "crawl": crawl}

    raw = _cached(f"bing:{site_url}:{api_key[-6:]}", load)
    if "error" in raw:
        return {"configured": True, "error": raw["error"]}
    cutoff = (datetime.now(CHINA).date() - timedelta(days=days)).isoformat()
    daily = sorted(
        ({"date": _bing_date(r.get("Date", "")), "clicks": r.get("Clicks", 0), "impressions": r.get("Impressions", 0)} for r in raw["traffic"]),
        key=lambda r: r["date"],
    )
    daily = [r for r in daily if r["date"] >= cutoff]
    queries: dict[str, dict] = {}
    for row in raw["queries"]:
        if _bing_date(row.get("Date", "")) < cutoff:
            continue
        entry = queries.setdefault(row.get("Query", ""), {"query": row.get("Query", ""), "clicks": 0, "impressions": 0, "position": row.get("AvgImpressionPosition")})
        entry["clicks"] += row.get("Clicks", 0)
        entry["impressions"] += row.get("Impressions", 0)
    crawl = sorted(raw["crawl"], key=lambda r: _bing_date(r.get("Date", "")))
    latest_crawl = crawl[-1] if crawl else {}
    return {
        "configured": True,
        "clicks": sum(r["clicks"] for r in daily),
        "impressions": sum(r["impressions"] for r in daily),
        "daily": daily,
        "queries": sorted(queries.values(), key=lambda r: (r["clicks"], r["impressions"]), reverse=True)[:20],
        "indexed": latest_crawl.get("InIndex"),
        "crawled": latest_crawl.get("CrawledPages"),
    }


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _google_token(account: dict) -> str:
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import padding

    now = int(time.time())
    token_uri = account.get("token_uri") or "https://oauth2.googleapis.com/token"
    header = _b64url(json.dumps({"alg": "RS256", "typ": "JWT"}).encode())
    claims = _b64url(
        json.dumps(
            {
                "iss": account["client_email"],
                "scope": "https://www.googleapis.com/auth/webmasters.readonly",
                "aud": token_uri,
                "iat": now,
                "exp": now + 3600,
            }
        ).encode()
    )
    key = serialization.load_pem_private_key(account["private_key"].encode(), password=None)
    signature = key.sign(f"{header}.{claims}".encode(), padding.PKCS1v15(), hashes.SHA256())
    body = urllib.parse.urlencode(
        {"grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer", "assertion": f"{header}.{claims}.{_b64url(signature)}"}
    ).encode()
    result = _get_json(token_uri, {"Content-Type": "application/x-www-form-urlencoded"}, body, "POST")
    return result["access_token"]


def google_report(account_json: str, prop: str, days: int) -> dict:
    account = json.loads(account_json)

    def load():
        token = _google_token(account)
        end = datetime.now(CHINA).date()
        start = end - timedelta(days=days)
        url = f"https://searchconsole.googleapis.com/webmasters/v3/sites/{urllib.parse.quote(prop, safe='')}/searchAnalytics/query"
        headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}

        def query(dimensions, limit):
            body = json.dumps({"startDate": start.isoformat(), "endDate": end.isoformat(), "dimensions": dimensions, "rowLimit": limit}).encode()
            return _get_json(url, headers, body, "POST").get("rows") or []

        return {"daily": query(["date"], 400), "queries": query(["query"], 20), "pages": query(["page"], 10)}

    raw = _cached(f"google:{prop}:{account.get('client_email')}:{days}", load)
    if "error" in raw:
        return {"configured": True, "error": raw["error"], "account": account.get("client_email", "")}
    daily = [{"date": r["keys"][0], "clicks": r.get("clicks", 0), "impressions": r.get("impressions", 0)} for r in raw["daily"]]
    return {
        "configured": True,
        "account": account.get("client_email", ""),
        "clicks": sum(r["clicks"] for r in daily),
        "impressions": sum(r["impressions"] for r in daily),
        "daily": daily,
        "queries": [
            {"query": r["keys"][0], "clicks": r.get("clicks", 0), "impressions": r.get("impressions", 0), "position": round(r.get("position", 0), 1)}
            for r in raw["queries"]
        ],
        "pages": [{"page": r["keys"][0], "clicks": r.get("clicks", 0), "impressions": r.get("impressions", 0)} for r in raw["pages"]],
    }


def build_report(days: int) -> dict:
    days = min(max(int(days), 1), 90)
    values = analytics_settings.load()
    crawlers = crawler_report(days)
    engines = []
    for engine_id in list(FEATURED) + [e for e in ENGINES if e not in FEATURED]:
        meta = ENGINES[engine_id]
        crawl = crawlers["summary"].get(engine_id)
        if engine_id not in FEATURED and not crawl:
            continue
        item = {"id": engine_id, **meta, "crawl": crawl, "fake": crawlers["fakes"].get(engine_id, 0), "api": None}
        if engine_id == "bing":
            item["api"] = (
                bing_report(values["bing_api_key"], values["bing_site_url"], days)
                if values["bing_api_key"]
                else {"configured": False}
            )
        elif engine_id == "google":
            item["api"] = (
                google_report(values["google_service_account"], values["gsc_property"], days)
                if values["google_service_account"]
                else {"configured": False}
            )
        elif engine_id in {"baidu", "toutiao"}:
            item["api"] = {"configured": False, "unsupported": True}
        engines.append(item)
    return {
        "days": days,
        "crawler_log": crawlers["available"],
        "engines": engines,
        "recent_crawls": crawlers["recent"],
    }

from ..core.config import is_global_region as _is_global_region

if _is_global_region():
    from .search_engines_global import *  # noqa: F401, F403
