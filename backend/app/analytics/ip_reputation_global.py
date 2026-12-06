"""Tells a server's address from a person's connection, for 运营分析.

ip2region names the carrier for only part of the world, and a keyword match on that name
misses hosting companies it has never heard of. Three more sources close the gap:

- X4BNet/lists_vpn (https://github.com/X4BNet/lists_vpn): datacenter and commercial VPN
  address ranges, rebuilt daily from public routing data. The repository carries no license
  file, so scripts/fetch_ip2region.py downloads the lists onto the server; they are not
  committed here.
- iptoasn.com ip2asn-combined (PDDL, public domain): which network (AS) announces an address.
- Apple's published iCloud Private Relay exit ranges (mask-api.icloud.com), so Safari users
  behind Private Relay are not mistaken for the CDNs it exits through.
- RDAP (rdap.org redirects to ARIN, RIPE, APNIC and the other registries): who a block is
  registered to. This catches blocks that hosting and IP-leasing companies route through a
  backbone carrier, which the two lists above file under the carrier. It is the only source
  that leaves the server, so it runs at report time, only for foreign addresses the offline
  sources could not place, and every answer is cached on disk. SZZZ_RDAP_URL="" turns it off.

Every source is optional; a missing file or a failed lookup only means less evidence.
"""

from __future__ import annotations

import gzip
import ipaddress
import json
import os
import socket
import threading
import time
import urllib.request
from array import array
from bisect import bisect_right
from concurrent.futures import ThreadPoolExecutor, wait
from pathlib import Path

from ..core import config

# Checked in this order. iCloud Private Relay exits through Akamai, Cloudflare and Fastly, so
# it has to win over the hosting checks: only Safari users with iCloud+ come from those ranges.
RANGE_FILES = {
    "relay": ("icloud-relay.csv", "icloud-relay.csv"),
    "datacenter": ("datacenter-ipv4.txt", "datacenter-ipv6.txt"),
    "vpn": ("vpn-ipv4.txt", "vpn-ipv6.txt"),
}
ASN_FILE = "ip2asn-combined.tsv.gz"
RDAP_CACHE_FILE = "rdap-cache.json"
RDAP_DEFAULT_URL = "https://rdap.org/ip/{ip}"
RDAP_TTL = 30 * 86400
RDAP_MISS_TTL = 86400

# Names of cloud, hosting, proxy and IP-leasing companies, matched against the carrier from
# ip2region, the AS name and the RDAP registrant. People browse from 电信/联通/移动 or a
# consumer ISP; traffic from these networks comes from servers or rented proxies.
HOSTING_WORDS = (
    "amazon", "aws", "google", "microsoft", "azure", "alibaba", "aliyun", "阿里", "tencent", "腾讯",
    "huawei cloud", "华为云", "baidu", "百度", "ucloud", "digitalocean", "ovh", "hetzner", "linode",
    "akamai", "cloudflare", "oracle", "vultr", "choopa", "leaseweb", "m247", "datacamp", "contabo",
    "scaleway", "colocrossing", "zenlayer", "cogent", "psychz", "g-core", "gcore", "hostinger",
    "fastly", "kingsoft", "金山云", "qingcloud", "青云", "volcengine", "火山", "bytedance", "字节",
    "hosting", "host", "server", "datacenter", "data center", "data-center", "colocation", "vps",
    "dedicated", "cloud", "web2objects", "ipxo", "logicweb", "ip volume", "ipvolume", "heficed",
    "interlir", "cdn77", "quadranet", "hivelocity", "clouvider", "stark industries", "aeza",
    "frantech", "buyvm", "racknerd", "packethub", "performive", "tzulo", "censys", "shodan",
)

_lock = threading.Lock()
_loaded: dict[str, tuple[float, object]] = {}
_rdap_lock = threading.Lock()
_rdap_pending: dict[str, object] = {}
_rdap_pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="rdap")


def list_dir() -> Path:
    configured = str(os.environ.get("SZZZ_IPLIST_DIR") or "").strip()
    return Path(configured).expanduser() if configured else config.data_dir() / "ip-lists"


def is_hosting(name: str) -> bool:
    lowered = (name or "").lower()
    return bool(lowered) and any(word in lowered for word in HOSTING_WORDS)


def _address(ip: str):
    try:
        address = ipaddress.ip_address((ip or "").strip())
    except ValueError:
        return None
    if address.version == 6 and address.ipv4_mapped:
        address = address.ipv4_mapped
    if address.is_private or address.is_loopback or address.is_link_local:
        return None
    return address


def _cached_file(name: str, builder, key: str = ""):
    """Build a lookup table from a data file once, and again when the file is replaced."""
    path = list_dir() / name
    try:
        mtime = path.stat().st_mtime
    except OSError:
        return None
    key = key or name
    with _lock:
        hit = _loaded.get(key)
        if hit and hit[0] == mtime:
            return hit[1]
        try:
            table = builder(path)
        except Exception:
            table = None
        _loaded[key] = (mtime, table)
        return table


class Ranges:
    """Merged, sorted address ranges with a binary-search membership test."""

    def __init__(self, spans):
        merged: list[list[int]] = []
        for start, end in sorted(spans):
            if merged and start <= merged[-1][1] + 1:
                merged[-1][1] = max(merged[-1][1], end)
            else:
                merged.append([start, end])
        self.starts = [s for s, _ in merged]
        self.ends = [e for _, e in merged]

    @classmethod
    def from_cidrs(cls, lines, version: int | None = None) -> "Ranges":
        """One CIDR per line; anything after '#' or the first ',' (Apple's CSV) is ignored."""
        spans = []
        for line in lines:
            text = line.split("#", 1)[0].split(",", 1)[0].strip()
            if not text:
                continue
            try:
                network = ipaddress.ip_network(text, strict=False)
            except ValueError:
                continue
            if version is None or network.version == version:
                spans.append((int(network.network_address), int(network.broadcast_address)))
        return cls(spans)

    def __contains__(self, value: int) -> bool:
        index = bisect_right(self.starts, value) - 1
        return index >= 0 and value <= self.ends[index]


def _ranges(name: str, version: int) -> Ranges | None:
    return _cached_file(
        name,
        lambda path: Ranges.from_cidrs(path.read_text(encoding="utf-8").splitlines(), version),
        key=f"{name}:v{version}",
    )


def range_list(ip: str) -> str | None:
    """'relay', 'datacenter', 'vpn' or '' for an address; None when no list is downloaded."""
    address = _address(ip)
    if address is None:
        return ""
    index = 0 if address.version == 4 else 1
    value = int(address)
    found_any = False
    for label, files in RANGE_FILES.items():
        table = _ranges(files[index], address.version)
        if table is None:
            continue
        found_any = True
        if value in table:
            return label
    return "" if found_any else None


class AsnTable:
    """ip2asn ranges. IPv6 is keyed on the top 64 bits, which is as fine as routing goes."""

    def __init__(self):
        self.tables = {4: (array("I"), array("I"), array("I")), 6: (array("Q"), array("Q"), array("I"))}
        self.names: dict[int, str] = {}

    @classmethod
    def from_lines(cls, lines) -> "AsnTable":
        table = cls()
        for line in lines:
            parts = line.rstrip("\n").split("\t")
            if len(parts) < 5 or parts[2] == "0":
                continue
            try:
                if ":" in parts[0]:
                    version = 6
                    start = int.from_bytes(socket.inet_pton(socket.AF_INET6, parts[0])[:8], "big")
                    end = int.from_bytes(socket.inet_pton(socket.AF_INET6, parts[1])[:8], "big")
                else:
                    version = 4
                    start = int.from_bytes(socket.inet_aton(parts[0]), "big")
                    end = int.from_bytes(socket.inet_aton(parts[1]), "big")
                number = int(parts[2])
            except (OSError, ValueError):
                continue
            starts, ends, numbers = table.tables[version]
            starts.append(start)
            ends.append(end)
            numbers.append(number)
            table.names.setdefault(number, parts[4].strip()[:100])
        return table

    def lookup(self, address) -> tuple[int, str] | None:
        version = address.version
        key = int(address) if version == 4 else int(address) >> 64
        starts, ends, numbers = self.tables[version]
        index = bisect_right(starts, key) - 1
        if index < 0 or key > ends[index]:
            return None
        return numbers[index], self.names.get(numbers[index], "")


def _asn_table() -> AsnTable | None:
    def build(path: Path) -> AsnTable:
        with gzip.open(path, "rt", encoding="utf-8", errors="replace") as handle:
            return AsnTable.from_lines(handle)

    return _cached_file(ASN_FILE, build)


def network_facts(ip: str) -> dict | None:
    """AS number, AS name and range-list hit. None when no offline data is installed yet."""
    table = _asn_table()
    listed = range_list(ip)
    if table is None and listed is None:
        return None
    address = _address(ip)
    found = table.lookup(address) if table is not None and address is not None else None
    return {
        "asn": f"AS{found[0]}" if found else "-",
        "as_org": found[1] if found else "",
        "ip_list": listed or "",
    }


def warm_in_background() -> None:
    """Load the tables off the request path; the first lookup otherwise takes a few seconds."""

    def load() -> None:
        network_facts("8.8.8.8")
        network_facts("2001:4860::1")

    threading.Thread(target=load, name="ip-lists-warm", daemon=True).start()


def bot_reasons(isp: str, as_org: str, ip_list: str, registrant: str) -> list[str]:
    if ip_list == "relay":
        return []
    reasons = []
    if ip_list == "datacenter":
        reasons.append("The IP is on the list of data center and cloud server ranges.")
    elif ip_list == "vpn":
        reasons.append("The IP is a commercial VPN exit.")
    if is_hosting(isp):
        reasons.append(f"The ISP is {isp}, a cloud or data center provider.")
    if is_hosting(as_org):
        reasons.append(f"The network {as_org} belongs to a data center or cloud provider.")
    if registrant and registrant != "-" and is_hosting(registrant):
        reasons.append(f"The IP is registered to {registrant}, a data center or IP leasing company.")
    return reasons


def rdap_url() -> str:
    value = os.environ.get("SZZZ_RDAP_URL")
    return RDAP_DEFAULT_URL if value is None else value.strip()


def _cache_path() -> Path:
    return list_dir() / RDAP_CACHE_FILE


def _read_cache() -> dict:
    try:
        return json.loads(_cache_path().read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def _write_cache(ip: str, value: str) -> None:
    with _rdap_lock:
        cache = _read_cache()
        cache[ip] = {"v": value, "t": int(time.time())}
        path = _cache_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        partial = path.with_suffix(".part")
        partial.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
        partial.replace(path)


def parse_rdap(data: dict) -> str:
    """'Web2Objects LLC（WEB2OBJECTS-08）' from an RDAP ip-network answer; '' when nothing is named."""

    def full_name(entity: dict) -> str:
        vcard = entity.get("vcardArray") or [None, []]
        for field in vcard[1] if len(vcard) > 1 else []:
            if field and field[0] == "fn" and len(field) > 3:
                return str(field[3]).strip()
        return ""

    owner = ""
    for entity in data.get("entities") or []:
        if "registrant" in (entity.get("roles") or []):
            owner = full_name(entity)
            if owner:
                break
    if not owner:
        for remark in data.get("remarks") or []:
            lines = remark.get("description") or []
            if lines:
                owner = str(lines[0]).strip()
                break
    network = str(data.get("name") or "").strip()
    if owner and network and network.lower() not in owner.lower():
        return f"{owner}（{network}）"[:120]
    return (owner or network)[:120]


def _fetch_registrant(ip: str) -> str:
    request = urllib.request.Request(rdap_url().format(ip=ip), headers={"Accept": "application/rdap+json"})
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            value = parse_rdap(json.loads(response.read().decode("utf-8", "replace"))) or "-"
    except Exception:
        value = ""
    _write_cache(ip, value)
    with _rdap_lock:
        _rdap_pending.pop(ip, None)
    return value


def registrants(ips, budget: float = 6.0) -> dict[str, str]:
    """Registrant per IP: from the cache, or looked up within budget seconds.

    Lookups still running when the budget ends keep going in the background and land in the
    cache for the next report. '-' means the registry named nobody.
    """
    if not rdap_url():
        return {}
    now = time.time()
    cache = _read_cache()
    answers: dict[str, str] = {}
    futures = {}
    for ip in dict.fromkeys(ips):
        if _address(ip) is None:
            continue
        hit = cache.get(ip)
        if hit and hit.get("v") and now - hit.get("t", 0) < RDAP_TTL:
            answers[ip] = hit["v"]
            continue
        if hit and not hit.get("v") and now - hit.get("t", 0) < RDAP_MISS_TTL:
            continue
        with _rdap_lock:
            future = _rdap_pending.get(ip)
            if future is None:
                future = _rdap_pending[ip] = _rdap_pool.submit(_fetch_registrant, ip)
        futures[future] = ip
    if futures:
        done, _pending = wait(futures, timeout=budget)
        for future in done:
            value = future.result()
            if value:
                answers[futures[future]] = value
    return answers
