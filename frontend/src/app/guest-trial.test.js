import test from "node:test";
import assert from "node:assert/strict";

import {
  gateMessage,
  isAuthPage,
  isGuest,
  isDesktopRequired,
  isRegisterRequired,
  shouldStartTrial,
  trialNotice,
} from "./guest-trial.js";

const trial = { enabled: true, ttl_hours: 24, max_documents: 10, max_upload_mb: 20 };

test("only guest accounts count as guests", () => {
  assert.equal(isGuest({ role: "guest" }), true);
  assert.equal(isGuest({ role: "user" }), false);
  assert.equal(isGuest({ role: "admin" }), false);
  assert.equal(isGuest(null), false);
});

test("a trial starts on workbench pages for visitors without a session", () => {
  assert.equal(shouldStartTrial({ user: null, trial, pathname: "/redact" }), true);
  assert.equal(shouldStartTrial({ user: null, trial, pathname: "/" }), true);
  assert.equal(shouldStartTrial({ user: null, trial, pathname: "/chat" }), true);
});

test("no trial on the sign-in pages, for signed-in users, or when trial is off", () => {
  assert.equal(isAuthPage("/login"), true);
  assert.equal(shouldStartTrial({ user: null, trial, pathname: "/login" }), false);
  assert.equal(shouldStartTrial({ user: null, trial, pathname: "/register" }), false);
  assert.equal(shouldStartTrial({ user: { role: "user" }, trial, pathname: "/redact" }), false);
  assert.equal(shouldStartTrial({ user: null, trial: { enabled: false }, pathname: "/redact" }), false);
  assert.equal(shouldStartTrial({ user: null, trial: null, pathname: "/redact" }), false);
});

test("every gated action explains what registering unlocks", () => {
  for (const action of ["download", "archive", "restore", "chat"]) {
    assert.match(gateMessage(action), /^注册后即可/);
  }
  assert.match(gateMessage("unknown"), /注册或登录/);
});

test("the backend's register-required answer is recognised by status and header", () => {
  const headers = new Map([["x-szzz-register-required", "1"]]);
  assert.equal(isRegisterRequired(403, headers), true);
  assert.equal(isRegisterRequired(403, new Map()), false);
  assert.equal(isRegisterRequired(401, headers), false);
});

test("the trial notice states retention and limits", () => {
  const notice = trialNotice(trial);
  assert.match(notice, /24 小时/);
  assert.match(notice, /累计可上传或新建 10 份文件/);
  assert.match(notice, /删除不恢复额度/);
  assert.match(notice, /20MB/);
  assert.match(trialNotice({}), /24 小时/);
});

test("desktop prompt appears after the last successful upload and on a blocked upload", () => {
  const reached = new Map([["x-szzz-upload-limit-reached", "1"]]);
  const blocked = new Map([["x-szzz-desktop-required", "1"]]);
  assert.equal(isDesktopRequired(200, reached), true);
  assert.equal(isDesktopRequired(403, blocked), true);
  assert.equal(isDesktopRequired(200, new Map()), false);
  assert.equal(isDesktopRequired(500, reached), false);
  assert.equal(isDesktopRequired(200, blocked), false);
});
