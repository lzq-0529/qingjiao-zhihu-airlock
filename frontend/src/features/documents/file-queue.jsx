import { Loader2 } from "lucide-react";
export { fileQueueStatus, isChatOnlyUpload, summarizeQueue } from "./file-queue-state.js";

export function FileStatusBadge({ status, compact = false }) {
  if (!status) return null;
  const busy = status.kind === "upload" || status.kind === "redact";
  return (
    <span className={`file-status status-${status.kind}${compact ? " compact" : ""}`} title={status.title || status.label}>
      {busy && !compact && <Loader2 className="status-pill-spin" size={12} />}
      {status.label}
    </span>
  );
}

export function QueueSummary({
  uploading = 0,
  recognizing = 0,
  paused = 0,
  review = 0,
  done = 0,
  failed = 0,
  pending = 0,
  idleLabel = "就绪",
  scopeLabel = "全部文件",
}) {
  const busy = uploading + recognizing > 0;
  const empty = !busy && !paused && !review && !done && !failed && !pending;
  return (
    <div className="library-meta" aria-label={`${scopeLabel}概况`}>
      {empty ? (
        <span className="status-pill">{idleLabel}</span>
      ) : (
        <div className={`queue-summary${busy ? " running" : ""}`}>
          {uploading > 0 && (
            <span className="file-status status-upload">
              <Loader2 className="status-pill-spin" size={12} />
              上传中 {uploading}
            </span>
          )}
          {recognizing > 0 && (
            <span className="file-status status-redact">
              <Loader2 className="status-pill-spin" size={12} />
              脱敏中 {recognizing}
            </span>
          )}
          {paused > 0 && <span className="file-status status-paused">已暂停 {paused}</span>}
          {review > 0 && <span className="file-status status-review">待复核 {review}</span>}
          {done > 0 && <span className="file-status status-done">已脱敏 {done}</span>}
          {failed > 0 && <span className="file-status status-error">{`失败 ${failed}`}</span>}
          {pending > 0 && <span className="file-status status-wait">{`未脱敏 ${pending}`}</span>}
        </div>
      )}
    </div>
  );
}

export function QueueNavHint({ uploading = 0, recognizing = 0 }) {
  if (!uploading && !recognizing) return null;
  return (
    <span className="nav-queue" aria-label={`上传${uploading} 脱敏${recognizing}`}>
      {uploading > 0 && <em className="is-upload">上传 {uploading}</em>}
      {recognizing > 0 && <em className="is-redact">{`脱敏 ${recognizing}`}</em>}
    </span>
  );
}

