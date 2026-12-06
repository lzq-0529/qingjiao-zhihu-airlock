import test from "node:test";
import assert from "node:assert/strict";
import {
  cancelJob,
  errorFromJob,
  followJob,
  isGatewayFailure,
  isActiveJobConflict,
  isTokenConflict,
  jobProgressView,
  recognitionFailureDecision,
  startJob,
} from "./job-client.js";

test("starting a job posts the kind, document and the same payload", async () => {
  let seen;
  const queued = await startJob({
    postJson: async (path, body) => {
      seen = { path, body };
      return { job_id: "job-1", status: "queued" };
    },
    kind: "redact-xlsx",
    documentId: "doc-1",
    payload: { filename: "a.xlsx", document_id: "doc-1" },
  });
  assert.equal(queued.job_id, "job-1");
  assert.deepEqual(seen, {
    path: "/api/jobs",
    body: {
      kind: "redact-xlsx",
      document_id: "doc-1",
      payload: { filename: "a.xlsx", document_id: "doc-1" },
    },
  });
});

test("polling stops on done, failed and cancelled", async () => {
  for (const status of ["done", "failed", "cancelled"]) {
    let calls = 0;
    const snapshot = await followJob({
      jobId: "job-1",
      intervalMs: 0,
      getJson: async () => {
        calls += 1;
        return { job_id: "job-1", status, result: { ok: true }, error: status === "failed" ? { message: "失败" } : null };
      },
    });
    assert.equal(snapshot.status, status);
    assert.equal(calls, 1);
  }
});

test("a gateway blip while polling is not a recognition failure", async () => {
  let calls = 0;
  const snapshot = await followJob({
    jobId: "job-1",
    intervalMs: 0,
    getJson: async () => {
      calls += 1;
      if (calls === 1) {
        const error = new Error("网关错误，服务端没有正常应答");
        error.status = 502;
        throw error;
      }
      return { job_id: "job-1", status: "done", result: { redacted_text: "ok" }, error: null };
    },
  });
  assert.equal(calls, 2);
  assert.equal(snapshot.result.redacted_text, "ok");
  assert.equal(isGatewayFailure(Object.assign(new Error("超时"), { status: 504 })), true);
});

test("switching away keeps the in-flight poll and does not start another", async () => {
  let calls = 0;
  let open = true;
  const snapshot = await followJob({
    jobId: "job-1",
    intervalMs: 0,
    shouldContinue: () => open,
    getJson: async () => {
      calls += 1;
      open = false;
      return { job_id: "job-1", status: "running", progress: { current: 1, total: 4, message: "读取" } };
    },
  });
  assert.equal(calls, 1);
  assert.equal(snapshot.status, "detached");
});

test("progress uses the job current and total", () => {
  assert.deepEqual(jobProgressView({ current: 1, total: 4, message: "正在识别" }), {
    percent: 25,
    detail: "正在识别",
  });
  assert.deepEqual(jobProgressView({ message: "排队中" }), { percent: null, detail: "排队中" });
  assert.deepEqual(jobProgressView({ current: 0, total: 0 }), { percent: null, detail: "" });
  assert.deepEqual(jobProgressView({ current: 1, total: 0 }), { percent: null, detail: "" });
});

test("a completed pass never means the whole job is complete", () => {
  for (const phase of ["pages", "pdf_check", "pdf_ocr", "pdf_locate", "pdf_redact", "pdf_write", "saving", "reconcile"]) {
    assert.deepEqual(jobProgressView({ phase, current: 24, total: 24, message: "stage detail" }), {
      percent: null, detail: "stage detail",
    });
  }
  assert.equal(jobProgressView({ phase: "xlsx_write", current: 100, total: 100 }).percent, 99);
  assert.equal(jobProgressView({ current: 999, total: 1000 }).percent, 99);
  assert.equal(jobProgressView({ phase: "done", current: 100, total: 100 }).percent, 100);
});

test("a gateway message or a bare network error is transient, and HTTP 400 is stored", () => {
  assert.equal(isGatewayFailure(new Error("网关错误，服务端没有正常应答")), true);
  assert.equal(isGatewayFailure(new Error("服务暂时不可用")), true);
  assert.equal(isGatewayFailure(new Error("failed to fetch")), true);
  assert.equal(isGatewayFailure(new Error("ordinary failure")), false);
  assert.equal(isGatewayFailure({ message: "failed to fetch", status: 400 }), false);
  const exact = errorFromJob({ status: "failed", error: { code: "400", message: "bad request" } });
  assert.equal(exact.status, 400);
  const below = errorFromJob({ status: "failed", error: { code: "399", message: "nope" } });
  assert.equal(below.status, undefined);
});

test("an already-running job is ongoing rather than a recognition failure", () => {
  const conflict = Object.assign(new Error("该文件已有进行中的任务"), { status: 409 });
  assert.equal(isActiveJobConflict(conflict), true);
  assert.deepEqual(recognitionFailureDecision({ hasMap: false, error: conflict }), {
    stampError: false,
    revertType: false,
    toast: false,
    cancelled: false,
    ongoing: true,
  });
});

test("a stale snapshot's async HTTP status survives for the fresh-recognition fallback", () => {
  const error = errorFromJob({
    status: "failed",
    error: { code: "http", status: 409, message: "白名单、自定义类型或识别引擎配置已变化，请重新识别一次。" },
  });
  assert.equal(error.status, 409);
  assert.equal(isTokenConflict(error), false);
  assert.equal(isGatewayFailure(error), false);
});

test("a mapped document keeps its result unless the token was reused", () => {
  const gateway = Object.assign(new Error("网关超时，服务端处理时间过长"), { status: 504 });
  assert.deepEqual(recognitionFailureDecision({ hasMap: true, error: gateway }), {
    stampError: false,
    revertType: false,
    toast: true,
    cancelled: false,
  });
  const conflict = errorFromJob({
    status: "failed",
    error: { code: "conflict", message: "占位符 {{机构_0001}} 已对应其他原文，不能保存冲突映射。" },
  });
  assert.equal(isTokenConflict(conflict), true);
  assert.equal(recognitionFailureDecision({ hasMap: true, error: conflict }).revertType, true);
  assert.equal(recognitionFailureDecision({ hasMap: true, error: conflict }).stampError, false);
  const fresh = Object.assign(new Error("网关错误，服务端没有正常应答"), { status: 502 });
  assert.equal(recognitionFailureDecision({ hasMap: false, error: fresh }).stampError, true);
  assert.equal(recognitionFailureDecision({ hasMap: false, error: fresh }).toast, false);
});

test("cancel posts to the job cancel route", async () => {
  let seen;
  await cancelJob(async (path, body) => {
    seen = { path, body };
    return { job_id: "job 1", status: "cancelled" };
  }, "job 1");
  assert.deepEqual(seen, { path: "/api/jobs/job%201/cancel", body: {} });
});
