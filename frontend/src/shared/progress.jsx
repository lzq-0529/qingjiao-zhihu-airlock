import React from "react";
import { FileText, LoaderCircle } from "lucide-react";

function processingLabel(kind) {
  if (kind === "pdf") return "正在处理 PDF…";
  if (kind === "xlsx") return "正在处理表格…";
  if (kind === "docx") return "正在处理 Word…";
  return "正在处理…";
}

export function RedactProgress({ kind, title = "正在脱敏中", detail, percent: percentProp, onCancel, tone = "default" }) {
  // Only a worker report can supply progress. Time passing cannot tell us
  // which stage has finished; a busy overlay never means the task is done.
  const percent = percentProp == null || !Number.isFinite(percentProp)
    ? null
    : Math.max(0, Math.min(99, Math.floor(percentProp)));
  const subtitle = detail || (title === "正在脱敏中" ? processingLabel(kind) : title);
  const paused = tone === "paused";
  const toneClass = tone && tone !== "default" ? ` tone-${tone}` : "";

  return (
    <div className={`redact-progress${toneClass}`} role="status" aria-live="polite" aria-atomic="true">
      <div className="redact-progress-icon" aria-hidden="true">
        <LoaderCircle className={`redact-progress-spin${paused ? " is-paused" : ""}`} size={48} strokeWidth={2.5} />
        <FileText className="redact-progress-document" size={21} strokeWidth={1.8} />
      </div>
      <strong>{title}</strong>
      <span>{subtitle}</span>
      <div className="redact-progress-track" aria-hidden="true">
        <i className={percent == null ? (paused ? "is-paused" : "is-idle") : ""} style={percent == null ? undefined : { width: `${percent}%` }} />
      </div>
      {percent != null && <small>{`当前阶段 ${percent}%`}</small>}
      {onCancel && <button type="button" className="job-cancel" onClick={onCancel}>取消</button>}
    </div>
  );
}
