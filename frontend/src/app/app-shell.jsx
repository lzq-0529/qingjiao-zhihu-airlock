import React, { useCallback, useEffect, useRef, useState } from "react";
import { Navigate, NavLink, useLocation, useNavigate } from "react-router-dom";
import { Globe, LogOut, ShieldCheck } from "lucide-react";
import { LoginPage } from "../pages/login";
import { AccountGateProvider } from "./account-gate";
import { getJson, postJson } from "./api";
import { SITE_LABEL, SITE_URL } from "./site";
import { BrandMark } from "../shared/brand-mark";
import { useAuth } from "./auth";
import { SettingsPage } from "../pages/personal-settings";
import { RedactWorkbench } from "../pages/redact-workbench";
import { ZhihuAirlockPage } from "../pages/zhihu-airlock";
import { McpPrecheckPage } from "../pages/mcp-precheck";
import { WorkbenchActivityProvider, useWorkbenchActivity } from "../features/workbench/workbench-activity";
import { QueueNavHint } from "../features/documents/file-queue";
import { resetDocumentLibrary } from "../features/documents/document-library";

// Module-level promise cache prevents duplicate preload calls AND ensures route redirects
// never mark preloadReady=true while the initial preload-all request is still in flight.
const _preloadPromises = new Map();
const _preloadDoneUsers = new Set();

export function AppShell() {
  return (
    <AccountGateProvider>
      <ShellFrame />
    </AccountGateProvider>
  );
}

function ShellFrame() {
  const { user, logout, isGuest } = useAuth();
  const location = useLocation();
  const navigate = useNavigate();

  const isZhihu =
    location.pathname.startsWith("/chat") ||
    location.pathname.startsWith("/zhihu-audit") ||
    location.pathname.startsWith("/zhihu-pitfalls") ||
    location.pathname.startsWith("/zhihu-post");
  const isMcp = location.pathname.startsWith("/mcp-hub");
  const isPersonalSettings = location.pathname.startsWith("/settings");
  const isRedact = !isZhihu && !isMcp && !isPersonalSettings;

  const [zhihuStatus, setZhihuStatus] = useState(null);
  const [preloadingSamples, setPreloadingSamples] = useState(false);
  const [preloadReady, setPreloadReady] = useState(() => Boolean(user?.id && _preloadDoneUsers.has(user.id)));
  const [workbenchKey, setWorkbenchKey] = useState(0);
  const [selectedDocId, setSelectedDocId] = useState("");
  const [selectedFocus, setSelectedFocus] = useState("");
  const [shellToast, setShellToast] = useState("");
  const [zhihuAuditBg, setZhihuAuditBg] = useState({ running: false, elapsed: 0, unreadDone: false });

  const notify = useCallback((msg) => {
    setShellToast(msg);
    setTimeout(() => setShellToast((prev) => (prev === msg ? "" : prev)), 2800);
  }, []);

  // Pick up ?doc=<id> when coming from workbench "发给知乎直答"
  useEffect(() => {
    const params = new URLSearchParams(location.search);
    const docParam = params.get("doc");
    if (docParam) {
      setSelectedDocId(docParam);
    }
  }, [location.search]);

  useEffect(() => {
    getJson("/api/zhihu/status?include_quota=true")
      .then((data) => {
        setZhihuStatus(data || null);
        const params = new URLSearchParams(window.location.search);
        const oauthState = params.get("zhihu_oauth");
        if (oauthState === "ok") {
          const name = data?.oauth_profile?.name;
          notify(name ? `知乎账号已连接：${name}` : "知乎 OAuth 账号授权成功");
        } else if (oauthState === "error") {
          notify(params.get("reason") || "知乎 OAuth 授权未完成，您可直接免登录使用全部功能");
        }
      })
      .catch(() => {});
  }, [notify]);

  const handlePreloadAllSamples = useCallback(async () => {
    setPreloadingSamples(true);
    try {
      const res = await postJson("/api/zhihu/samples/preload-all", {});
      if (res?.preloaded) {
        resetDocumentLibrary();
        setWorkbenchKey((k) => k + 1);
      }
      if (res?.primary_document_id) {
        setSelectedDocId((prev) => prev || res.primary_document_id);
      }
      if (res?.recommended_focus) {
        setSelectedFocus((prev) => prev || res.recommended_focus);
      }
    } catch (err) {
      notify(`加载默认示例失败：${err?.message || "请重试"}`);
    } finally {
      setPreloadingSamples(false);
    }
  }, [notify]);

  // On a brand-new empty session, hold mounting RedactWorkbench until preload-all resolves
  // so it NEVER races into empty `示例文本.txt` draft in localStorage.
  useEffect(() => {
    if (!user?.id) return;
    if (_preloadDoneUsers.has(user.id)) {
      setPreloadReady(true);
      return;
    }
    let cancelled = false;
    setPreloadReady(false);
    let promise = _preloadPromises.get(user.id);
    if (!promise) {
      promise = postJson("/api/zhihu/samples/preload-all", {})
        .then((res) => {
          _preloadDoneUsers.add(user.id);
          return res;
        })
        .catch((err) => {
          _preloadPromises.delete(user.id);
          throw err;
        });
      _preloadPromises.set(user.id, promise);
    }
    promise
      .then((res) => {
        if (cancelled) return;
        if (res?.preloaded) {
          try {
            window.localStorage.removeItem("szzz.activeDocId");
            window.localStorage.removeItem(`szzz.activeDocId.${user.id}`);
          } catch {
            /* ignore */
          }
          resetDocumentLibrary();
          setWorkbenchKey((k) => k + 1);
        }
        if (res?.primary_document_id) {
          setSelectedDocId((prev) => prev || res.primary_document_id);
        }
        if (res?.recommended_focus) {
          setSelectedFocus((prev) => prev || res.recommended_focus);
        }
        setPreloadReady(true);
      })
      .catch(() => {
        if (!cancelled) setPreloadReady(true);
      });
    return () => {
      cancelled = true;
    };
  }, [user?.id]);

  useEffect(() => {
    if (isZhihu && zhihuAuditBg.unreadDone) {
      setZhihuAuditBg((prev) => (prev.unreadDone ? { ...prev, unreadDone: false } : prev));
    }
  }, [isZhihu, zhihuAuditBg.unreadDone]);

  const handleAuditBgChange = useCallback(
    (next) => {
      setZhihuAuditBg((prev) => ({
        running: Boolean(next.running),
        elapsed: Number(next.elapsed || 0),
        unreadDone: next.justFinished && !isZhihu ? true : next.running ? false : prev.unreadDone,
      }));
      if (next.justFinished && !isZhihu) {
        notify("知乎直答审单已完成，点击顶栏「知乎直答审单」查看还原报告");
      }
    },
    [isZhihu, notify]
  );

  useEffect(() => {
    document.documentElement.dataset.theme = "work";
    const section = isZhihu
      ? "知乎直答审单"
      : isMcp
        ? "MCP 发文体检"
        : isPersonalSettings
          ? "设置"
          : "文件脱敏";
    document.title = `${section} · 青椒智能脱敏：外贸涉密审单与合规出海AI`;
  }, [isZhihu, isMcp, isPersonalSettings]);

  if (location.pathname === "/") {
    return <Navigate to="/redact" replace />;
  }

  return (
    <WorkbenchActivityProvider>
      <div className={`app-frame ${isZhihu || isMcp ? "is-chat" : isPersonalSettings ? "is-settings" : "is-work"}`}>
        <header className="app-topbar">
          <div className="brand">
            <BrandMark size={30} />
            <div className="brand-copy">
              <strong>青椒智能脱敏</strong>
              <span>外贸涉密脱敏 · 知乎直答审单</span>
            </div>
          </div>

          <WorkspaceNav zhihuAuditBg={zhihuAuditBg} />

          <div className="app-user">
            <span
              className={`zhihu-live-dot ${zhihuStatus?.mode === "live" ? "is-live" : ""}`}
              title={
                zhihuStatus?.quota
                  ? `${zhihuStatus.hint || ""}｜直答剩余 ${zhihuStatus.quota.zhida_openai?.remaining ?? "-"}/${zhihuStatus.quota.zhida_openai?.total ?? "-"} · 搜索剩余 ${zhihuStatus.quota.zhihu_search?.remaining ?? "-"}/${zhihuStatus.quota.zhihu_search?.total ?? "-"}`
                  : zhihuStatus?.hint || ""
              }
            >
              <ShieldCheck size={14} />
              <span>{zhihuStatus?.mode === "live" ? "知乎 API 实时" : "离线演示"}</span>
            </span>

            {zhihuStatus?.oauth_configured && (
              zhihuStatus?.oauth_authorized ? (
                <button
                  type="button"
                  className="logout-btn"
                  title="点击断开知乎账号授权"
                  onClick={async () => {
                    await postJson("/api/zhihu/oauth/logout", {}).catch(() => {});
                    setZhihuStatus((prev) => (prev ? { ...prev, oauth_authorized: false, oauth_profile: null } : prev));
                    notify("已退出知乎 OAuth 授权");
                  }}
                >
                  <span>知乎：{zhihuStatus?.oauth_profile?.name || "已连接"}</span>
                </button>
              ) : (
                <a className="logout-btn" href="/api/zhihu/oauth/login" title="使用知乎 OAuth 2.0 账号授权">
                  <span>知乎登录</span>
                </a>
              )
            )}

            <a className="logout-btn site-link" href={SITE_URL} target="_blank" rel="noopener" title={SITE_URL}>
              <Globe size={15} />
              <span>{SITE_LABEL}</span>
            </a>

            {!isGuest && (
              <button
                type="button"
                className="logout-btn"
                onClick={async () => {
                  await logout();
                  navigate("/login", { replace: true });
                }}
              >
                <LogOut size={15} />
                <span>退出</span>
              </button>
            )}
          </div>
        </header>

        {shellToast && <div className="zhihu-shell-toast">{shellToast}</div>}

        <main className="workspace-stack" key={user?.id || "anonymous"}>
          <div className={`workspace-keep ${isRedact ? "is-active" : "is-idle"}`} aria-hidden={!isRedact}>
            {preloadReady ? (
              <RedactWorkbench key={workbenchKey} />
            ) : (
              <div className="auth-loading">
                <BrandMark size={34} />
                <p>正在载入 5 份已脱敏多格式示例（PDF / Word / Excel / PPT / TXT）…</p>
              </div>
            )}
          </div>
          <div className={`workspace-keep ${isZhihu ? "is-active" : "is-idle"}`} aria-hidden={!isZhihu}>
            <ZhihuAirlockPage
              isActive={isZhihu}
              zhihuStatus={zhihuStatus}
              preferredDocId={selectedDocId}
              preferredFocus={selectedFocus}
              onSelectDocId={setSelectedDocId}
              onRestoreSamples={handlePreloadAllSamples}
              onGoRedact={() => navigate("/redact")}
              onAuditBgChange={handleAuditBgChange}
              restoringSamples={preloadingSamples}
            />
          </div>
          <div className={`workspace-keep ${isMcp ? "is-active" : "is-idle"}`} aria-hidden={!isMcp}>
            <McpPrecheckPage />
          </div>
          <div className={`workspace-keep ${isPersonalSettings ? "is-active" : "is-idle"}`} aria-hidden={!isPersonalSettings}>
            <SettingsPage />
          </div>
        </main>
      </div>
    </WorkbenchActivityProvider>
  );
}

function WorkspaceNav({ zhihuAuditBg }) {
  const { activity } = useWorkbenchActivity();
  return (
    <nav className="workspace-switch" aria-label="工作区">
      <NavLink to="/redact" className={({ isActive }) => (isActive ? "active" : "")}>
        文件脱敏
        <QueueNavHint {...activity} />
      </NavLink>
      <NavLink
        to="/chat"
        className={({ isActive }) =>
          isActive || /^\/zhihu-/.test(window.location.pathname) ? "active" : ""
        }
      >
        <span>知乎直答审单</span>
        {zhihuAuditBg?.running ? (
          <span className="zhihu-nav-bg-pill is-running" title="知乎直答后台审单中，切页不中断">
            <span className="zhihu-nav-pulse" />
            {zhihuAuditBg.elapsed > 0 ? `${zhihuAuditBg.elapsed}s` : "审单中"}
          </span>
        ) : zhihuAuditBg?.unreadDone ? (
          <span className="zhihu-nav-bg-pill is-done" title="知乎直答审单已完成">
            完成
          </span>
        ) : null}
      </NavLink>
      <NavLink to="/mcp-hub" className={({ isActive }) => (isActive ? "active" : "")}>
        MCP 发文体检
      </NavLink>
      <NavLink to="/settings" className={({ isActive }) => (isActive ? "active" : "")}>
        设置
      </NavLink>
    </nav>
  );
}

export function RequireAuth({ children }) {
  const { user, loading, isGuest, startGuest } = useAuth();
  const [guestError, setGuestError] = useState("");
  const triedGuestRef = useRef(false);

  useEffect(() => {
    if (!loading && !user && !triedGuestRef.current) {
      triedGuestRef.current = true;
      startGuest().catch((err) => {
        setGuestError(err?.message || "访客体验模式初始化失败，请刷新重试。");
      });
    }
  }, [loading, user, startGuest]);

  if (loading || (!user && !guestError)) {
    return (
      <div className="auth-loading">
        <BrandMark size={36} />
        <p>正在启动青椒智能脱敏工作台…</p>
      </div>
    );
  }
  if (!user && guestError) {
    return <LoginPage />;
  }
  if (isGuest) {
    return children;
  }
  return children;
}

export function HomeRedirect() {
  return <Navigate to="/redact" replace />;
}
