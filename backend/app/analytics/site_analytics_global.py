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
from . import ip_reputation_global as ip_reputation
from ..core.orm import AuditLog, Base, User
from .visibility_global import CHANNEL_LABELS, classify_referrer, load_ai_hosts
from .visitor_details_global import describe_agent, english_name, locate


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


from .site_analytics import SiteEvent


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


def _host(value: str) -> str:
    text = (value or "").strip()
    if not text:
        return ""
    if "://" not in text:
        text = "https://" + text
    return (urlparse(text).hostname or "").lower().removeprefix("www.")[:200]


def _clean_path(value: str) -> tuple[str, str]:
    parsed = urlparse(value or "/")
    query = parse_qs(parsed.query)
    utm = [f"{key}={query[key][0]}" for key in ("utm_source", "utm_medium", "utm_campaign") if query.get(key)]
    path = (parsed.path or "/")[:250]
    if utm:
        path = f"{path}?{'&'.join(utm)}"[:300]
    return path, (query.get("utm_source") or [""])[0][:100]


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
    path, utm_source = _clean_path(str(data.get("p") or "/"))
    return {
        "site": site,
        "kind": kind,
        "name": name,
        "path": path,
        "referrer_host": _host(str(data.get("r") or "")),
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
        return {"name": "(Direct or hidden referrer)", "channel": CHANNEL_LABELS["direct"], "visitors": count}
    return {"name": host, "channel": CHANNEL_LABELS[classify_referrer("https://" + host, ai_hosts)], "visitors": count}


def _purge_old_details(db: Session, today: datetime) -> None:
    cutoff = (today.date() - timedelta(days=detail_days())).isoformat()
    db.execute(update(SiteEvent).where(SiteEvent.day < cutoff, SiteEvent.ip != "").values(ip="", user_agent=""))
    db.commit()


def _place(row: SiteEvent) -> str:
    parts = [english_name(row.province), row.city] if row.province or row.city else [row.country]
    return " ".join(p for p in parts if p) or "Unknown"


KIND_LABELS = {"human": "Humans", "bot": "Likely bots", "admin": "Admin (self)", "unknown": "Early records (no details)"}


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
    """Desktop Chrome or Edge a year or more out of date, seen from abroad.

    Desktop Chrome updates itself, so a years-old version usually means a scraper with a pinned
    User-Agent. Not applied in China, where browsers such as 360 present themselves as old Chrome.
    """
    if english_name(e.device) != "Computer" or e.country in {"", "CN"}:
        return ""
    match = re.fullmatch(r"(Chrome|Edge) (\d+)", e.browser or "")
    if not match:
        return ""
    seen = e.created_at if e.created_at.tzinfo else e.created_at.replace(tzinfo=timezone.utc)
    current = CHROME_ANCHOR[0] + (seen - CHROME_ANCHOR[1]).days // 28
    behind = current - int(match.group(2))
    if behind < STALE_VERSIONS:
        return ""
    years = behind * 28 // 365 or 1
    return (
        f"The browser is {e.browser}, about {behind} versions behind the current release "
        f"(about {years} {'year' if years == 1 else 'years'} without updates). Scrapers with a hard-coded version often look like this."
    )


# Chat apps fetch a shared link to build its preview card. The fetch is a machine, but it means a
# person just shared the site in that app. Crawlers named "bot" are already dropped on arrival.
LINK_PREVIEWS = (("LarkUrl", "Lark"),)


def _link_preview(e) -> str:
    app = next((name for marker, name in LINK_PREVIEWS if marker in (e.user_agent or "")), "")
    return f"Fetched automatically by {app} to build a link preview, so someone just shared the website link in {app}." if app else ""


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
            notes[key] = "On a data center or VPN network, but signed in to an account, so counted as human."
        elif evidence and _engaged(events) and not _overwhelming(events):
            kinds[key] = "human"
            notes[key] = "On a data center or VPN network, but scrolled or clicked for real, so counted as human."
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


def _visitor_rows(rows, tried, arrived, used, users, kinds, own_hosts, reasons=None, notes=None) -> list[dict]:
    reasons = reasons or {}
    notes = notes or {}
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
        referrer = entry.referrer_host if entry.referrer_host not in own_hosts else ""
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
                "device": english_name(detailed.device),
                "device_model": detailed.device_model,
                "os": detailed.os,
                "browser": english_name(detailed.browser),
                "user_agent": detailed.user_agent,
                "referrer": referrer,
                "site_views": sum(1 for e in events if e.site == "site" and e.kind == "view"),
                "app_views": sum(1 for e in events if e.site == "app" and e.kind == "view"),
                "account": account["username"] if account else "",
                "guest": bool(user_ids) and not accounts,
                "kind": kinds.get(key, "human"),
                "kind_label": KIND_LABELS[kinds.get(key, "human")],
                "is_admin": kinds.get(key) == "admin",
                "reasons": reasons.get(key, []) if kinds.get(key) == "bot" else [],
                "note": notes.get(key, ""),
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
    own_hosts = {row.page_host for row in all_rows if row.page_host}
    referrers = Counter(
        "" if row.referrer_host in own_hosts else row.referrer_host for row in first_seen.values()
    )
    places = Counter(_place(row) for row in first_seen.values())
    devices = Counter(" · ".join(x for x in (english_name(row.device), row.os) if x) or "Unknown" for row in first_seen.values())
    utm = Counter(row.utm_source for row in first_seen.values() if row.utm_source)
    landings = Counter((row.path or "/").split("?")[0] for row in first_seen.values())
    visitors = _visitor_rows(all_rows, tried, arrived, used, users, kinds, own_hosts, reasons, notes)

    oldest = db.scalar(select(SiteEvent.created_at).order_by(SiteEvent.created_at).limit(1))
    engaged_since = db.scalar(
        select(SiteEvent.created_at).where(SiteEvent.name == ENGAGED_EVENT).order_by(SiteEvent.created_at).limit(1)
    )
    funnel = [
        {"id": "site_visitors", "label": "Visited the website", "count": len(site_visitors)},
        {"id": "tried", "label": "Clicked “Try now”", "count": len(tried)},
        {"id": "arrived", "label": "Opened the workspace", "count": len(arrived)},
        {"id": "used", "label": "Uploaded a file (guests included)", "count": len(used_arrived)},
        {"id": "signed_in", "label": "Signed up or signed in", "count": len(signed_in)},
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
