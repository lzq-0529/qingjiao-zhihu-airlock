"""Turn Umami stats and citation checks into domestic and overseas readings.

Two splits are kept apart on purpose. Visitors are split by where their IP
is (Umami country): mainland China is 国内, everything else is 海外. Sources
are split by whose engine sent them: 百度 is a domestic search engine even
when an overseas visitor uses it, ChatGPT is an overseas engine even when a
visitor in China uses it.

AI hosts come from the CC0 LLM-Referrer list. Search hosts start from Umami's
SEARCH_DOMAINS (MIT) with the answer engines removed. Citation coverage is
read from files written by analytics/geo/check.py; nothing here calls an
engine.
"""

from __future__ import annotations

import json
from pathlib import Path
from urllib.parse import urlparse

from . import analytics_settings
from ..core import config
from ..core.messages_en import to_english
from .umami_client import UmamiError


# Checked in this order: AI before search, because chat.baidu.com and
# edgeservices.bing.com sit under search domains.
CN_AI_HOSTS = (
    "agent.minimaxi.com",
    "chat.baidu.com",
    "chat.deepseek.com",
    "chat.sensetime.com",
    "chatglm.cn",
    "doubao.com",
    "ernie.baidu.com",
    "hunyuan.tencent.com",
    "kimi.ai",
    "kimi.com",
    "kimi.moonshot.cn",
    "metaso.cn",
    "n.cn",
    "qianwen.com",
    "tongyi.aliyun.com",
    "tongyi.com",
    "xinghuo.xfyun.cn",
    "ying.baichuan-ai.com",
    "yiyan.baidu.com",
    "yuanbao.tencent.com",
    "zhida.zhihu.com",
)

CN_SEARCH_HOSTS = (
    "baidu.com",
    "cn.bing.com",
    "sm.cn",
    "so.com",
    "so.toutiao.com",
    "sogou.com",
)

INTL_SEARCH_HOSTS = (
    "bing.com",
    "duckduckgo.com",
    "ecosia.org",
    "google.",
    "msn.com",
    "naver.com",
    "search.brave.com",
    "search.yahoo.com",
    "yandex.",
)

CN_SOCIAL_HOSTS = (
    "bilibili.com",
    "csdn.net",
    "douban.com",
    "douyin.com",
    "juejin.cn",
    "toutiao.com",
    "weibo.com",
    "weibo.cn",
    "weixin.qq.com",
    "xiaohongshu.com",
    "zhihu.com",
)

INTL_SOCIAL_HOSTS = (
    "facebook.com",
    "github.com",
    "instagram.com",
    "linkedin.com",
    "news.ycombinator.com",
    "reddit.com",
    "t.co",
    "twitter.com",
    "x.com",
    "youtube.com",
)

# utm_source values seen when an app drops the Referer header.
CN_AI_UTM = ("deepseek", "doubao", "kimi", "metaso", "qianwen", "qwen", "tongyi", "wenxin", "yiyan", "yuanbao")
INTL_AI_UTM = (
    "anthropic",
    "chatgpt",
    "chatgpt.com",
    "claude",
    "claude.ai",
    "copilot",
    "gemini",
    "grok",
    "meta.ai",
    "openai",
    "perplexity",
    "perplexity.ai",
    "phind",
    "you.com",
)

CHANNEL_LABELS = {
    "search_cn": "Search in China",
    "search_intl": "International search",
    "ai_cn": "Generative engines in China",
    "ai_intl": "International generative engines",
    "social_cn": "Social in China",
    "social_intl": "International social",
    "referral": "Other referrals",
    "internal": "Internal links",
    "direct": "Direct",
    "campaign": "UTM sources",
}

VISITOR_REGIONS = (
    ("cn", "Visitors in China", {"country": "CN"}),
    ("intl", "International visitors", {"country": "neq.CN"}),
)

CITATION_REGIONS = (
    ("intl", "International engines", "auto-geo: Perplexity, ChatGPT, Claude, Gemini, Grok"),
    ("cn", "Engines in China", "Official web search APIs: Qwen, Doubao, Baidu AI Search"),
)

HOW_TO_READ = [
    "Visitors are split by the country of their IP: mainland China counts as China; Hong Kong, Macao, Taiwan and every other country count as international. Visits Umami can't place are listed separately as “Unknown region” and aren't added to either side.",
    "Channels are split by who runs the engine, not by where the visitor is: Baidu, Sogou, 360, Shenma and Bing China count as search in China; Google, international Bing and others count as international search. Doubao, DeepSeek, Kimi, Qwen, Yuanbao, ERNIE and Metaso count as generative engines in China; ChatGPT, Perplexity, Claude and Gemini count as international. Visitors in China use international engines and overseas Chinese speakers use Baidu, so both splits are kept.",
    "In-app browsers such as WeChat, the Baidu app and Douyin often send no referrer, so those visits land in “Direct”. Direct traffic from China is usually high; it doesn't mean people typed the address.",
    "Search channels count clicks only. For indexing, impressions and rankings, use the webmaster tools: Baidu Search Resource Platform for China, Google Search Console and Bing Webmaster Tools elsewhere.",
    "Citation coverage isn't clicks: it asks each engine a fixed set of questions and checks whether the answers cite your domain. Questions for China are in Chinese and international ones in English, counted separately. Numbers for China come from the official APIs and may differ from the answers shown in the apps.",
    "Generative engines sometimes add only utm_source to the link and send no referrer. Those visits are in the UTM sources table, not the referrers table, so don't add the two tables together.",
]


def vendor_referrer_path() -> Path:
    from ..core.runtime_paths import app_root

    return app_root() / "analytics" / "vendor" / "llm-referrer.txt"


def load_ai_hosts(path: Path | None = None) -> frozenset[str]:
    source = path or vendor_referrer_path()
    hosts = set(CN_AI_HOSTS)
    if source.is_file():
        for line in source.read_text(encoding="utf-8").splitlines():
            text = line.strip().lower()
            if text and not text.startswith("#"):
                hosts.add(text.removeprefix("www."))
    return frozenset(hosts)


def host_of(value: str) -> str:
    text = (value or "").strip()
    if not text or text.startswith("/"):
        return ""
    if "://" not in text:
        text = "https://" + text
    host = urlparse(text).hostname or ""
    return host.lower().removeprefix("www.")


def host_matches(host: str, pattern: str) -> bool:
    host = host.lower().removeprefix("www.")
    pattern = pattern.lower()
    if not host or not pattern:
        return False
    if pattern.endswith("."):
        return host.startswith(pattern) or f".{pattern}" in f".{host}"
    return host == pattern or host.endswith("." + pattern)


def _any(host: str, patterns) -> bool:
    return any(host_matches(host, pattern) for pattern in patterns)


def classify_host(host: str, ai_hosts: frozenset[str]) -> str:
    if not host:
        return "direct"
    if _any(host, ai_hosts):
        return "ai_cn" if _any(host, CN_AI_HOSTS) else "ai_intl"
    if _any(host, CN_SEARCH_HOSTS):
        return "search_cn"
    if _any(host, INTL_SEARCH_HOSTS):
        return "search_intl"
    if _any(host, CN_SOCIAL_HOSTS):
        return "social_cn"
    if _any(host, INTL_SOCIAL_HOSTS):
        return "social_intl"
    return "referral"


def classify_referrer(value: str, ai_hosts: frozenset[str] | None = None) -> str:
    text = (value or "").strip()
    if text.startswith("/"):
        return "internal"
    hosts = ai_hosts if ai_hosts is not None else load_ai_hosts()
    return classify_host(host_of(text), hosts)


def classify_utm_source(value: str, ai_hosts: frozenset[str] | None = None) -> str:
    text = (value or "").strip().lower()
    if not text:
        return "direct"
    if text in CN_AI_UTM:
        return "ai_cn"
    if text in INTL_AI_UTM:
        return "ai_intl"
    hosts = ai_hosts if ai_hosts is not None else load_ai_hosts()
    channel = classify_host(host_of(text), hosts)
    return channel if channel.startswith("ai_") else "campaign"


def _rows(payload) -> list[dict]:
    if isinstance(payload, dict):
        payload = payload.get("data") or payload.get("items") or []
    rows = []
    for item in payload or []:
        if not isinstance(item, dict):
            continue
        name = item.get("x")
        if name is None:
            name = item.get("name") or ""
        try:
            count = int(item.get("y") if item.get("y") is not None else item.get("count") or 0)
        except (TypeError, ValueError):
            count = 0
        rows.append({"name": str(name), "count": count})
    return rows


def _number(stats: dict, key: str) -> int:
    value = stats.get(key)
    if isinstance(value, dict):
        value = value.get("value")
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def rollup(rows: list[dict], classify) -> list[dict]:
    totals: dict[str, int] = {}
    for row in rows:
        channel = classify(row["name"])
        totals[channel] = totals.get(channel, 0) + row["count"]
    return [
        {"id": key, "label": CHANNEL_LABELS[key], "visitors": totals[key]}
        for key in CHANNEL_LABELS
        if key in totals
    ]


def _labelled(row: dict, channel: str, empty: str) -> dict:
    return {
        "name": row["name"] or empty,
        "channel_id": channel,
        "channel": CHANNEL_LABELS[channel],
        "visitors": row["count"],
    }


def summarize_region(region_id: str, label: str, stats: dict, referrers, entries, utm_sources, events, ai_hosts) -> dict:
    referrer_rows = _rows(referrers)
    utm_rows = _rows(utm_sources)
    return {
        "id": region_id,
        "label": label,
        "pageviews": _number(stats, "pageviews"),
        "visitors": _number(stats, "visitors"),
        "visits": _number(stats, "visits"),
        "channels": rollup(referrer_rows, lambda name: classify_referrer(name, ai_hosts)),
        "referrers": [
            _labelled(row, classify_referrer(row["name"], ai_hosts), "(No referrer)")
            for row in referrer_rows[:30]
        ],
        "landing_pages": [{"path": row["name"] or "/", "visitors": row["count"]} for row in _rows(entries)[:12]],
        "utm_sources": [
            _labelled(row, classify_utm_source(row["name"], ai_hosts), "")
            for row in utm_rows[:20]
        ],
        "events": [{"name": row["name"], "count": row["count"]} for row in _rows(events)[:12]],
    }


def summarize_surface(surface_id: str, label: str, website_id: str, source, days: int, ai_hosts) -> dict:
    total = source.stats(website_id, days)
    regions = []
    for region_id, region_label, filters in VISITOR_REGIONS:
        regions.append(
            summarize_region(
                region_id,
                region_label,
                source.stats(website_id, days, filters),
                source.metrics(website_id, days, "referrer", filters),
                source.metrics(website_id, days, "entry", filters),
                source.metrics(website_id, days, "utmSource", filters),
                source.metrics(website_id, days, "event", filters),
                ai_hosts,
            )
        )
    located = sum(region["visitors"] for region in regions)
    return {
        "id": surface_id,
        "label": label,
        "pageviews": _number(total, "pageviews"),
        "visitors": _number(total, "visitors"),
        "unlocated_visitors": max(_number(total, "visitors") - located, 0),
        "regions": regions,
        "error": None,
    }


def load_citations(region: str, directory: Path | None = None) -> dict:
    folder = (directory or config.geo_checks_dir()) / region
    runs = []
    if folder.is_dir():
        for path in sorted(folder.glob("*.json")):
            runs.extend(_parse_check_file(path))
    latest: dict[str, dict] = {}
    for run in runs:
        latest[run["engine"]] = run
    return {
        "available": bool(latest),
        "engines": list(latest.values()),
        "history": [
            {"file": run["file"], "engine": run["engine"], "coverage_pct": run["coverage_pct"]}
            for run in runs[-24:]
        ],
    }


def _parse_check_file(path: Path) -> list[dict]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    if not isinstance(payload, dict):
        return []
    per_engine = payload.get("perEngine")
    if isinstance(per_engine, dict):
        reports = [(str(key), value) for key, value in per_engine.items() if isinstance(value, dict)]
    elif "summary" in payload and "results" in payload:
        reports = [(str(payload.get("engine") or ""), payload)]
    else:
        return []
    return [_parse_engine_report(path.name, engine, report) for engine, report in reports]


def _parse_engine_report(file_name: str, engine: str, report: dict) -> dict:
    summary = report.get("summary") or {}
    results = []
    for item in report.get("results") or []:
        if not isinstance(item, dict):
            continue
        results.append(
            {
                "query": str(item.get("query") or ""),
                "cited": bool(item.get("cited")),
                "retrieved": bool(item.get("retrieved", item.get("cited"))),
                "error": item.get("error") or None,
                "urls": [
                    str(citation.get("url") or "")
                    for citation in (item.get("citations") or [])
                    if isinstance(citation, dict) and citation.get("url")
                ][:5],
            }
        )
    total = summary.get("totalQueries")
    cited = summary.get("citedQueryCount")
    return {
        "file": file_name,
        "domain": str(report.get("domain") or ""),
        "engine": str(report.get("engine") or engine),
        "model": str(report.get("model") or ""),
        "coverage_pct": summary.get("coveragePct"),
        "cited": cited if cited is not None else sum(1 for item in results if item["cited"]),
        "total": total if total is not None else len(results),
        "results": results,
    }


def _surfaces():
    values = analytics_settings.load()
    rows = [
        ("site", "Global site", values["site_website_id"], True),
        ("site_cn", "China site", values["site_cn_website_id"], False),
        ("app", "Workspace", values["app_website_id"], True),
    ]
    return [row for row in rows if row[2] or row[3]]


def build_report(days: int, source=None, ai_hosts: frozenset[str] | None = None) -> dict:
    days = min(max(int(days), 1), 365)
    hosts = ai_hosts if ai_hosts is not None else load_ai_hosts()
    report = {
        "configured": source is not None,
        "days": days,
        "surfaces": [],
        "citations": [
            {"id": region, "label": label, "method": method, **load_citations(region)}
            for region, label, method in CITATION_REGIONS
        ],
        "how_to_read": HOW_TO_READ,
        "source_status": analytics_settings.status(),
    }
    for surface_id, label, website_id, _required in _surfaces():
        if source is None:
            report["surfaces"].append(_empty_surface(surface_id, label, "Umami isn't connected yet. Add its address on the “Data sources” page."))
            continue
        if not website_id:
            report["surfaces"].append(_empty_surface(surface_id, label, f"No website ID for {label} yet."))
            continue
        try:
            report["surfaces"].append(summarize_surface(surface_id, label, website_id, source, days, hosts))
        except UmamiError as exc:
            report["surfaces"].append(_empty_surface(surface_id, label, to_english(str(exc))))
        except Exception:
            report["surfaces"].append(_empty_surface(surface_id, label, "Umami request failed. Try again later."))
    return report


def _empty_surface(surface_id: str, label: str, error: str) -> dict:
    return {
        "id": surface_id,
        "label": label,
        "pageviews": None,
        "visitors": None,
        "unlocated_visitors": None,
        "regions": [],
        "error": error,
    }
