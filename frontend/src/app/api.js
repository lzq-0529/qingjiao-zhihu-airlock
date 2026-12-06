import { nextDownloadName } from "../shared/download-names.js";
import { DESKTOP_REQUIRED_EVENT, isDesktopRequired, isRegisterRequired, REGISTER_REQUIRED_EVENT } from "./guest-trial.js";
import { trackEvent } from "./visibility.js";

export const API_BASE = import.meta.env?.VITE_API_BASE ?? "";

export class ApiError extends Error {
  constructor(message, status) {
    super(message);
    this.status = status;
  }
}

const GATEWAY_FAILURES = {
  502: "网关错误，服务端没有正常应答",
  503: "服务暂时不可用，请稍后重试",
  504: "网关超时，服务端处理时间过长",
  524: "服务端处理超时（超过网关时限），请稍后重试或减小文件",
};

// A proxy or tunnel answers with a whole HTML page. Never let that reach the UI
// as if it were the server's message.
export function readErrorBody(text) {
  const raw = String(text || "");
  if (!raw.trim()) return "";
  try {
    const data = JSON.parse(raw);
    const detail = data.error ?? data.detail;
    if (Array.isArray(detail)) return detail.map((item) => item.msg || JSON.stringify(item)).join("；");
    if (detail && typeof detail === "object") return detail.msg || JSON.stringify(detail);
    if (detail) return String(detail);
    return "";
  } catch {
    /* not JSON */
  }
  if (/^\s*</.test(raw)) return "";
  return raw.length > 200 ? `${raw.slice(0, 200)}…` : raw;
}

export function httpFailureMessage(status, text) {
  return (
    readErrorBody(text)
    || GATEWAY_FAILURES[status]
    || (status ? `请求失败（HTTP ${status}）` : "请求失败")
  );
}

function announceAccess(response, path) {
  if (response.status === 401 && !path.startsWith("/api/auth/")) {
    window.dispatchEvent(new CustomEvent("szzz:unauthorized"));
  }
  if (isRegisterRequired(response.status, response.headers)) {
    window.dispatchEvent(new CustomEvent(REGISTER_REQUIRED_EVENT));
  }
  if (isDesktopRequired(response.status, response.headers)) {
    window.dispatchEvent(new CustomEvent(DESKTOP_REQUIRED_EVENT, {
      detail: { limit: Number(response.headers.get("x-szzz-upload-limit")) || 3 },
    }));
  }
}

export async function request(path, options = {}) {
  const headers = { ...(options.headers || {}) };
  if (options.json !== undefined) {
    headers["content-type"] = "application/json";
  }
  const response = await fetch(`${API_BASE}${path}`, {
    ...options,
    headers,
    credentials: "include",
    body: options.json !== undefined ? JSON.stringify(options.json) : options.body,
  });
  const text = await response.text();
  announceAccess(response, path);
  if (!response.ok) {
    throw new ApiError(httpFailureMessage(response.status, text), response.status);
  }
  if (!text) return {};
  try {
    return JSON.parse(text);
  } catch {
    throw new ApiError("服务端返回了非预期的内容，请重试", response.status);
  }
}

export function getJson(path) {
  return request(path);
}

export function postJson(path, payload, options = {}) {
  return request(path, { method: "POST", json: payload, ...options });
}

export function putJson(path, payload) {
  return request(path, { method: "PUT", json: payload });
}

export function patchJson(path, payload) {
  return request(path, { method: "PATCH", json: payload });
}

export function deleteJson(path) {
  return request(path, { method: "DELETE" });
}

export async function downloadEndpoint(path, fallbackName = "download.bin", checkBeforeDownload) {
  const response = await fetch(`${API_BASE}${path}`, { credentials: "include" });
  announceAccess(response, path);
  if (!response.ok) {
    const text = await response.text();
    throw new ApiError(
      readErrorBody(text) || GATEWAY_FAILURES[response.status] || "下载失败",
      response.status
    );
  }
  const disposition = response.headers.get("content-disposition") || "";
  const encoded = disposition.match(/filename\*=UTF-8''([^;]+)/i)?.[1];
  const plain = disposition.match(/filename="?([^";]+)"?/i)?.[1];
  let filename = fallbackName;
  try {
    filename = encoded ? decodeURIComponent(encoded) : plain || fallbackName;
  } catch {
    filename = fallbackName;
  }
  const blob = await response.blob();
  if (checkBeforeDownload) await checkBeforeDownload();
  filename = await nextDownloadName(filename);
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  return filename;
}

export async function uploadFile(path, file, extra = {}) {
  const body = new FormData();
  body.append("file", file);
  if (extra.parent_id) body.append("parent_id", extra.parent_id);
  if (extra.kind) body.append("kind", extra.kind);
  const result = await request(path, { method: "POST", body });
  if (path === "/api/documents/upload" && extra.kind !== "restored") trackEvent("upload");
  return result;
}

export async function streamSse(path, payload, { signal, onEvent } = {}) {
  const response = await fetch(`${API_BASE}${path}`, {
    method: "POST",
    credentials: "include",
    headers: { "content-type": "application/json", accept: "text/event-stream" },
    body: JSON.stringify(payload ?? {}),
    signal,
  });
  announceAccess(response, path);
  if (!response.ok) {
    const text = await response.text();
    throw new ApiError(httpFailureMessage(response.status, text), response.status);
  }
  if (!response.body) throw new Error("当前浏览器不支持流式回答");
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true }).replace(/\r\n/g, "\n");
    let split;
    while ((split = buffer.indexOf("\n\n")) >= 0) {
      const frame = buffer.slice(0, split);
      buffer = buffer.slice(split + 2);
      consumeSseFrame(frame, onEvent);
    }
  }
  if (buffer.trim()) consumeSseFrame(buffer, onEvent);
}

function consumeSseFrame(frame, onEvent) {
  const parsed = parseSseFrame(frame);
  if (!parsed) return;
  if (parsed.event === "error") {
    throw new ApiError(parsed.data?.error || "问答失败", 400);
  }
  onEvent?.(parsed);
}

function parseSseFrame(raw) {
  if (!raw.trim() || raw.startsWith(":")) return null;
  let event = "message";
  const dataLines = [];
  for (const line of raw.split("\n")) {
    if (line.startsWith("event:")) event = line.slice(6).trim();
    else if (line.startsWith("data:")) dataLines.push(line.slice(5).replace(/^ /, ""));
  }
  if (!dataLines.length) return null;
  const rawData = dataLines.join("\n");
  try {
    return { event, data: JSON.parse(rawData) };
  } catch {
    return { event, data: { raw: rawData } };
  }
}
