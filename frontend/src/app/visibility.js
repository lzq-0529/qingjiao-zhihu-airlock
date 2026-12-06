import { API_BASE } from "./api.js";

const UTM_KEYS = [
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
];

let installed = false;
let ready = false;
let pendingUrl = "";
let firstView = true;
const pendingEvents = [];

export function pageUrl(pathname, search) {
  const params = new URLSearchParams(search || "");
  const keep = new URLSearchParams();
  UTM_KEYS.forEach((key) => {
    const value = params.get(key);
    if (value) keep.set(key, value);
  });
  const query = keep.toString();
  return query ? `${pathname}?${query}` : pathname || "/";
}

export function trackPage(pathname, search) {
  pendingUrl = pageUrl(pathname, search);
  sendFirstParty({ t: "view", p: pendingUrl, r: firstView ? document.referrer : "" });
  firstView = false;
  flush();
}

export function trackEvent(name) {
  if (!name) return;
  sendFirstParty({ t: "event", n: name, p: window.location.pathname });
  pendingEvents.push(name);
  flush();
}

function sendFirstParty(payload) {
  if (typeof window === "undefined") return;
  try {
    const body = JSON.stringify({ s: "app", h: window.location.host, ...payload });
    const url = `${API_BASE}/api/track`;
    if (navigator.sendBeacon) {
      navigator.sendBeacon(url, new Blob([body], { type: "text/plain" }));
    } else {
      fetch(url, { method: "POST", body, keepalive: true, credentials: "include" }).catch(() => {});
    }
  } catch {
    // Counting must never break the workbench.
  }
}

export function installVisibility(config) {
  if (installed || !config?.enabled || !config.script_url || !config.website_id) return;
  if (typeof document === "undefined") return;
  installed = true;
  const script = document.createElement("script");
  script.defer = true;
  script.src = config.script_url;
  script.dataset.websiteId = config.website_id;
  script.dataset.autoPageview = "false";
  script.dataset.szzzVisibility = "1";
  script.addEventListener("load", () => {
    ready = true;
    flush();
  });
  document.head.appendChild(script);
}

function flush() {
  if (!ready || typeof window.umami?.track !== "function") return;
  if (pendingUrl) {
    const url = pendingUrl;
    pendingUrl = "";
    const title = document.title;
    window.umami.track((props) => ({ ...props, url, title }));
  }
  while (pendingEvents.length) {
    window.umami.track(pendingEvents.shift());
  }
}
