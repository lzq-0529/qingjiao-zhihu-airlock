import React, { useCallback, useEffect, useRef, useState } from "react";
import { Navigate, NavLink, useLocation, useNavigate } from "react-router-dom";
import { ChevronDown, Globe, LogOut, ShieldCheck, Sparkles } from "lucide-react";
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

  const [samples, setSamples] = useState([]);
  const [zhihuStatus, setZhihuStatus] = useState(null);
  const [sampleMenuOpen, setSampleMenuOpen] = useState(false);
  const [loadingSampleId, setLoadingSampleId] = useState("");
  const [workbenchKey, setWorkbenchKey] = useState(0);
  const [selectedDocId, setSelectedDocId] = useState("");
  const [selectedFocus, setSelectedFocus] = useState("");
  const [shellToast, setShellToast] = useState("");
  const [zhihuAuditBg, setZhihuAuditBg] = useState({ running: false, elapsed: 0, unreadDone: false });
  const menuRef = useRef(null);
  const bootstrappedUserRef = useRef("");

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
    getJson("/api/zhihu/samples")
      .then((data) => setSamples(data?.samples || []))
      .catch(() => {});
    getJson("/api/zhihu/status")
      .then((data) => {
        setZhihuStatus(data || null);
        if (new URLSearchParams(window.location.search).get("zhihu_oauth") === "ok") {
          const name = data?.oauth_profile?.name;
          notify(name ? `知乎账号已连接：${name}` : "知乎 OAuth 账号授权成功");
        }
      })
      .catch(() => {});
  }, [notify]);

  // On a brand-new empty session, preload the cross-border OEM contract with highlights ready
  // so first-time visitors see real entity highlighting and can click "发给知乎直答" immediately.
  useEffect(() => {
    if (!user?.id || bootstrappedUserRef.current === user.id) return;
    bootstrappedUserRef.current = user.id;
    let cancelled = false;
    getJson("/api/zhihu/documents")
      .then(async (data) => {
        if (cancelled) return;
        const existing = data?.documents || [];
        if (existing.length > 0) {
          setSelectedDocId((prev) => prev || existing[0].id);
          return;
        }
        const loaded = await postJson("/api/zhihu/samples/crossborder-oem-contract/load", {});
        if (cancelled) return;
        resetDocumentLibrary();
        setWorkbenchKey((k) => k + 1);
        if (loaded?.document?.id) {
          setSelectedDocId(loaded.document.id);
        }
        if (loaded?.sample?.recommended_focus) {
          setSelectedFocus(loaded.sample.recommended_focus);
        }
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [user?.id]);

  useEffect(() => {
    function onDocClick(event) {
      if (menuRef.current && !menuRef.current.contains(event.target)) {
        setSampleMenuOpen(false);
      }
    }
    document.addEventListener("mousedown", onDocClick);
    return () => document.removeEventListener("mousedown", onDocClick);
  }, []);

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

  const handleLoadSample = useCallback(
    async (sampleId, { targetRoute = "/redact" } = {}) => {
      setLoadingSampleId(sampleId);
      setSampleMenuOpen(false);
      try {
        const res = await postJson(`/api/zhihu/samples/${encodeURIComponent(sampleId)}/load`, {});
        resetDocumentLibrary();
        setWorkbenchKey((k) => k + 1);
        if (res?.document?.id) {
          setSelectedDocId(res.document.id);
        }
        if (res?.sample?.recommended_focus) {
          setSelectedFocus(res.sample.recommended_focus);
        }
        notify(`已载入并脱敏：${res?.sample?.title || "示例文件"}`);
        if (targetRoute) {
          const dest =
            targetRoute === "/redact" && res?.document?.id
              ? `/redact?doc=${encodeURIComponent(res.document.id)}`
              : targetRoute;
          navigate(dest);
        }
      } catch (err) {
        notify(`载入示例失败：${err?.message || "请重试"}`);
      } finally {
        setLoadingSampleId("");
      }
    },
    [navigate, notify]
  );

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
            <div className="zhihu-sample-dropdown" ref={menuRef}>
              <button
                type="button"
                className="primary-action zhihu-top-cta"
                disabled={Boolean(loadingSampleId)}
                onClick={() => setSampleMenuOpen((v) => !v)}
              >
                <Sparkles size={14} />
                <span>{loadingSampleId ? "载入中…" : "示例合同"}</span>
                <ChevronDown size={14} />
              </button>
              {sampleMenuOpen && (
                <div className="zhihu-sample-menu">
                  <div className="zhihu-sample-menu-head">
                    <strong>五格式 × 三模式演示示例（涂黑 / 占位符 / 星号）</strong>
                    <span>PDF/PPT 默认涂黑 · Word/Excel 默认占位符 · TXT 默认星号，均零漏遮且支持直达知乎直答审单</span>
                  </div>
                  {samples.map((s) => (
                    <button
                      key={s.id}
                      type="button"
                      className="zhihu-sample-menu-item"
                      onClick={() => handleLoadSample(s.id, { targetRoute: isZhihu ? "/chat" : "/redact" })}
                    >
                      <div className="zhihu-sample-item-top">
                        <span className="zhihu-sample-badge">{s.category}</span>
                        <strong>{s.title}</strong>
                      </div>
                      <p>{s.description}</p>
                    </button>
                  ))}
                </div>
              )}
            </div>

            <span
              className={`zhihu-live-dot ${zhihuStatus?.mode === "live" ? "is-live" : ""}`}
              title={zhihuStatus?.hint || ""}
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

        <div className="workspace-stack" key={user?.id || "anonymous"}>
          <div className={`workspace-keep ${isRedact ? "is-active" : "is-idle"}`} aria-hidden={!isRedact}>
            <RedactWorkbench key={workbenchKey} />
          </div>
          <div className={`workspace-keep ${isZhihu ? "is-active" : "is-idle"}`} aria-hidden={!isZhihu}>
            <ZhihuAirlockPage
              isActive={isZhihu}
              samples={samples}
              zhihuStatus={zhihuStatus}
              preferredDocId={selectedDocId}
              preferredFocus={selectedFocus}
              onSelectDocId={setSelectedDocId}
              onLoadSample={(id) => handleLoadSample(id, { targetRoute: "/chat" })}
              onGoRedact={() => navigate("/redact")}
              onAuditBgChange={handleAuditBgChange}
              loadingSampleId={loadingSampleId}
            />
          </div>
          <div className={`workspace-keep ${isMcp ? "is-active" : "is-idle"}`} aria-hidden={!isMcp}>
            <McpPrecheckPage />
          </div>
          <div className={`workspace-keep ${isPersonalSettings ? "is-active" : "is-idle"}`} aria-hidden={!isPersonalSettings}>
            <SettingsPage />
          </div>
        </div>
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
