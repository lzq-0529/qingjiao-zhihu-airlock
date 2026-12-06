"""First-party visit counting for the marketing site and the workbench.

Visitors are told apart the way Plausible does it without cookies: a hash
of a salt that changes every day, the visitor's IP and their User-Agent, so
the same person counts as a new visitor tomorrow. The raw IP and User-Agent
are also kept, with the city, carrier, browser and device derived from them,
so an admin can see who visited; they are blanked after detail_days().
Because the hash does not include the host name, one person looking at the
site and then opening the workbench on the same day hashes the same, which
is what joins the two into one funnel.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import threading
import time
from collections import Counter
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlparse

from sqlalchemy import DateTime, Integer, String, select, update
from sqlalchemy.orm import Mapped, Session, mapped_column

from ..core import config
from . import ip_reputation
from ..core.orm import AuditLog, Base, User
from .visibility import CHANNEL_LABELS, classify_referrer, load_ai_hosts
from .visitor_details import describe_agent, locate


CHINA = timezone(timedelta(hours=8))
SITES = {"site", "app"}
KINDS = {"view", "event"}
MAX_BODY = 2048
BOT_UA = re.compile(
    r"bot|spider|crawl|slurp|headless|lighthouse|preview|curl|wget|python-|httpclient|"
    r"facebookexternalhit|bytespider|monitor|uptime|scanner",
    re.IGNORECASE,
)
TRY_EVENT = "try-it"
# Sent once per page by the beacon on the first real scroll, tap, click or key press.
ENGAGED_EVENT = "engaged"
# Sent by the workbench when a file is uploaded. Guest accounts and their audit trail are
# deleted after a day, so this event is what still shows a guest really tried it.
UPLOAD_EVENT = "upload"
USE_ACTIONS = ("upload", "redact")
SIGNUP_ACTIONS = ("register", "register_from_guest")
GUEST_ROLE = "guest"

_salt_lock = threading.Lock()
_rate_lock = threading.Lock()
_rate: dict[str, tuple[float, int]] = {}
RATE_WINDOW = 60.0
RATE_LIMIT = 120


class SiteEvent(Base):
    __tablename__ = "site_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    day: Mapped[str] = mapped_column(String(10), index=True)
    visitor: Mapped[str] = mapped_column(String(16), index=True)
    site: Mapped[str] = mapped_column(String(8))
    kind: Mapped[str] = mapped_column(String(8))
    name: Mapped[str] = mapped_column(String(64), default="")
    path: Mapped[str] = mapped_column(String(300), default="")
    referrer_host: Mapped[str] = mapped_column(String(200), default="")
    page_host: Mapped[str] = mapped_column(String(200), default="")
    utm_source: Mapped[str] = mapped_column(String(100), default="")
    country: Mapped[str] = mapped_column(String(8), default="")
    user_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    ip: Mapped[str] = mapped_column(String(64), default="")
    user_agent: Mapped[str] = mapped_column(String(400), default="")
    browser: Mapped[str] = mapped_column(String(64), default="")
    os: Mapped[str] = mapped_column(String(64), default="")
    device: Mapped[str] = mapped_column(String(16), default="")
    device_model: Mapped[str] = mapped_column(String(64), default="")
    province: Mapped[str] = mapped_column(String(64), default="")
    city: Mapped[str] = mapped_column(String(64), default="")
    isp: Mapped[str] = mapped_column(String(64), default="")
    # "" = not looked up yet, "-" = looked up, nothing found. See ip_reputation.
    asn: Mapped[str] = mapped_column(String(16), default="")
    as_org: Mapped[str] = mapped_column(String(100), default="")
    ip_list: Mapped[str] = mapped_column(String(16), default="")
    registrant: Mapped[str] = mapped_column(String(120), default="")


# Added after the table first shipped; db._ensure_columns adds them to existing databases.
DETAIL_COLUMNS = (
    "ip", "user_agent", "browser", "os", "device", "device_model", "province", "city", "isp",
    "asn", "as_org", "ip_list", "registrant",
)


def detail_days() -> int:
    try:
        return max(int(os.environ.get("SZZZ_VISIT_DETAIL_DAYS", "90")), 1)
    except ValueError:
        return 90


def china_now() -> datetime:
    return datetime.now(CHINA)


def to_china(value: datetime) -> datetime:
    # SQLite hands timestamps back without a zone; they were written as UTC.
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(CHINA)


def _salt_for(day: str) -> str:
    path = config.data_dir() / "site_salt.json"
    with _salt_lock:
        try:
            stored = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            stored = {}
        if stored.get("day") == day and stored.get("salt"):
            return str(stored["salt"])
        salt = secrets.token_hex(16)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"day": day, "salt": salt}), encoding="utf-8")
        try:
            path.chmod(0o600)
        except OSError:
            pass
        return salt


def visitor_hash(day: str, ip: str, user_agent: str) -> str:
    digest = hashlib.sha256(f"{_salt_for(day)}|{ip}|{user_agent}".encode("utf-8"))
    return digest.hexdigest()[:16]


def client_ip(headers, fallback: str) -> str:
    for name in ("cf-connecting-ip", "x-real-ip"):
        value = str(headers.get(name) or "").strip()
        if value:
            return value
    forwarded = str(headers.get("x-forwarded-for") or "").split(",")[0].strip()
    return forwarded or fallback or ""


def is_bot(user_agent: str) -> bool:
    return not user_agent or bool(BOT_UA.search(user_agent))


def rate_limited(key: str, now: float | None = None) -> bool:
    now = time.monotonic() if now is None else now
    with _rate_lock:
        start, count = _rate.get(key, (now, 0))
        if now - start > RATE_WINDOW:
            start, count = now, 0
        count += 1
        _rate[key] = (start, count)
        if len(_rate) > 5000:
            for stale in [k for k, (s, _c) in _rate.items() if now - s > RATE_WINDOW]:
                _rate.pop(stale, None)
        return count > RATE_LIMIT


TRACKING_KEYS = (
    "utm_source",
    "utm_medium",
    "utm_campaign",
    "utm_content",
    "utm_term",
    "src",
    "from",
    "ref",
    "channel",
    "xhsshare",
    "xsec_source",
    "bd_vid",
    "msclkid",
    "gclid",
    "ttclid",
    "keyword",
    "wd",
    "q",
    "query",
    "_rk",
    "_rp",
)


def _host(value: str) -> str:
    text = (value or "").strip()
    if not text:
        return ""
    if "://" not in text:
        text = "https://" + text
    return (urlparse(text).hostname or "").lower().removeprefix("www.")[:200]


def _referrer_clues(raw_ref: str) -> tuple[str, str]:
    """Extract search keyword or article/question path from full document.referrer URL."""
    text = (raw_ref or "").strip()
    if not text or text.startswith("/"):
        return "", ""
    if "://" not in text:
        text = "https://" + text
    try:
        parsed = urlparse(text)
        q = parse_qs(parsed.query)
        kw = ""
        for k in ("wd", "word", "q", "query", "keyword", "search_query", "w"):
            if q.get(k) and q[k][0].strip():
                kw = q[k][0].strip()[:60]
                break
        rpath = (parsed.path or "").strip()
        if rpath in {"", "/", "/s", "/link", "/url", "/search"}:
            rpath = ""
        return kw, rpath[:100]
    except Exception:
        return "", ""


def _clean_path(value: str, raw_referrer: str = "") -> tuple[str, str]:
    parsed = urlparse(value or "/")
    query = parse_qs(parsed.query)
    kept = [f"{key}={query[key][0]}" for key in TRACKING_KEYS if query.get(key)]
    ref_kw, ref_path = _referrer_clues(raw_referrer)
    if ref_kw and "_rk" not in query:
        kept.append(f"_rk={ref_kw}")
    if ref_path and "_rp" not in query:
        kept.append(f"_rp={ref_path}")
    path = (parsed.path or "/")[:250]
    if kept:
        path = f"{path}?{'&'.join(kept)}"[:300]
    utm_source = (
        (query.get("utm_source") or query.get("src") or query.get("ref") or query.get("channel") or [""])[0]
    )[:100]
    return path, utm_source


def parse_payload(raw: bytes) -> dict | None:
    if not raw or len(raw) > MAX_BODY:
        return None
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
    if not isinstance(data, dict):
        return None
    site = str(data.get("s") or "")
    kind = str(data.get("t") or "")
    if site not in SITES or kind not in KINDS:
        return None
    name = str(data.get("n") or "")[:64] if kind == "event" else ""
    if kind == "event" and not re.fullmatch(r"[a-z0-9_-]{1,64}", name):
        return None
    raw_ref = str(data.get("r") or "")
    path, utm_source = _clean_path(str(data.get("p") or "/"), raw_ref)
    return {
        "site": site,
        "kind": kind,
        "name": name,
        "path": path,
        "referrer_host": _host(raw_ref),
        "page_host": _host(str(data.get("h") or "")),
        "utm_source": utm_source,
    }


def record_event(db: Session, payload: dict, *, ip: str, user_agent: str, country: str = "", user_id: str | None = None) -> SiteEvent | None:
    agent = describe_agent(user_agent)
    if agent["is_bot"]:
        return None
    place = locate(ip)
    facts = ip_reputation.network_facts(ip) or {}
    now = china_now()
    day = now.date().isoformat()
    vhash = visitor_hash(day, ip, user_agent)
    if payload.get("kind") == "view" and payload.get("page_host"):
        cutoff = now.astimezone(timezone.utc) - timedelta(seconds=10)
        recent = db.scalar(
            select(SiteEvent).where(
                SiteEvent.day == day,
                SiteEvent.visitor == vhash,
                SiteEvent.site == payload.get("site", ""),
                SiteEvent.kind == "view",
                SiteEvent.path == payload.get("path", ""),
                SiteEvent.created_at >= cutoff,
            )
        )
        if recent is not None:
            if not recent.referrer_host and payload.get("referrer_host"):
                recent.referrer_host = payload["referrer_host"]
                db.commit()
            return recent
    event = SiteEvent(
        created_at=now.astimezone(timezone.utc),
        day=day,
        visitor=vhash,
        country=(country or "").upper()[:8] if (country or "").upper() not in {"XX", "T1"} else "",
        user_id=user_id,
        ip=ip[:64],
        user_agent=user_agent[:400],
        browser=agent["browser"][:64],
        os=agent["os"][:64],
        device=agent["device"][:16],
        device_model=agent["device_model"][:64],
        province=place["province"][:64],
        city=place["city"][:64],
        isp=place["isp"][:64],
        asn=facts.get("asn", ""),
        as_org=facts.get("as_org", ""),
        ip_list=facts.get("ip_list", ""),
        **payload,
    )
    db.add(event)
    db.commit()
    return event


def _referrer_row(host: str, count: int, ai_hosts) -> dict:
    if not host:
        return {"name": "（直接访问或来源被隐藏）", "channel": CHANNEL_LABELS["direct"], "visitors": count}
    return {"name": host, "channel": CHANNEL_LABELS[classify_referrer("https://" + host, ai_hosts)], "visitors": count}


def _purge_old_details(db: Session, today: datetime) -> None:
    cutoff = (today.date() - timedelta(days=detail_days())).isoformat()
    db.execute(update(SiteEvent).where(SiteEvent.day < cutoff, SiteEvent.ip != "").values(ip="", user_agent=""))
    db.commit()


def _place(row: SiteEvent) -> str:
    parts = [row.province, row.city] if row.province or row.city else [row.country]
    return " ".join(p for p in parts if p) or "未知"


KIND_LABELS = {"human": "真人", "bot": "疑似机器", "admin": "管理员本人", "unknown": "早期记录（无明细）"}


def _network(ip: str) -> str:
    if ":" in (ip or ""):
        return ":".join(ip.split(":")[:4])
    return ip or ""


def _route_abroad(e) -> tuple[str, str] | None:
    """Foreign carrier and operating system. A VPN hands out a new address, often a new IPv6 /64,
    on every connection, so the admin's VPN visits are recognised by carrier and system instead."""
    if not e.asn or e.asn == "-" or e.country in {"", "CN"} or not e.os:
        return None
    return e.asn, e.os


def _engaged(events) -> bool:
    return any(e.kind == "event" and e.name in {ENGAGED_EVENT, TRY_EVENT, "contact"} for e in events)


def _is_account(user_id: str | None, users: dict) -> bool:
    """A real account. Guest accounts are started automatically for anyone, scripts included,
    and deleted a day later, so they say nothing about who the visitor is."""
    user = users.get(user_id) if user_id else None
    return bool(user) and user["role"] != GUEST_ROLE


# Chrome ships a major version about every four weeks; 140 came out on 2025-09-02.
CHROME_ANCHOR = (140, datetime(2025, 9, 2, tzinfo=timezone.utc))
STALE_VERSIONS = 13  # about a year behind


def _stale_browser(e) -> str:
    """Desktop Chrome or Edge a year or more out of date, seen from abroad (or >6 years old in CN).

    Desktop Chrome updates itself, so a years-old version usually means a scraper with a pinned
    User-Agent. In China, browsers such as 360 present themselves as Chrome 100+, so only ancient
    versions (< 85) are flagged domestically.
    """
    if e.device != "电脑":
        return ""
    match = re.fullmatch(r"(Chrome|Edge) (\d+)", e.browser or "")
    if not match:
        return ""
    ver = int(match.group(2))
    if e.country in {"", "CN"} and ver >= 85:
        return ""
    seen = e.created_at if e.created_at.tzinfo else e.created_at.replace(tzinfo=timezone.utc)
    current = CHROME_ANCHOR[0] + (seen - CHROME_ANCHOR[1]).days // 28
    behind = current - ver
    if behind < STALE_VERSIONS:
        return ""
    return f"浏览器是 {e.browser}，比当前版本落后约 {behind} 个版本（{behind * 28 // 365 or 1} 年左右没更新），常见于写死版本号的采集程序"


# Chat apps fetch a shared link to build its preview card. The fetch is a machine, but it means a
# person just shared the site in that app. Crawlers named "bot" are already dropped on arrival.
LINK_PREVIEWS = (("LarkUrl", "飞书"),)


def _link_preview(e) -> str:
    app = next((name for marker, name in LINK_PREVIEWS if marker in (e.user_agent or "")), "")
    return f"{app}生成链接预览时自动抓取的：说明刚有人在{app}里转发了官网链接" if app else ""


def _evidence(events) -> list[str]:
    reasons: list[str] = []
    for e in events:
        if not e.ip:
            continue
        found = ip_reputation.bot_reasons(e.isp, e.as_org, e.ip_list, e.registrant)
        extra = [r for r in (_stale_browser(e), _link_preview(e)) if r]
        for reason in found + extra:
            if reason not in reasons:
                reasons.append(reason)
    return reasons


def _overwhelming(events) -> bool:
    """A server network plus a years-old browser, or a known link-preview fetcher: a scripted
    scroll or click is easy to fake, so only signing in outweighs this."""
    return any(_link_preview(e) for e in events) or (
        any(_stale_browser(e) for e in events)
        and any(ip_reputation.bot_reasons(e.isp, e.as_org, e.ip_list, e.registrant) for e in events if e.ip)
    )


def _classify(groups: dict, users: dict) -> tuple[dict, dict, dict]:
    """Kind per visitor-day, the server evidence behind it, and a note when evidence was overruled.

    A server network alone does not make a bot: people use VPNs and proxies too. Signing in or a
    real scroll, tap or key press outweighs it, and the note says so.
    """
    admin_ids = {uid for uid, user in users.items() if user["role"] == "admin"}
    admin_events = [e for events in groups.values() for e in events if e.user_id in admin_ids]
    admin_networks = {_network(e.ip) for e in admin_events if e.ip}
    admin_routes = {route for route in map(_route_abroad, admin_events) if route}
    kinds, reasons, notes = {}, {}, {}
    for key, events in groups.items():
        evidence = _evidence(events)
        reasons[key] = evidence
        if (
            any(e.user_id in admin_ids for e in events)
            or any(e.ip and _network(e.ip) in admin_networks for e in events)
            or any(_route_abroad(e) in admin_routes for e in events if e.ip)
        ):
            kinds[key] = "admin"
        elif any((getattr(e, "province", None) or "").startswith("备案页探测") for e in events) and not any(e.ip for e in events):
            kinds[key] = "bot"
            reasons[key] = ["ICP 备案页期间仅发起单次裸 GET / 请求，未携带来源参数且未加载任何浏览器图标或脚本"]
        elif any((getattr(e, "province", None) or "").startswith("备案页访问") for e in events) and not any(e.ip for e in events):
            kinds[key] = "human"
            notes[key] = "ICP 备案页期间真实浏览器访问（携带知乎来源参数或加载了浏览器图标，当时静态日志未记录 IP）"
        elif not any(e.ip for e in events):
            kinds[key] = "unknown"
        elif evidence and any(_is_account(e.user_id, users) for e in events):
            kinds[key] = "human"
            notes[key] = "走的是机房或 VPN 网络，但登录了账号，按真人算"
        elif evidence and _engaged(events) and not _overwhelming(events):
            kinds[key] = "human"
            notes[key] = "走的是机房或 VPN 网络，但有真实的滚动或点击，按真人算"
        elif evidence:
            kinds[key] = "bot"
        else:
            kinds[key] = "human"
    return kinds, reasons, notes


def _needs_registrant(events, users: dict) -> bool:
    """Foreign addresses without other evidence go to RDAP: the registered network name often says
    what ip2region's carrier name does not (ADVIN-SERVERS-IPV6 under "Advin Services LLC")."""
    return not any(_is_account(e.user_id, users) for e in events) and any(
        e.ip and not e.registrant and e.country not in {"", "CN"} for e in events
    )


def _enrich(db: Session, groups: dict, users: dict, budget: float = 6.0) -> None:
    """Fill network facts on rows recorded before the data existed, and registry owners."""
    changed = False
    facts_by_ip: dict[str, dict | None] = {}
    for events in groups.values():
        for e in events:
            if e.ip and not e.asn:
                if e.ip not in facts_by_ip:
                    facts_by_ip[e.ip] = ip_reputation.network_facts(e.ip)
                facts = facts_by_ip[e.ip]
                if facts:
                    e.asn, e.as_org, e.ip_list = facts["asn"], facts["as_org"], facts["ip_list"]
                    changed = True
    admin_ids = {uid for uid, user in users.items() if user["role"] == "admin"}
    wanted = [
        e.ip
        for events in groups.values()
        if not _evidence(events) and not any(x.user_id in admin_ids for x in events) and _needs_registrant(events, users)
        for e in events
        if e.ip and not e.registrant
    ]
    if wanted:
        found = ip_reputation.registrants(wanted, budget=budget)
        for events in groups.values():
            for e in events:
                if e.ip in found and not e.registrant:
                    e.registrant = found[e.ip][:120]
                    changed = True
    if changed:
        db.commit()


def _network_label(row: SiteEvent) -> str:
    owner = row.registrant if row.registrant and row.registrant != "-" else ""
    route = " ".join(x for x in (row.asn if row.asn != "-" else "", row.as_org) if x)
    return " · ".join(x for x in (owner, route) if x)


_UTM_PLATFORM_NAMES = {
    "zhihu": "知乎",
    "wechat": "微信",
    "weixin": "微信",
    "wx": "微信",
    "mp": "微信公众号",
    "xhs": "小红书",
    "xiaohongshu": "小红书",
    "redbook": "小红书",
    "toutiao": "今日头条",
    "douyin": "抖音",
    "tiktok": "TikTok",
    "bilibili": "B站",
    "bili": "B站",
    "weibo": "微博",
    "baidu": "百度",
    "quark": "夸克",
    "sm": "神马搜索",
    "feishu": "飞书",
    "lark": "飞书",
    "dingtalk": "钉钉",
    "csdn": "CSDN",
    "juejin": "掘金",
    "github": "GitHub",
    "google": "Google",
    "bing": "必应 Bing",
    "chatgpt": "ChatGPT",
    "deepseek": "DeepSeek",
    "doubao": "豆包",
    "kimi": "Kimi",
    "yuanbao": "腾讯元宝",
    "qianwen": "通义千问",
    "tongyi": "通义千问",
    "metaso": "秘塔 AI 搜索",
    "perplexity": "Perplexity",
}

_UTM_MEDIUM_NAMES = {
    "answer": "回答引流",
    "article": "专栏文章引流",
    "post": "帖子/文章引流",
    "column": "专栏文章引流",
    "note": "图文笔记引流",
    "comment": "评论区引流",
    "video": "视频引流",
    "profile": "个人主页引流",
    "bio": "主页简介引流",
    "qrcode": "扫码访问",
    "share": "分享卡片",
    "cpc": "搜索推广",
    "seo": "自然搜索",
    "ai": "AI 引用回答",
}

_WX_FROM_NAMES = {
    "timeline": "微信 · 朋友圈分享",
    "groupmessage": "微信 · 群聊转发",
    "singlemessage": "微信 · 好友私聊",
    "mp": "微信 · 公众号文章",
}


def _normalize_browser_name(browser: str, user_agent: str) -> str:
    ua = (user_agent or "").lower()
    if "quarkpc" in ua:
        return "夸克 PC 浏览器"
    if "quark" in ua and ("mobile" in ua or "android" in ua or "iphone" in ua):
        return "夸克 App (手机端)"
    if "micromessenger" in ua:
        if "miniprogram" in ua:
            return "微信小程序"
        if "windows" in ua or "macintosh" in ua:
            return "微信电脑版内置浏览器"
        return "微信手机内置浏览器"
    if "zhihuhybrid" in ua or "osee2unified" in ua:
        return "知乎 App 内置浏览器"
    if "aweme" in ua or "bytedancewebview" in ua:
        return "抖音 App 内置浏览器"
    if "xhsdiscover" in ua or "小红书" in ua:
        return "小红书 App 内置浏览器"
    return browser or ""


def _collect_event_params(events) -> dict[str, str]:
    merged: dict[str, str] = {}
    for e in events:
        raw_path = getattr(e, "path", "") or ""
        if "?" in raw_path:
            for k, vals in parse_qs(raw_path.split("?", 1)[1]).items():
                if vals and vals[0] and k not in merged:
                    merged[k] = vals[0]
        utm_val = getattr(e, "utm_source", "") or ""
        if utm_val and "utm_source" not in merged:
            merged["utm_source"] = utm_val
    return merged


def _explicit_attribution(events, own_hosts: set[str]) -> dict | None:
    """Extract explicit attribution when the visit carries UTM/share params or an external Referer."""
    params = _collect_event_params(events)
    ext_ref = next(
        (
            e.referrer_host
            for e in events
            if getattr(e, "referrer_host", "")
            and e.referrer_host not in own_hosts
            and e.referrer_host != "127.0.0.1"
        ),
        "",
    )
    raw_src = (
        params.get("utm_source")
        or params.get("src")
        or params.get("ref")
        or params.get("channel")
        or ""
    ).strip()
    src_key = raw_src.lower()
    medium_key = (params.get("utm_medium") or "").strip().lower()
    campaign = (params.get("utm_campaign") or "").strip()
    content = (params.get("utm_content") or params.get("utm_term") or "").strip()
    wx_from = (params.get("from") or "").strip().lower()
    ref_kw = (
        params.get("_rk")
        or params.get("wd")
        or params.get("word")
        or params.get("keyword")
        or params.get("q")
        or params.get("query")
        or ""
    ).strip()
    ref_path = (params.get("_rp") or "").strip()

    if wx_from in _WX_FROM_NAMES:
        label = _WX_FROM_NAMES[wx_from]
        return {
            "label": label,
            "channel": "微信生态",
            "detail": f"通过{label}链接进入（携带微信分享参数 from={wx_from}）",
            "raw_ref": ext_ref or f"from={wx_from}",
        }

    if params.get("xhsshare") or params.get("xsec_source"):
        sec = params.get("xsec_source") or params.get("xhsshare") or ""
        return {
            "label": "小红书 · 笔记/分享卡片",
            "channel": "社交内容引流",
            "detail": f"通过小红书分享链接进入（携带小红书参数 {sec}）",
            "raw_ref": ext_ref or "xiaohongshu.com",
        }

    if src_key:
        plat = _UTM_PLATFORM_NAMES.get(src_key, raw_src)
        med = _UTM_MEDIUM_NAMES.get(medium_key, medium_key)
        parts = [plat]
        if med:
            parts.append(med)
        elif not ext_ref or src_key in ext_ref:
            parts.append("推广链接")
        if campaign:
            parts.append(f"[{campaign}]")
        if content:
            parts.append(f"({content})")
        label = " · ".join(parts)
        ch = "AI 搜索引用" if src_key in {"chatgpt", "deepseek", "doubao", "kimi", "yuanbao", "qianwen", "tongyi", "metaso", "perplexity"} else (
            "微信生态" if src_key in {"wechat", "weixin", "wx", "mp"} else "社交内容引流"
        )
        ev_bits = [f"utm_source={raw_src}"]
        if medium_key:
            ev_bits.append(f"utm_medium={medium_key}")
        if campaign:
            ev_bits.append(f"utm_campaign={campaign}")
        if content:
            ev_bits.append(f"内容={content}")
        if ext_ref:
            ev_bits.append(f"跳转域名={ext_ref}")
        if ref_path:
            ev_bits.append(f"来源路径={ref_path}")
        return {
            "label": label,
            "channel": ch,
            "detail": f"通过「{label}」点击进入（{'，'.join(ev_bits)}）",
            "raw_ref": ext_ref or raw_src,
        }

    if ext_ref:
        ref_lower = ext_ref.lower()
        if "baidu.com" in ref_lower:
            label = f"百度搜索 · 词「{ref_kw}」" if ref_kw else "百度搜索 · 自然排名结果"
            detail = f"从百度搜索 ({ext_ref}) 点击结果进入" + (f"，检索词：{ref_kw}" if ref_kw else "（HTTPS 加密隐藏了具体检索词）")
            return {"label": label, "channel": "国内搜索", "detail": detail, "raw_ref": ext_ref}
        if "google." in ref_lower:
            label = f"Google 搜索 · 词「{ref_kw}」" if ref_kw else "Google 搜索 · 自然排名结果"
            detail = f"从 Google 搜索 ({ext_ref}) 点击自然排名结果进入" + (f"，检索词：{ref_kw}" if ref_kw else "")
            return {"label": label, "channel": "海外搜索", "detail": detail, "raw_ref": ext_ref}
        if "bing.com" in ref_lower:
            label = f"必应 Bing 搜索 · 词「{ref_kw}」" if ref_kw else "必应 Bing 搜索 · 自然结果"
            return {"label": label, "channel": "搜索引擎", "detail": f"从必应搜索 ({ext_ref}) 点击结果进入", "raw_ref": ext_ref}
        if "yandex." in ref_lower:
            label = f"Yandex 搜索 · 词「{ref_kw}」" if ref_kw else "Yandex 搜索 · 自然结果"
            return {"label": label, "channel": "海外搜索", "detail": f"从 Yandex 搜索引擎 ({ext_ref}) 点击结果进入", "raw_ref": ext_ref}
        if "sm.cn" in ref_lower or "quark" in ref_lower:
            label = f"夸克/神马搜索 · 词「{ref_kw}」" if ref_kw else "夸克/神马搜索 · 自然排名"
            return {"label": label, "channel": "夸克/神马", "detail": f"从夸克/神马搜索 ({ext_ref}) 点击结果进入", "raw_ref": ext_ref}
        if "so.com" in ref_lower:
            return {"label": "360 搜索 · 自然排名结果", "channel": "国内搜索", "detail": f"从 360 搜索 ({ext_ref}) 点击进入", "raw_ref": ext_ref}
        if "sogou.com" in ref_lower:
            return {"label": "搜狗搜索 · 自然排名结果", "channel": "国内搜索", "detail": f"从搜狗搜索 ({ext_ref}) 点击进入", "raw_ref": ext_ref}
        if "zhida.zhihu.com" in ref_lower:
            return {"label": "知乎直达 · AI 搜索引用", "channel": "AI 搜索引用", "detail": "从知乎直达 AI 搜索回答引用链接点击进入", "raw_ref": ext_ref}
        if "zhihu.com" in ref_lower:
            label = f"知乎 · 外链跳转 ({ref_path})" if ref_path else "知乎 · 回答/文章外链跳转"
            return {"label": label, "channel": "社交内容引流", "detail": f"从知乎页面 ({ext_ref}{ref_path}) 点击外链进入", "raw_ref": ext_ref}
        if "xiaohongshu.com" in ref_lower or "xhslink.com" in ref_lower:
            return {"label": "小红书 · 网页外链跳转", "channel": "社交内容引流", "detail": f"从小红书 ({ext_ref}) 点击进入", "raw_ref": ext_ref}
        if "toutiao.com" in ref_lower:
            return {"label": "今日头条 · 网页文章外链", "channel": "社交内容引流", "detail": f"从今日头条 ({ext_ref}) 点击进入", "raw_ref": ext_ref}
        if "trycloudflare.com" in ref_lower:
            return {"label": "历史内测隧道链接", "channel": "内测链接", "detail": f"从早期 Cloudflare 临时测试隧道 ({ext_ref}) 访问", "raw_ref": ext_ref}
        for ai_domain, ai_label in (
            ("deepseek.com", "DeepSeek"),
            ("doubao.com", "豆包 AI"),
            ("kimi.", "Kimi AI"),
            ("moonshot.cn", "Kimi AI"),
            ("yuanbao.tencent.com", "腾讯元宝"),
            ("tongyi.", "通义千问"),
            ("qianwen.com", "通义千问"),
            ("metaso.cn", "秘塔 AI 搜索"),
            ("chatgpt.com", "ChatGPT"),
            ("openai.com", "ChatGPT"),
            ("perplexity.ai", "Perplexity"),
            ("claude.ai", "Claude"),
            ("gemini.google.com", "Gemini"),
        ):
            if ai_domain in ref_lower:
                return {
                    "label": f"{ai_label} · AI 回答引用点击",
                    "channel": "AI 搜索引用",
                    "detail": f"在大模型 {ai_label} ({ext_ref}) 的生成回答中点击引用链接进入",
                    "raw_ref": ext_ref,
                }
        return {
            "label": f"外部网站引荐 ({ext_ref})",
            "channel": "其他外链",
            "detail": f"从外部网站 {ext_ref}{ref_path} 点击链接进入",
            "raw_ref": ext_ref,
        }

    return None


def _first_touch_key(events) -> tuple[str, str] | None:
    """Return a conservative cross-day identity: exact address plus exact browser signature.

    IP alone is not a person: offices, carrier NAT and VPN exits put unrelated visitors behind the
    same address. Empty user agents are also unsuitable because old details are deliberately
    scrubbed after the retention window.
    """
    detailed = next((e for e in events if getattr(e, "ip", "") and getattr(e, "user_agent", "")), None)
    return (detailed.ip, detailed.user_agent) if detailed is not None else None


def _build_first_touch_map(all_rows, own_hosts: set[str]) -> dict[tuple[str, str], dict]:
    """Map an exact IP + browser signature to its earliest explicit acquisition source."""
    grouped: dict[tuple[str, str], list[SiteEvent]] = {}
    for row in all_rows:
        grouped.setdefault((row.day, row.visitor), []).append(row)
    first_touch: dict[tuple[str, str], dict] = {}
    for (day, _visitor), events in grouped.items():
        identity = _first_touch_key(events)
        if identity is None:
            continue
        if identity in first_touch:
            continue
        explicit = _explicit_attribution(events, own_hosts)
        if explicit and explicit["channel"] != "内测链接":
            first_touch[identity] = {"day": day, "ip": identity[0], **explicit}
    return first_touch


def _attribute_visitor(
    key: tuple[str, str],
    events: list[SiteEvent],
    own_hosts: set[str],
    first_touch_map: dict[tuple[str, str], dict],
    users: dict,
) -> dict[str, str]:
    day, _ = key
    first = events[0]
    entry = next((e for e in events if e.kind == "view"), first)
    detailed = next((e for e in events if getattr(e, "ip", "")), entry)
    ua = getattr(detailed, "user_agent", "") or ""
    ua_lower = ua.lower()
    browser_norm = _normalize_browser_name(getattr(detailed, "browser", "") or "", ua)
    ip = getattr(detailed, "ip", "") or ""
    entry_path = getattr(entry, "path", "") or "/"
    entry_clean = entry_path.split("?")[0] or "/"

    # 1. Explicit UTM / Share Params / External Referer today
    explicit = _explicit_attribution(events, own_hosts)
    if explicit:
        # Enrich with browser context if opened inside Quark PC / Zhihu App / WeChat
        if "夸克" in browser_norm and "夸克" not in explicit["label"]:
            explicit = {
                **explicit,
                "detail": f"{explicit['detail']}（在 {browser_norm} 中打开）",
            }
        return explicit

    # 2. Cross-Day First-Touch Attribution (same IP/network returning on a later day)
    identity = _first_touch_key(events)
    if identity is not None and identity in first_touch_map:
        ft = first_touch_map[identity]
        if ft["day"] < day:
            short_day = ft["day"][5:] if len(ft["day"]) >= 10 else ft["day"]
            return {
                "label": f"{ft['label']} · 老客复访 (首访 {short_day})",
                "channel": "首因留存复访",
                "detail": (
                    f"首因回溯命中：该访客 ({ip}) 首次于 {ft['day']} 通过「{ft['label']}」进入本站，"
                    f"本次使用 {browser_norm or '浏览器'} 从历史记录/书签再次回访"
                ),
                "raw_ref": ft.get("raw_ref", ""),
            }

    # 3. In-App WebView & Quark Browser Container Inference
    if "quarkpc" in ua_lower:
        return {
            "label": "夸克 PC 浏览器 · 搜索/网址进入",
            "channel": "夸克/神马",
            "detail": (
                f"使用电脑端 夸克 PC 浏览器 打开 {entry_clean}（夸克综合搜索框、夸克 AI 回答跳出外链默认启用 no-referrer 隐藏检索词，"
                "也可能为夸克书签/地址栏直达）"
            ),
            "raw_ref": "",
        }
    if "quark" in ua_lower or "夸克" in browser_norm:
        return {
            "label": "夸克 App · 手机搜索/AI推荐",
            "channel": "夸克/神马",
            "detail": (
                f"使用手机端 夸克 App 打开 {entry_clean}（夸克移动端搜索自然排名结果与夸克 AI 搜索推荐卡片跳出时默认剥离 Referer 检索词，"
                "属于夸克检索/推荐引流）"
            ),
            "raw_ref": "",
        }
    if "micromessenger" in ua_lower or "微信" in browser_norm:
        if "miniprogram" in ua_lower:
            return {
                "label": "微信小程序 · 内部跳转",
                "channel": "微信生态",
                "detail": f"从微信小程序内打开 {entry_clean}",
                "raw_ref": "",
            }
        if "windows" in ua_lower or "macintosh" in ua_lower:
            return {
                "label": "微信电脑版 · 聊天/群聊/公众号",
                "channel": "微信生态",
                "detail": f"在电脑端微信内点击好友私聊、微信群转发或公众号文章链接打开 {entry_clean}（微信内置浏览器默认剥离 Referer）",
                "raw_ref": "",
            }
        return {
            "label": "微信手机端 · 聊天/群聊/朋友圈/公众号",
            "channel": "微信生态",
            "detail": f"在手机微信内点击私聊、微信群、朋友圈或公众号推文链接打开 {entry_clean}（微信内置浏览器默认剥离 Referer）",
            "raw_ref": "",
        }
    if "wxwork" in ua_lower or "企业微信" in browser_norm:
        return {
            "label": "企业微信 · 消息/群聊点击",
            "channel": "微信生态",
            "detail": f"在企业微信内置浏览器中点击消息链接打开 {entry_clean}",
            "raw_ref": "",
        }
    if "zhihu" in ua_lower or "zhihuhybrid" in ua_lower or "osee2unified" in ua_lower or "知乎" in browser_norm:
        return {
            "label": "知乎 App · 回答/文章内点击",
            "channel": "社交内容引流",
            "detail": f"在手机知乎 App 内置浏览器（ZhihuHybrid）中点击回答、文章或评论区链接打开 {entry_clean}",
            "raw_ref": "",
        }
    if "aweme" in ua_lower or "bytedancewebview" in ua_lower or "抖音" in browser_norm:
        return {
            "label": "抖音 App · 视频/评论/私信链接",
            "channel": "社交内容引流",
            "detail": f"在抖音 App 内置浏览器（BytedanceWebview）中点击视频评论区、主页简介或私信链接打开 {entry_clean}",
            "raw_ref": "",
        }
    if "newsarticle" in ua_lower or "今日头条" in browser_norm:
        return {
            "label": "今日头条 App · 文章/评论链接",
            "channel": "社交内容引流",
            "detail": f"在今日头条 App 内置浏览器中点击文章或评论区链接打开 {entry_clean}",
            "raw_ref": "",
        }
    if "xhsdiscover" in ua_lower or "小红书" in browser_norm:
        return {
            "label": "小红书 App · 笔记/评论/私信链接",
            "channel": "社交内容引流",
            "detail": f"在小红书 App 内置浏览器中点击笔记、评论或私信链接打开 {entry_clean}",
            "raw_ref": "",
        }
    if "lark" in ua_lower or "feishu" in ua_lower or "飞书" in browser_norm:
        if "larkurl" in ua_lower:
            return {
                "label": "飞书 · 聊天链接预览抓取",
                "channel": "办公协作",
                "detail": "有人刚在飞书会话中发送了官网链接，飞书服务端自动抓取生成链接预览卡片",
                "raw_ref": "",
            }
        return {
            "label": "飞书 · 消息/云文档内点击",
            "channel": "办公协作",
            "detail": f"在飞书客户端内置浏览器中点击会话消息或云文档链接打开 {entry_clean}",
            "raw_ref": "",
        }
    if "dingtalk" in ua_lower or "钉钉" in browser_norm:
        return {
            "label": "钉钉 · 消息/工作台内点击",
            "channel": "办公协作",
            "detail": f"在钉钉内置浏览器中点击消息链接打开 {entry_clean}",
            "raw_ref": "",
        }
    if "baiduboxapp" in ua_lower or "百度 app" in browser_norm.lower():
        return {
            "label": "百度 App · 搜索结果/百家号",
            "channel": "国内搜索",
            "detail": f"在手机百度 App 内点击搜索结果或百家号文章打开 {entry_clean}",
            "raw_ref": "",
        }
    if "ucbrowser" in ua_lower or "uc 浏览器" in browser_norm.lower():
        return {
            "label": "UC 浏览器 · 神马搜索/信息流",
            "channel": "夸克/神马",
            "detail": f"在 UC 浏览器中通过神马搜索或信息流打开 {entry_clean}",
            "raw_ref": "",
        }
    for ai_marker, ai_name in (("doubao", "豆包 App"), ("yuanbao", "腾讯元宝 App"), ("kimi", "Kimi App"), ("deepseek", "DeepSeek App")):
        if ai_marker in ua_lower:
            return {
                "label": f"{ai_name} · AI 回答引用点击",
                "channel": "AI 搜索引用",
                "detail": f"在 {ai_name} 内置浏览器中点击 AI 回答引用的链接打开 {entry_clean}",
                "raw_ref": "",
            }

    # 4. Granular classification of standard browser visits without Referer
    prov = getattr(detailed, "province", "") or ""
    if prov.startswith("备案页访问"):
        return {
            "label": "备案维护期 · 浏览器真实访问",
            "channel": "网址直达/暗社交",
            "detail": "ICP 备案维护页期间通过浏览器访问首页",
            "raw_ref": "",
        }

    user_ids = [e.user_id for e in events if getattr(e, "user_id", None)]
    accounts = [uid for uid in user_ids if _is_account(uid, users)]
    account_name = users[accounts[-1]]["username"] if accounts else ""
    has_site_view = any(getattr(e, "site", "") == "site" and getattr(e, "kind", "") == "view" for e in events)
    has_internal_ref = any(getattr(e, "referrer_host", "") in own_hosts for e in events if getattr(e, "referrer_host", ""))

    if account_name or (getattr(entry, "site", "") == "app" and not has_site_view and not has_internal_ref):
        return {
            "label": "书签 / 历史记录直达工作台",
            "channel": "书签/老客回访",
            "detail": (
                f"使用 {browser_norm or '标准浏览器'} 跳过官网直接进入工作台 ({entry_clean})"
                + (f"，登录账号：{account_name}" if account_name else "")
                + "（属于浏览器收藏夹书签、地址栏历史自动补全或老用户回访）"
            ),
            "raw_ref": "",
        }

    if getattr(entry, "site", "") == "app" and has_internal_ref:
        return {
            "label": "官网站内点击进入工作台",
            "channel": "站内导流",
            "detail": f"从青椒官网点击「立即体验」进入工作台 ({entry_clean})",
            "raw_ref": "",
        }

    return {
        "label": "浏览器输入网址 / 暗社交复制链接",
        "channel": "网址直达/暗社交",
        "detail": (
            f"在 {browser_norm or '标准浏览器'} ({getattr(detailed, 'os', '') or getattr(detailed, 'device', '') or '未知系统'}) "
            f"中直接打开官网 {entry_clean}（常见于：在小红书/微信/群聊看到纯文本域名后复制粘贴到浏览器打开、点击本地书签或手动输入网址）"
        ),
        "raw_ref": "",
    }


def _journey_summary(events: list[SiteEvent]) -> str:
    """Build a human-readable chronological action trail and dwell time for a visitor session."""
    if not events:
        return ""
    steps: list[str] = []
    counts: list[int] = []
    for e in events:
        site = getattr(e, "site", "") or "site"
        kind = getattr(e, "kind", "") or "view"
        name = getattr(e, "name", "") or ""
        path = getattr(e, "path", "") or "/"
        clean_p = path.split("?")[0] or "/"
        if kind == "view":
            step = f"官网 {path}" if site == "site" else f"工作台 {clean_p}"
        elif name == ENGAGED_EVENT:
            step = "真实交互(滚动/点击)"
        elif name == TRY_EVENT:
            step = "点「立即体验」"
        elif name == UPLOAD_EVENT:
            step = "上传文件脱敏"
        elif name == "contact":
            step = "点「联系我们」"
        else:
            step = f"事件:{name}"
        if steps and steps[-1] == step:
            counts[-1] += 1
        else:
            steps.append(step)
            counts.append(1)

    formatted = [f"{s}(×{c})" if c > 1 else s for s, c in zip(steps[:12], counts[:12])]
    if len(steps) > 12:
        formatted.append(f"...共{len(events)}步")

    first_ts = getattr(events[0], "created_at", None)
    last_ts = getattr(events[-1], "created_at", None)
    dur_str = ""
    if first_ts and last_ts:
        secs = max(0, int((as_utc(last_ts) - as_utc(first_ts)).total_seconds()))
        if secs >= 3600:
            dur_str = f"（跨度 {secs // 3600}小时{(secs % 3600) // 60}分）"
        elif secs >= 60:
            dur_str = f"（停留 {secs // 60}分{secs % 60}秒）"
        elif secs > 0:
            dur_str = f"（停留 {secs}秒）"
    return " → ".join(formatted) + dur_str


def as_utc(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


_BROWSER_CATALOG = (
    ("夸克 App (手机端)", "AI / 搜索 App 容器"),
    ("夸克 PC 浏览器", "AI / 搜索桌面浏览器"),
    ("微信手机内置浏览器", "社交通讯容器"),
    ("微信电脑版内置浏览器", "社交通讯容器"),
    ("微信小程序", "社交通讯容器"),
    ("企业微信内置浏览器", "办公协作容器"),
    ("飞书内置浏览器", "办公协作容器"),
    ("钉钉内置浏览器", "办公协作容器"),
    ("知乎 App 内置浏览器", "内容社区容器"),
    ("小红书 App 内置浏览器", "内容社区容器"),
    ("抖音 App 内置浏览器", "内容社区容器"),
    ("今日头条内置浏览器", "内容社区容器"),
    ("B站内置浏览器", "内容社区容器"),
    ("百度 App 内置浏览器", "AI / 搜索 App 容器"),
    ("UC 浏览器内置浏览器", "AI / 搜索 App 容器"),
    ("QQ 浏览器", "移动/桌面浏览器"),
    ("豆包内置浏览器", "AI 大模型客户端"),
    ("元宝内置浏览器", "AI 大模型客户端"),
    ("Kimi内置浏览器", "AI 大模型客户端"),
    ("DeepSeek内置浏览器", "AI 大模型客户端"),
    ("Chrome", "桌面标准浏览器"),
    ("Mobile Safari", "移动标准浏览器 (iOS)"),
    ("Safari", "桌面标准浏览器 (macOS)"),
    ("Edge", "桌面标准浏览器"),
    ("Chrome Mobile", "移动标准浏览器"),
    ("Firefox", "桌面标准浏览器"),
    ("MiuiBrowser", "手机厂商浏览器 (小米)"),
    ("HuaweiBrowser", "手机厂商浏览器 (华为)"),
    ("Yandex Browser", "海外特色浏览器"),
    ("Ecosia", "海外特色浏览器"),
)


def _canonical_browser_family(browser: str, user_agent: str) -> tuple[str, str]:
    norm = _normalize_browser_name(browser, user_agent)
    low = norm.lower()
    ua_low = (user_agent or "").lower()
    if "夸克 pc" in low or "quarkpc" in ua_low:
        return "夸克 PC 浏览器", "AI / 搜索桌面浏览器"
    if "夸克" in low or "quark" in ua_low:
        return "夸克 App (手机端)", "AI / 搜索 App 容器"
    if "微信小程序" in low or "miniprogram" in ua_low:
        return "微信小程序", "社交通讯容器"
    if "微信电脑版" in low:
        return "微信电脑版内置浏览器", "社交通讯容器"
    if "微信" in low or "micromessenger" in ua_low:
        return "微信手机内置浏览器", "社交通讯容器"
    if "企业微信" in low or "wxwork" in ua_low:
        return "企业微信内置浏览器", "办公协作容器"
    if "飞书" in low or "feishu" in ua_low or "lark" in ua_low:
        return "飞书内置浏览器", "办公协作容器"
    if "钉钉" in low or "dingtalk" in ua_low:
        return "钉钉内置浏览器", "办公协作容器"
    if "知乎" in low or "zhihu" in ua_low:
        return "知乎 App 内置浏览器", "内容社区容器"
    if "小红书" in low or "xhsdiscover" in ua_low:
        return "小红书 App 内置浏览器", "内容社区容器"
    if "抖音" in low or "aweme" in ua_low or "bytedancewebview" in ua_low:
        return "抖音 App 内置浏览器", "内容社区容器"
    if "今日头条" in low or "newsarticle" in ua_low:
        return "今日头条内置浏览器", "内容社区容器"
    if "b站" in low or "biliapp" in ua_low:
        return "B站内置浏览器", "内容社区容器"
    if "百度" in low or "baiduboxapp" in ua_low:
        return "百度 App 内置浏览器", "AI / 搜索 App 容器"
    if "uc" in low or "ucbrowser" in ua_low:
        return "UC 浏览器", "AI / 搜索 App 容器"
    if "qq" in low:
        return "QQ 浏览器", "移动/桌面浏览器"
    if "豆包" in low or "doubao" in ua_low:
        return "豆包 App 客户端", "AI 大模型客户端"
    if "元宝" in low or "yuanbao" in ua_low:
        return "腾讯元宝 App 客户端", "AI 大模型客户端"
    if "kimi" in low or "kimi" in ua_low:
        return "Kimi App 客户端", "AI 大模型客户端"
    if "deepseek" in low or "deepseek" in ua_low:
        return "DeepSeek App 客户端", "AI 大模型客户端"
    if "mobile safari" in low:
        return "Mobile Safari (iPhone/iPad)", "移动标准浏览器 (iOS)"
    if "safari" in low and "chrome" not in low:
        return "Safari (Mac)", "桌面标准浏览器 (macOS)"
    if "chrome mobile" in low:
        return "Chrome Mobile (手机端)", "移动标准浏览器"
    if "chrome" in low:
        return "Chrome (桌面端)", "桌面标准浏览器"
    if "edge" in low:
        return "Microsoft Edge", "桌面标准浏览器"
    if "firefox" in low:
        return "Firefox", "桌面标准浏览器"
    if "miui" in low or "xiaomi" in ua_low:
        return "小米浏览器 (MiuiBrowser)", "手机厂商浏览器"
    if "huawei" in low or "harmony" in ua_low:
        return "华为浏览器", "手机厂商浏览器"
    if "yandex" in low:
        return "Yandex Browser", "海外特色浏览器"
    if "ecosia" in low:
        return "Ecosia Browser", "海外特色浏览器"
    if norm:
        return norm, "其他浏览器"
    return "未知浏览器 / 备案期访问", "未记录 UA"


def _matched_engines_for_visitor(v: dict) -> set[str]:
    ref = (v.get("referrer") or "").lower()
    raw_ref = (v.get("raw_referrer") or "").lower()
    br = (v.get("browser") or "").lower()
    ua = (v.get("user_agent") or "").lower()
    matched: set[str] = set()
    if "知乎" in ref or "zhihu" in raw_ref or "知乎" in br:
        matched.add("zhihu")
    if "微信" in ref or "wechat" in raw_ref or "weixin" in raw_ref or "微信" in br:
        matched.add("wechat")
    if "小红书" in ref or "xiaohongshu" in raw_ref or "xhs" in raw_ref or "小红书" in br:
        matched.add("xiaohongshu")
    if "夸克" in ref or "神马" in ref or "sm.cn" in raw_ref or "夸克" in br or "quark" in ua:
        matched.add("shenma")
        if "ai" in ref or "夸克 app" in ref:
            matched.add("qwen")
    if "百度" in ref or "baidu" in raw_ref or "百度" in br:
        matched.add("baidu")
    if "头条" in ref or "抖音" in ref or "toutiao" in raw_ref or "douyin" in raw_ref or "抖音" in br or "头条" in br:
        matched.add("toutiao")
    if "搜狗" in ref or "sogou" in raw_ref:
        matched.add("sogou")
    if "360" in ref or "so.com" in raw_ref:
        matched.add("so360")
    if "花瓣" in ref or "petal" in raw_ref:
        matched.add("petal")
    if "google" in ref or "google." in raw_ref:
        matched.add("google")
    if "必应" in ref or "bing" in ref or "bing.com" in raw_ref:
        matched.add("bing")
    if "yandex" in ref or "yandex" in raw_ref:
        matched.add("yandex")
    if "duckduckgo" in ref or "duckduckgo" in raw_ref:
        matched.add("duckduckgo")
    if "brave" in ref or "brave.com" in raw_ref:
        matched.add("brave")
    if "deepseek" in ref or "deepseek" in raw_ref or "deepseek" in br:
        matched.add("deepseek")
    if "豆包" in ref or "doubao" in raw_ref or "豆包" in br:
        matched.add("doubao")
    if "kimi" in ref or "moonshot" in raw_ref or "kimi" in br:
        matched.add("kimi")
    if "千问" in ref or "tongyi" in raw_ref or "qianwen" in raw_ref:
        matched.add("qwen")
    if "元宝" in ref or "yuanbao" in raw_ref or "hunyuan" in raw_ref:
        matched.add("yuanbao")
    if "秘塔" in ref or "metaso" in raw_ref:
        matched.add("metaso")
    if "文心" in ref or "yiyan" in raw_ref:
        matched.add("yiyan")
    if "清言" in ref or "chatglm" in raw_ref:
        matched.add("chatglm")
    if "chatgpt" in ref or "openai" in raw_ref or "chatgpt" in raw_ref:
        matched.add("openai")
    if "perplexity" in ref or "perplexity" in raw_ref:
        matched.add("perplexity")
    if "claude" in ref or "claude" in raw_ref:
        matched.add("anthropic")
    if "grok" in ref or "grok" in raw_ref:
        matched.add("grok")
    if "gemini" in ref or "gemini" in raw_ref:
        matched.add("gemini")
    if "copilot" in ref or "copilot" in raw_ref:
        matched.add("copilot")
    return matched


def _build_conversions_and_browsers(scoped_visitors: list[dict]) -> tuple[dict[str, dict], list[dict]]:
    engine_conv: dict[str, dict] = {}
    browser_map: dict[str, dict] = {}
    for b_name, b_cat in _BROWSER_CATALOG:
        # Pre-seed key ecosystems so the operator sees full coverage
        fam, cat = _canonical_browser_family(b_name, "")
        browser_map.setdefault(
            fam,
            {
                "name": fam,
                "category": cat or b_cat,
                "visitors": 0,
                "site_views": 0,
                "app_views": 0,
                "engaged": 0,
                "tried": 0,
                "arrived": 0,
                "used": 0,
                "signed_in": 0,
                "_sources": Counter(),
            },
        )

    for v in scoped_visitors:
        sv = int(v.get("site_views") or 0)
        av = int(v.get("app_views") or 0)
        eng = 1 if v.get("engaged") else 0
        tr = 1 if v.get("tried") else 0
        ar = 1 if v.get("arrived") else 0
        us = 1 if v.get("used") else 0
        si = 1 if v.get("account") else 0
        src_lbl = v.get("referrer") or "直接访问"

        for eid in _matched_engines_for_visitor(v):
            st = engine_conv.setdefault(
                eid,
                {"visitors": 0, "views": 0, "engaged": 0, "tried": 0, "arrived": 0, "used": 0, "signed_in": 0},
            )
            st["visitors"] += 1
            st["views"] += sv + av
            st["engaged"] += eng
            st["tried"] += tr
            st["arrived"] += ar
            st["used"] += us
            st["signed_in"] += si

        fam, cat = _canonical_browser_family(v.get("browser") or "", v.get("user_agent") or "")
        bst = browser_map.setdefault(
            fam,
            {
                "name": fam,
                "category": cat,
                "visitors": 0,
                "site_views": 0,
                "app_views": 0,
                "engaged": 0,
                "tried": 0,
                "arrived": 0,
                "used": 0,
                "signed_in": 0,
                "_sources": Counter(),
            },
        )
        bst["visitors"] += 1
        bst["site_views"] += sv
        bst["app_views"] += av
        bst["engaged"] += eng
        bst["tried"] += tr
        bst["arrived"] += ar
        bst["used"] += us
        bst["signed_in"] += si
        bst["_sources"][src_lbl] += 1

    browser_list = []
    for bst in browser_map.values():
        srcs = bst.pop("_sources")
        bst["top_sources"] = [f"{name} ({cnt})" for name, cnt in srcs.most_common(3)]
        browser_list.append(bst)
    browser_list.sort(key=lambda x: (x["visitors"], x["used"], x["arrived"], x["site_views"] + x["app_views"]), reverse=True)
    return engine_conv, browser_list


def _visitor_rows(rows, tried, arrived, used, users, kinds, own_hosts, reasons=None, notes=None, first_touch_map=None) -> list[dict]:
    reasons = reasons or {}
    notes = notes or {}
    first_touch_map = first_touch_map or {}
    grouped: dict[tuple[str, str], list[SiteEvent]] = {}
    for row in rows:
        grouped.setdefault((row.day, row.visitor), []).append(row)
    visitors = []
    for key, events in grouped.items():
        first, last = events[0], events[-1]
        entry = next((e for e in events if e.kind == "view"), first)
        detailed = next((e for e in events if e.ip), entry)
        user_ids = [e.user_id for e in events if e.user_id]
        accounts = [uid for uid in user_ids if _is_account(uid, users)]
        account = users[accounts[-1]] if accounts else None
        attr = _attribute_visitor(key, events, own_hosts, first_touch_map, users)
        journey = _journey_summary(events)
        browser_norm = _normalize_browser_name(detailed.browser, detailed.user_agent)
        base_note = notes.get(key, "")
        note_parts = [p for p in (base_note, f"【来源依据】{attr['detail']}", f"【访问轨迹】{journey}" if journey else "") if p]
        visitors.append(
            {
                "first": to_china(first.created_at).strftime("%m-%d %H:%M"),
                "last": to_china(last.created_at).strftime("%H:%M"),
                "sort": last.created_at.isoformat(),
                "place": _place(detailed),
                "country": detailed.country,
                "isp": detailed.isp,
                "network": _network_label(detailed),
                "ip_list": detailed.ip_list,
                "ip": detailed.ip,
                "device": detailed.device,
                "device_model": detailed.device_model,
                "os": detailed.os,
                "browser": browser_norm or detailed.browser,
                "user_agent": detailed.user_agent,
                "referrer": attr["label"],
                "raw_referrer": attr["raw_ref"],
                "source_channel": attr["channel"],
                "source_detail": attr["detail"],
                "landing_path": entry.path or "/",
                "journey": journey,
                "site_views": sum(1 for e in events if e.site == "site" and e.kind == "view"),
                "app_views": sum(1 for e in events if e.site == "app" and e.kind == "view"),
                "account": account["username"] if account else "",
                "guest": bool(user_ids) and not accounts,
                "kind": kinds.get(key, "human"),
                "kind_label": KIND_LABELS[kinds.get(key, "human")],
                "is_admin": kinds.get(key) == "admin",
                "reasons": reasons.get(key, []) if kinds.get(key) == "bot" else [],
                "note": " ｜ ".join(note_parts),
                "engaged": _engaged(events),
                "tried": key in tried,
                "arrived": key in arrived,
                "used": key in used,
            }
        )
    visitors.sort(key=lambda item: item["sort"], reverse=True)
    for item in visitors:
        item.pop("sort")
    return visitors


def build_report(db: Session, days: int, today: datetime | None = None, scope: str = "human") -> dict:
    days = min(max(int(days), 1), 365)
    now = today or china_now()
    _purge_old_details(db, now)
    today_date = now.date()
    first_day = today_date - timedelta(days=days - 1)
    start = first_day.isoformat()
    all_rows = db.scalars(select(SiteEvent).where(SiteEvent.day >= start).order_by(SiteEvent.created_at)).all()
    ai_hosts = load_ai_hosts()
    users = {u.id: {"username": u.username, "role": u.role} for u in db.scalars(select(User)).all()}
    groups: dict[tuple[str, str], list[SiteEvent]] = {}
    for row in all_rows:
        groups.setdefault((row.day, row.visitor), []).append(row)
    _enrich(db, groups, users)
    kinds, reasons, notes = _classify(groups, users)
    rows = all_rows if scope == "all" else [row for row in all_rows if kinds[(row.day, row.visitor)] == "human"]

    site_views = [row for row in rows if row.site == "site" and row.kind == "view"]
    site_visitors = {(row.day, row.visitor) for row in site_views}
    tried = {(row.day, row.visitor) for row in rows if row.site == "site" and row.kind == "event" and row.name == TRY_EVENT}
    contacted = {(row.day, row.visitor) for row in rows if row.site == "site" and row.kind == "event" and row.name == "contact"}
    app_views = [row for row in rows if row.site == "app" and row.kind == "view"]
    app_visitors = {(row.day, row.visitor) for row in app_views}
    arrived = {
        (row.day, row.visitor)
        for row in app_views
        if (row.day, row.visitor) in site_visitors or row.path == "/r" or row.path.startswith("/r?")
    }
    signed_in = {
        (row.day, row.visitor)
        for row in rows
        if row.site == "app" and (row.day, row.visitor) in arrived and _is_account(row.user_id, users)
    }

    start_dt = datetime.combine(first_day, datetime.min.time(), CHINA).astimezone(timezone.utc)
    if db.get_bind().dialect.name == "sqlite":
        start_dt = start_dt.replace(tzinfo=None)
    audit = db.execute(
        select(AuditLog.user_id, AuditLog.action).where(AuditLog.created_at >= start_dt)
    ).all()
    used_users = {user for user, action in audit if user and action in USE_ACTIONS}
    # Accounts seen only on the admin's own visits are the admin testing, not sign-ups.
    admin_seen = {e.user_id for key, events in groups.items() if kinds[key] == "admin" for e in events if e.user_id}
    other_seen = {e.user_id for key, events in groups.items() if kinds[key] != "admin" for e in events if e.user_id}
    signups = sum(
        1 for user, action in audit if action in SIGNUP_ACTIONS and not (user in admin_seen and user not in other_seen)
    )
    # Guest accounts are started by anything that runs the page, scripts included, so only the
    # ones seen on visits in scope count.
    guests = {row.user_id for row in rows if row.site == "app" and row.user_id and not _is_account(row.user_id, users)}
    used = {
        (row.day, row.visitor)
        for row in all_rows
        if row.site == "app"
        and ((row.kind == "event" and row.name == UPLOAD_EVENT) or (row.user_id and row.user_id in used_users))
    }
    used_arrived = used & arrived

    series = []
    for offset in range(days):
        day = (first_day + timedelta(days=offset)).isoformat()
        series.append(
            {
                "day": day,
                "views": sum(1 for row in site_views if row.day == day),
                "visitors": len({v for d, v in site_visitors if d == day}),
                "tried": len({v for d, v in tried if d == day}),
                "arrived": len({v for d, v in arrived if d == day}),
            }
        )

    first_seen: dict[tuple[str, str], SiteEvent] = {}
    for row in site_views:
        first_seen.setdefault((row.day, row.visitor), row)
    history_rows = db.scalars(select(SiteEvent).order_by(SiteEvent.created_at)).all()
    own_hosts = {row.page_host for row in history_rows if row.page_host} | {
        "qingjiaolab.com",
        "app.qingjiaolab.com",
        "global.qingjiaolab.com",
        "app-global.qingjiaolab.com",
    }
    first_touch_map = _build_first_touch_map(history_rows, own_hosts)
    referrers = Counter(
        "" if row.referrer_host in own_hosts else row.referrer_host for row in first_seen.values()
    )
    places = Counter(_place(row) for row in first_seen.values())
    devices = Counter(
        " · ".join(x for x in (row.device, row.os, _normalize_browser_name(row.browser, row.user_agent)) if x) or "未知"
        for row in first_seen.values()
    )
    utm = Counter(row.utm_source for row in first_seen.values() if row.utm_source)
    landings = Counter((row.path or "/").split("?")[0] for row in first_seen.values())
    visitors = _visitor_rows(all_rows, tried, arrived, used, users, kinds, own_hosts, reasons, notes, first_touch_map)
    scoped_visitors = visitors if scope == "all" else [v for v in visitors if v.get("kind") == "human"]
    source_counts: Counter = Counter()
    source_channels: dict[str, str] = {}
    for v in scoped_visitors:
        src_name = v.get("referrer") or "浏览器输入网址 / 暗社交复制链接"
        source_counts[src_name] += 1
        if src_name not in source_channels:
            source_channels[src_name] = v.get("source_channel") or "直接访问"
    source_breakdown = [
        {"name": name, "channel": source_channels.get(name, "直接访问"), "visitors": count}
        for name, count in source_counts.most_common(20)
    ]
    engine_conversions, browser_ecosystems = _build_conversions_and_browsers(scoped_visitors)

    oldest = db.scalar(select(SiteEvent.created_at).order_by(SiteEvent.created_at).limit(1))
    engaged_since = db.scalar(
        select(SiteEvent.created_at).where(SiteEvent.name == ENGAGED_EVENT).order_by(SiteEvent.created_at).limit(1)
    )
    funnel = [
        {"id": "site_visitors", "label": "浏览官网", "count": len(site_visitors)},
        {"id": "tried", "label": "点「立即体验」", "count": len(tried)},
        {"id": "arrived", "label": "打开了工作台", "count": len(arrived)},
        {"id": "used", "label": "上传过文件（含免注册试用）", "count": len(used_arrived)},
        {"id": "signed_in", "label": "注册或登录了账号", "count": len(signed_in)},
    ]
    return {
        "days": days,
        "since": to_china(oldest).strftime("%Y-%m-%d %H:%M") if oldest else None,
        "detail_days": detail_days(),
        "scope": scope,
        "kinds": {kind: sum(1 for k in kinds.values() if k == kind) for kind in KIND_LABELS},
        "kind_labels": KIND_LABELS,
        "engaged_humans": sum(1 for key, kind in kinds.items() if kind == "human" and _engaged(groups[key])),
        "engaged_since": to_china(engaged_since).strftime("%Y-%m-%d %H:%M") if engaged_since else None,
        "site": {
            "views": len(site_views),
            "visitors": len(site_visitors),
            "tried": len(tried),
            "contacted": len(contacted),
            "series": series,
            "referrers": [_referrer_row(host, count, ai_hosts) for host, count in referrers.most_common(15)],
            "source_breakdown": source_breakdown,
            "engine_conversions": engine_conversions,
            "browser_ecosystems": browser_ecosystems,
            "countries": [{"name": name, "visitors": count} for name, count in places.most_common(10)],
            "devices": [{"name": name, "visitors": count} for name, count in devices.most_common(10)],
            "utm_sources": [{"name": name, "visitors": count} for name, count in utm.most_common(10)],
            "landings": [{"name": name, "visitors": count} for name, count in landings.most_common(10)],
        },
        "visitors": visitors[:500],
        "app": {
            "visitors": len(app_visitors),
            "views": len(app_views),
            "signups": signups,
            "guests": len(guests),
            "active_users": sum(1 for user in used_users if _is_account(user, users)),
        },
        "funnel": funnel,
    }

from ..core.config import is_global_region as _is_global_region

if _is_global_region():
    from .site_analytics_global import *  # noqa: F401, F403
