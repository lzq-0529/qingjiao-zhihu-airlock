"""Where a visit came from and on what.

Province, city and carrier come from ip2region (Apache-2.0,
https://github.com/lionsoul2014/ip2region): offline xdb files, no lookups leave
the server. Browser, OS and device come from ua-parser (Apache-2.0) and its
bundled regexes. Both degrade to empty strings when the library or the data
file is missing, so counting never fails because of them.
"""

from __future__ import annotations

import ipaddress
import os
import re
import threading
from pathlib import Path

from ..core import config

XDB_FILES = {4: "ip2region_v4.xdb", 6: "ip2region_v6.xdb"}
_lock = threading.Lock()
_searchers: dict[int, object | None] = {}


def geo_dir() -> Path:
    configured = str(os.environ.get("SZZZ_IP2REGION_DIR") or "").strip()
    return Path(configured).expanduser() if configured else config.data_dir() / "ip2region"


def _searcher(version: int):
    with _lock:
        if version in _searchers:
            return _searchers[version]
        searcher = None
        path = geo_dir() / XDB_FILES[version]
        try:
            from ip2region import searcher as xdb, util

            if path.is_file():
                searcher = xdb.new_with_buffer(util.IPv4 if version == 4 else util.IPv6, path.read_bytes())
        except Exception:
            searcher = None
        _searchers[version] = searcher
        return searcher


def parse_region(raw: str) -> dict:
    """Read both ip2region layouts: 国家|省份|城市|ISP|CN and the older 国家|区域|省份|城市|ISP."""
    parts = [("" if p in {"0", ""} else p.strip()) for p in (raw or "").split("|")]
    if len(parts) == 5 and re.fullmatch(r"[A-Z]{2}", parts[4] or ""):
        country, province, city, isp = parts[:4]
    elif len(parts) >= 5:
        country, _area, province, city, isp = parts[:5]
    else:
        return {"country_name": "", "province": "", "city": "", "isp": ""}
    if city and city == province:
        city = ""
    return {"country_name": country, "province": province, "city": city, "isp": isp}


def locate(ip: str) -> dict:
    empty = {"country_name": "", "province": "", "city": "", "isp": ""}
    try:
        address = ipaddress.ip_address((ip or "").strip())
    except ValueError:
        return empty
    if address.is_private or address.is_loopback or address.is_link_local:
        return {**empty, "province": "内网"}
    searcher = _searcher(address.version)
    if searcher is None:
        return empty
    try:
        return parse_region(str(searcher.search(str(address)) or ""))
    except Exception:
        return empty


IN_APP = (
    ("MicroMessenger", "微信"),
    ("wxwork", "企业微信"),
    ("DingTalk", "钉钉"),
    ("Lark", "飞书"),
    ("Feishu", "飞书"),
    ("baiduboxapp", "百度 App"),
    ("aweme", "抖音"),
    ("BytedanceWebview", "抖音"),
    ("NewsArticle", "今日头条"),
    ("xhsdiscover", "小红书"),
    ("小红书", "小红书"),
    ("BiliApp", "B站"),
    (" QQ/", "QQ"),
    ("Weibo", "微博"),
    ("ZhihuHybrid", "知乎"),
    ("osee2unified", "知乎"),
    ("zhihu", "知乎"),
    ("Doubao", "豆包"),
    ("Yuanbao", "元宝"),
    ("Kimi", "Kimi"),
    ("DeepSeek", "DeepSeek"),
    ("Quark", "夸克"),
    ("UCBrowser", "UC 浏览器"),
)


def describe_agent(user_agent: str) -> dict:
    ua = user_agent or ""
    result = {"browser": "", "os": "", "device": "", "device_model": "", "is_bot": False}
    if not ua:
        return result
    try:
        from ua_parser import parse

        parsed = parse(ua)
    except Exception:
        parsed = None
    if parsed is not None:
        agent, system, device = parsed.user_agent, parsed.os, parsed.device
        if agent:
            result["browser"] = " ".join(x for x in (agent.family, agent.major) if x)
        if system:
            result["os"] = " ".join(x for x in (system.family, system.major) if x)
        if device and device.family and device.family != "Other":
            result["device_model"] = " ".join(x for x in (device.brand, device.model) if x) or device.family
            if device.family == "Spider":
                result["is_bot"] = True
    lowered = ua.lower()
    if "quarkpc" in lowered:
        result["browser"] = "夸克 PC 浏览器"
    else:
        for marker, name in IN_APP:
            if marker.lower() in lowered:
                result["browser"] = f"{name}内置浏览器"
                break
    if result["is_bot"]:
        result["device"] = "爬虫"
    elif "ipad" in lowered or "tablet" in lowered or ("android" in lowered and "mobile" not in lowered):
        result["device"] = "平板"
    elif "mobi" in lowered or "iphone" in lowered or "android" in lowered:
        result["device"] = "手机"
    else:
        result["device"] = "电脑"
    return result

from ..core.config import is_global_region as _is_global_region

if _is_global_region():
    from .visitor_details_global import *  # noqa: F401, F403
