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
from ..core.messages_en import localize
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
    "search_cn": "国内搜索",
    "search_intl": "海外搜索",
    "ai_cn": "国内生成式引擎",
    "ai_intl": "海外生成式引擎",
    "social_cn": "国内社交",
    "social_intl": "海外社交",
    "referral": "其他外链",
    "internal": "站内跳转",
    "direct": "直接访问",
    "campaign": "活动参数",
}

VISITOR_REGIONS = (
    ("cn", "国内访客", {"country": "CN"}),
    ("intl", "海外访客", {"country": "neq.CN"}),
)

CITATION_REGIONS = (
    ("intl", "海外引擎", "auto-geo：Perplexity、ChatGPT、Claude、Gemini、Grok"),
    ("cn", "国内引擎", "官方联网接口：通义千问、豆包、百度 AI 搜索"),
)

HOW_TO_READ = [
    "国内和海外访客按 IP 所在国家分：中国大陆算国内，港澳台和其他国家算海外。Umami 认不出地区的访问单独记为「未识别地区」，不并进任何一边。",
    "来源渠道按引擎归属分，和访客在哪无关：百度、搜狗、360、神马、必应中国版算国内搜索，Google、必应国际版等算海外搜索；豆包、DeepSeek、Kimi、通义、元宝、文心、秘塔算国内生成式引擎，ChatGPT、Perplexity、Claude、Gemini 算海外。国内访客用海外引擎、海外华人用百度都会发生，所以两种划分都保留。",
    "微信、百度 App、抖音等内置浏览器常常不带来源，这些访问会落进「直接访问」。国内的直接访问通常偏高，不代表有人手动输入网址。",
    "搜索渠道只算点击。收录、展现和排名要看站长平台：国内看百度搜索资源平台，海外看 Google Search Console 和 Bing Webmaster。",
    "引用覆盖率不是点击，是用固定问题去问引擎，看回答有没有引用你的域名。国内问题用中文、海外问题用英文，两边分开算。国内的数来自官方接口，和 App 里看到的回答可能不同。",
    "生成式引擎有时只在网址上加 utm_source、不带来源，这种访问在活动参数表里，不在引荐来源表里。两张表不要相加。",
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
            _labelled(row, classify_referrer(row["name"], ai_hosts), "（无来源）")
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
        ("site", "海外官网", values["site_website_id"], True),
        ("site_cn", "国内官网", values["site_cn_website_id"], False),
        ("app", "工作台", values["app_website_id"], True),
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
            report["surfaces"].append(_empty_surface(surface_id, label, "还没接上 Umami，到「数据源」页填写地址"))
            continue
        if not website_id:
            report["surfaces"].append(_empty_surface(surface_id, label, f"还没填{label}的 website id"))
            continue
        try:
            report["surfaces"].append(summarize_surface(surface_id, label, website_id, source, days, hosts))
        except UmamiError as exc:
            report["surfaces"].append(_empty_surface(surface_id, label, localize(str(exc))))
        except Exception:
            report["surfaces"].append(_empty_surface(surface_id, label, localize("Umami 请求失败")))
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

from ..core.config import is_global_region as _is_global_region

if _is_global_region():
    from .visibility_global import *  # noqa: F401, F403
