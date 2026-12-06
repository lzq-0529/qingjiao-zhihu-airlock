import test from "node:test";
import assert from "node:assert/strict";
import { httpFailureMessage, readErrorBody } from "./api.js";

test("a gateway HTML page never becomes the message shown to the reviewer", () => {
  const cloudflare = `<!DOCTYPE html><html><head><title>intimate-reveal.trycloudflare.com | 524</title>
    </head><body><h1>Error 524</h1><p>A timeout occurred</p></body></html>`;

  assert.equal(readErrorBody(cloudflare), "");
  assert.equal(
    httpFailureMessage(524, cloudflare),
    "服务端处理超时（超过网关时限），请稍后重试或减小文件"
  );
});

test("the server's own JSON message still wins", () => {
  assert.equal(
    httpFailureMessage(400, JSON.stringify({ error: "文件不能超过 40MB" })),
    "文件不能超过 40MB"
  );
  assert.equal(
    httpFailureMessage(409, JSON.stringify({ detail: "原文已发生变化，请重新识别。" })),
    "原文已发生变化，请重新识别。"
  );
});

test("validation lists collapse into one readable line", () => {
  const body = JSON.stringify({ detail: [{ msg: "字段列表过长" }, { msg: "缺少文件编号" }] });

  assert.equal(httpFailureMessage(422, body), "字段列表过长；缺少文件编号");
});

test("a short plain-text body is kept, a runaway one is trimmed", () => {
  assert.equal(readErrorBody("upstream closed"), "upstream closed");
  assert.equal(readErrorBody("x".repeat(500)).length, 201);
});

test("an empty body falls back to the status", () => {
  assert.equal(httpFailureMessage(502, ""), "网关错误，服务端没有正常应答");
  assert.equal(httpFailureMessage(418, ""), "请求失败（HTTP 418）");
});
