// Heavy redact / export / reproject work is a short POST plus a polled job.
// A slow worker must not surface as a thrown recognition failure.

const GATEWAY_STATUSES = new Set([502, 503, 504, 524]);

export function isGatewayFailure(error) {
  const status = Number(error?.status);
  if (GATEWAY_STATUSES.has(status)) return true;
  const message = String(error?.message || "");
  if (/网关错误|网关超时|服务暂时不可用|服务端处理超时|处理时间过长|bad gateway|gateway tim|service.+unavailable|timed out|took too long/i.test(message)) return true;
  if (!error?.status && /failed to fetch|networkerror|network error|load failed|timeout/i.test(message)) return true;
  return false;
}

export function isTokenConflict(error) {
  const code = String(error?.code || error?.error?.code || "");
  if (code === "conflict") return true;
  const message = String(error?.message || error?.error?.message || "");
  return /已对应其他原文|不能保存冲突映射|reused for a different original|token reused/i.test(message);
}

export function isActiveJobConflict(error) {
  if (Number(error?.status) !== 409) return false;
  const message = String(error?.message || error?.error?.message || "");
  return /已有进行中的任务|already has an active job|job.+already.+running/i.test(message);
}

// A document that already has a redaction map keeps it. Only a real token
// conflict rolls a type change back. A missing map may record the failure.
export function recognitionFailureDecision({ hasMap = false, error } = {}) {
  const cancelled = error?.code === "cancelled" || error?.jobStatus === "cancelled";
  if (cancelled) return { stampError: false, revertType: false, toast: true, cancelled: true };
  if (isActiveJobConflict(error)) {
    return { stampError: false, revertType: false, toast: false, cancelled: false, ongoing: true };
  }
  if (isTokenConflict(error)) return { stampError: false, revertType: true, toast: true, cancelled: false };
  if (hasMap) return { stampError: false, revertType: false, toast: true, cancelled: false };
  return { stampError: true, revertType: false, toast: false, cancelled: false };
}

export function jobProgressView(progress) {
  const current = Number(progress?.current);
  const total = Number(progress?.total);
  const message = String(progress?.message || "");
  const phase = String(progress?.phase || "");
  // PDF counters describe one of several passes, not total job completion.
  // Keep completed-page counts in the message, without an overall %.
  if (phase === "pages" || phase.startsWith("pdf_") || phase === "saving" || phase === "reconcile") {
    return { percent: null, detail: message };
  }
  if (Number.isFinite(current) && Number.isFinite(total) && total > 0) {
    return {
      percent: phase === "done" ? 100 : Math.max(0, Math.min(99, Math.floor((current / total) * 100))),
      detail: message || `${current}/${total}`,
    };
  }
  return { percent: null, detail: message };
}

export function compactJobProgressText(job) {
  if (!job) return "";
  if (job.status === "paused") return "已暂停";
  const progress = job.progress;
  const current = Number(progress?.current);
  const total = Number(progress?.total);
  if (Number.isFinite(current) && Number.isFinite(total) && total > 0) {
    return `${Math.max(0, Math.min(Math.floor(total), Math.floor(current)))}/${Math.floor(total)}`;
  }
  const detail = String(job.progressView?.detail || progress?.message || "");
  const frac = detail.match(/(\d+)\s*\/\s*(\d+)/);
  if (frac) return `${frac[1]}/${frac[2]}`;
  const pct = job.progressView?.percent;
  if (pct != null && Number.isFinite(pct)) return `${Math.max(0, Math.min(99, Math.floor(pct)))}%`;
  if (job.status === "queued") return "排队中";
  return "脱敏中";
}

export function errorFromJob(snapshot) {
  const cancelled = snapshot?.status === "cancelled";
  const message = snapshot?.error?.message || (cancelled ? "这次任务已取消" : "任务失败");
  const error = new Error(message);
  error.code = cancelled ? "cancelled" : (snapshot?.error?.code || snapshot?.status || "");
  error.jobStatus = snapshot?.status || "";
  const numeric = Number(snapshot?.error?.status ?? snapshot?.error?.code);
  if (Number.isFinite(numeric) && numeric >= 400) error.status = numeric;
  else if (isTokenConflict(error)) error.status = 400;
  else if (isGatewayFailure(error)) error.status = 502;
  error.job = snapshot || null;
  return error;
}

export function startJob({ postJson, kind, documentId, payload, priority }) {
  return postJson("/api/jobs", {
    kind,
    document_id: documentId,
    ...(priority ? { priority } : {}),
    payload,
  });
}

export function cancelJob(postJson, jobId) {
  return postJson(`/api/jobs/${encodeURIComponent(jobId)}/cancel`, {});
}

// All watchers in this workbench share a clock. Idle workbenches have no timer.
export function createJobMonitor(postJson, getJson, intervalMs = 1000) {
  let pending = new Map();
  let scheduled = false;
  let nextTick = 0;
  let inFlight;

  async function flush() {
    const batch = pending;
    pending = new Map();
    inFlight = { batch, controls: new Map() };
    nextTick = Date.now() + intervalMs;
    const ids = [...batch.keys()];
    for (let offset = 0; offset < ids.length; offset += 1000) {
      const chunk = ids.slice(offset, offset + 1000);
      try {
        const reply = await postJson("/api/jobs/statuses", { job_ids: chunk });
        const snapshots = new Map(reply.items.map((item) => [item.job_id, item]));
        for (const id of chunk) {
          for (const waiter of batch.get(id)) {
            if (inFlight.controls.has(id)) waiter.resolve(inFlight.controls.get(id));
            else if (snapshots.has(id)) waiter.resolve(snapshots.get(id));
            else waiter.reject(Object.assign(new Error("任务不存在"), { status: 404 }));
          }
        }
      } catch (error) {
        for (const id of chunk) {
          for (const waiter of batch.get(id)) {
            if (inFlight.controls.has(id)) waiter.resolve(inFlight.controls.get(id));
            else waiter.reject(error);
          }
        }
      }
    }
    inFlight = undefined;
    scheduled = false;
    if (pending.size) schedule();
  }

  function schedule() {
    if (scheduled) return;
    scheduled = true;
    setTimeout(flush, Math.max(0, nextTick - Date.now()));
  }

  const readStatus = (id) => new Promise((resolve, reject) => {
    if (!pending.has(id)) pending.set(id, []);
    pending.get(id).push({ resolve, reject });
    schedule();
  });

  // Completion can arrive for an entire batch in one tick. The full result may
  // contain a large Office file; bound simultaneous downloads and share duplicates.
  const details = new Map();
  const queue = [];
  let downloading = 0;
  function pump() {
    while (downloading < 3 && queue.length) {
      const { id, resolve, reject } = queue.shift();
      downloading++;
      Promise.resolve().then(() => getJson(`/api/jobs/${encodeURIComponent(id)}`)).then(resolve, reject).finally(() => {
        details.delete(id);
        downloading--;
        pump();
      });
    }
  }
  function readResult(id) {
    if (!details.has(id)) {
      const promise = new Promise((resolve, reject) => queue.push({ id, resolve, reject }));
      details.set(id, promise);
      pump();
    }
    return details.get(id);
  }
  function acceptControl(id, snapshot) {
    if (inFlight?.batch.has(id)) inFlight.controls.set(id, snapshot);
  }
  return { readStatus, readResult, acceptControl };
}

function sleep(ms, signal) {
  if (!ms) return Promise.resolve();
  if (signal?.aborted) return Promise.resolve();
  return new Promise((resolve) => {
    const timer = setTimeout(() => {
      signal?.removeEventListener("abort", onAbort);
      resolve();
    }, ms);
    const onAbort = () => {
      clearTimeout(timer);
      resolve();
    };
    signal?.addEventListener("abort", onAbort, { once: true });
  });
}

// Poll until the job settles. When shouldContinue() becomes false, finish the
// request already in flight and do not start another.
export async function followJob({
  getJson,
  jobId,
  shouldContinue = () => true,
  onUpdate,
  intervalMs = 1000,
  monitor,
  includeResult = true,
  signal,
} = {}) {
  let previousStatus;
  while (true) {
    if (signal?.aborted || !shouldContinue()) {
      return { job_id: jobId, status: "detached" };
    }
    let snapshot;
    try {
      const url = `/api/jobs/${encodeURIComponent(jobId)}`;
      snapshot = monitor ? await monitor.readStatus(jobId) : await getJson(url);
      if (monitor && includeResult && snapshot.status === "done" && shouldContinue()) {
        snapshot = await monitor.readResult(jobId);
      }
    } catch (error) {
      if (!isGatewayFailure(error) || signal?.aborted || !shouldContinue()) throw error;
      // The transient message replaces the visible progress until the next good poll.
      previousStatus = undefined;
      onUpdate?.({
        job_id: jobId,
        status: "running",
        progress: { message: error.message || "" },
        error: null,
      });
      await sleep(intervalMs, signal);
      continue;
    }
    const statusKey = JSON.stringify([snapshot.status, snapshot.priority, snapshot.progress]);
    if (statusKey !== previousStatus) onUpdate?.(snapshot);
    previousStatus = statusKey;
    if (snapshot?.status === "done" || snapshot?.status === "failed" || snapshot?.status === "cancelled") {
      return snapshot;
    }
    if (signal?.aborted || !shouldContinue()) {
      return { ...snapshot, job_id: snapshot?.job_id || jobId, status: "detached" };
    }
    if (!monitor) await sleep(intervalMs, signal);
  }
}
