// Try before registering: visitors work as a throwaway guest account and are asked
// to register only when they take a result away.

export const GUEST_ROLE = "guest";
export const REGISTER_REQUIRED_HEADER = "x-szzz-register-required";
export const REGISTER_REQUIRED_EVENT = "szzz:register-required";
export const DESKTOP_REQUIRED_HEADER = "x-szzz-desktop-required";
export const DESKTOP_REQUIRED_EVENT = "szzz:desktop-required";

const GATE_MESSAGES = {
  download: "注册后即可下载脱敏稿",
  archive: "注册后即可批量下载源文件和脱敏稿",
  restore: "注册后即可下载还原稿",
  chat: "注册后即可用智能问答处理脱敏稿",
};

export function isGuest(user) {
  return user?.role === GUEST_ROLE;
}

export function isAuthPage(pathname) {
  return pathname === "/login" || pathname === "/register";
}

// Only an actual visit to the workbench starts a trial; the sign-in pages stay forms.
export function shouldStartTrial({ user, trial, pathname }) {
  return !user && Boolean(trial?.enabled) && !isAuthPage(pathname);
}

export function gateMessage(action) {
  return GATE_MESSAGES[action] || "注册或登录后才能使用这个功能";
}

export function isRegisterRequired(status, headers) {
  return (status === 403 || status === 400) && headers?.get?.(REGISTER_REQUIRED_HEADER) === "1";
}

export function isDesktopRequired(status, headers) {
  return ((status === 403 || status === 400) && headers?.get?.(DESKTOP_REQUIRED_HEADER) === "1")
    || (status >= 200 && status < 300 && headers?.get?.("x-szzz-upload-limit-reached") === "1");
}

export function trialNotice(trial) {
  const hours = Number(trial?.ttl_hours) || 24;
  const maxDocs = Number(trial?.max_documents) || 3;
  const limits = [
    `文件保留 ${hours} 小时`,
    `累计可上传或新建 ${maxDocs} 份文件（删除不恢复额度）`,
    trial?.max_upload_mb ? `单个不超过 ${trial.max_upload_mb}MB` : "",
  ].filter(Boolean);
  return `访客试用中：${limits.join("，")}。注册后可下载已有文件的脱敏稿；继续上传请下载客户端。`;
}
