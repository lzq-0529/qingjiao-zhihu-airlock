import React, { useCallback, useEffect, useRef, useState } from "react";
import { Navigate, NavLink, useLocation, useNavigate } from "react-router-dom";
import { BookOpen, ChevronDown, FileText, Globe, LogOut, ShieldCheck, Sparkles, X } from "lucide-react";
import { LoginPage } from "../pages/login";
import { AccountGateProvider } from "./account-gate";
import { getJson, postJson } from "./api";
import { SITE_LABEL, SITE_URL } from "./site";
import { BrandMark } from "../shared/brand-mark";
import { useAuth } from "./auth";
import { ChatWorkspace } from "../pages/chat-workspace";
import { SettingsPage } from "../pages/personal-settings";
import { RedactWorkbench } from "../pages/redact-workbench";
import { ZhihuAirlockPage } from "../pages/zhihu-airlock";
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

  const isZhihuAudit = location.pathname.startsWith("/zhihu-audit");
  const isZhihuPitfalls = location.pathname.startsWith("/zhihu-pitfalls");
  const isZhihuPost = location.pathname.startsWith("/zhihu-post");
  const isZhihu = isZhihuAudit || isZhihuPitfalls || isZhihuPost;
  const isChat = location.pathname.startsWith("/chat");
  const isPersonalSettings = location.pathname.startsWith("/settings");
  const isRedact = !isZhihu && !isChat && !isPersonalSettings;

  const [samples, setSamples] = useState([]);
  const [zhihuStatus, setZhihuStatus] = useState(null);
  const [sampleMenuOpen, setSampleMenuOpen] = useState(false);
  const [loadingSampleId, setLoadingSampleId] = useState("");
  const [showGuide, setShowGuide] = useState(false);
  const [workbenchKey, setWorkbenchKey] = useState(0);
  const [selectedDocId, setSelectedDocId] = useState("");
  const [selectedFocus, setSelectedFocus] = useState("");
  const [shellToast, setShellToast] = useState("");
  const menuRef = useRef(null);

  const notify = useCallback((msg) => {
    setShellToast(msg);
    setTimeout(() => setShellToast((prev) => (prev === msg ? "" : prev)), 2800);
  }, []);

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
    document.documentElement.dataset.theme = "work";
    const section = isZhihuAudit
      ? "知乎直答审单"
      : isZhihuPitfalls
        ? "知乎避坑实录"
        : isZhihuPost
          ? "防开盒发知乎"
          : isPersonalSettings
            ? "设置"
            : isChat
              ? "智能问答"
              : "数据脱敏";
    document.title = `${section} · 青椒智能脱敏：外贸涉密审单与合规出海AI`;
  }, [isZhihuAudit, isZhihuPitfalls, isZhihuPost, isChat, isPersonalSettings]);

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
        notify(`已载入并本地脱敏：${res?.sample?.title || "跨境演示样稿"}`);
        if (targetRoute) {
          navigate(targetRoute);
        }
      } catch (err) {
        notify(`载入样稿失败：${err?.message || "请重试"}`);
      } finally {
        setLoadingSampleId("");
      }
    },
    [navigate, notify]
  );

  if (location.pathname === "/") {
    return <Navigate to="/redact" replace />;
  }

  const zhihuMode = isZhihuAudit ? "audit" : isZhihuPitfalls ? "pitfalls" : "post";

  return (
    <WorkbenchActivityProvider>
      <div className={`app-frame ${isChat || isZhihu ? "is-chat" : isPersonalSettings ? "is-settings" : "is-work"}`}>
        <header className="app-topbar">
          <div className="brand">
            <BrandMark size={32} />
            <div className="brand-copy">
              <strong>
                青椒智能脱敏
                <span className="zhihu-s3-tag">知乎黑客松 S3 · AI × 出海</span>
              </strong>
              <span>外贸涉密审单与合规出海 AI · 本地零泄漏气闸</span>
            </div>
          </div>

          <WorkspaceNav />

          <div className="app-user">
            <div className="zhihu-sample-dropdown" ref={menuRef}>
              <button
                type="button"
                className="primary-action zhihu-top-cta"
                disabled={Boolean(loadingSampleId)}
                onClick={() => setSampleMenuOpen((v) => !v)}
              >
                <Sparkles size={14} />
                <span>{loadingSampleId ? "脱敏载入中…" : "一键跨境样稿"}</span>
                <ChevronDown size={14} />
              </button>
              {sampleMenuOpen && (
                <div className="zhihu-sample-menu">
                  <div className="zhihu-sample-menu-head">
                    <strong>100% 虚构 S3 演示样稿（免登录直达）</strong>
                    <span>点选后自动走完整商业脱敏引擎并同步到知乎气闸</span>
                  </div>
                  {samples.map((s) => (
                    <button
                      key={s.id}
                      type="button"
                      className="zhihu-sample-menu-item"
                      onClick={() => handleLoadSample(s.id, { targetRoute: isZhihu ? location.pathname : "/redact" })}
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

            <button
              type="button"
              className="logout-btn"
              onClick={() => setShowGuide(true)}
            >
              <BookOpen size={15} />
              <span>评委 3 分钟导览</span>
            </button>

            <span
              className={`zhihu-live-dot ${zhihuStatus?.mode === "live" ? "is-live" : ""}`}
              title={zhihuStatus?.hint || ""}
            >
              <ShieldCheck size={14} />
              <span>{zhihuStatus?.mode === "live" ? "知乎 API 实时" : "免密钥演示"}</span>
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
          {isZhihu && (
            <div className="workspace-keep is-active">
              <ZhihuAirlockPage
                mode={zhihuMode}
                samples={samples}
                zhihuStatus={zhihuStatus}
                preferredDocId={selectedDocId}
                preferredFocus={selectedFocus}
                onSelectDocId={setSelectedDocId}
                onLoadSample={(id) => handleLoadSample(id, { targetRoute: location.pathname })}
                loadingSampleId={loadingSampleId}
              />
            </div>
          )}
          <div className={`workspace-keep ${isChat ? "is-active" : "is-idle"}`} aria-hidden={!isChat}>
            <ChatWorkspace />
          </div>
          <div className={`workspace-keep ${isPersonalSettings ? "is-active" : "is-idle"}`} aria-hidden={!isPersonalSettings}>
            <SettingsPage />
          </div>
        </div>

        {showGuide && (
          <div className="zhihu-modal-backdrop" onClick={() => setShowGuide(false)}>
            <div className="zhihu-modal" onClick={(e) => e.stopPropagation()}>
              <div className="zhihu-modal-head">
                <div>
                  <h2>评委 3 分钟极速体验导览（免登录 · 完整商业级引擎）</h2>
                  <p>支持 Word / Excel / PPT / PDF（含扫描件 OCR 与红章原位涂黑）+ 30+ 敏感字段 + 知乎开放平台闭环</p>
                </div>
                <button type="button" className="logout-btn" onClick={() => setShowGuide(false)}>
                  <X size={16} />
                </button>
              </div>
              <ol className="zhihu-guide-steps">
                <li>
                  <strong>0:00–0:40 体验商业级多格式本地脱敏工作台</strong>：点击「一键跨境样稿 → 跨境 OEM 供货合同（中英双语）」（或直接上传您自己的 Word / PDF / Excel 合同），体验四栏人机复核：原文高亮、同步占位符预览、按类型分组确认/排除、PDF 原位涂黑与印章识别。
                </li>
                <li>
                  <strong>0:40–1:40 核心高潮 · 知乎直答安全审单 + Fail-Closed 熔断</strong>：切到顶栏「知乎直答审单」，先点蓝色按钮验证「出境前 0 泄漏取证校验 → 知乎直答精准排雷 L/C 软条款与 GDPR 罚款 → 本地 1 秒精准还原真稿」；再点红色「模拟 AI 篡改熔断」亲眼看大模型篡改占位符时系统如何拦截脏合同！
                </li>
                <li>
                  <strong>1:40–2:20 知乎真实避坑实录（零隐私检索）</strong>：切到「知乎避坑实录」，系统自动抽取无隐私风险词匹配知乎高赞一线外贸/法务老手回答并跳回知乎原帖；若在搜索框误输入原合同客户名 <code>Nordlicht</code>，隐私气闸立即 <code>422</code> 拦截！
                </li>
                <li>
                  <strong>2:20–3:00 防开盒安全回流知乎社区</strong>：切到「防开盒发知乎」，一键把涉密合同转为自然可读的防开盒求助帖（附零泄漏审计签章与话题标签），解决专业从业者不敢在知乎晒真案例的社区痛点。
                </li>
              </ol>
              <div className="zhihu-modal-foot">
                <button
                  type="button"
                  className="primary-action"
                  onClick={() => {
                    setShowGuide(false);
                    handleLoadSample("crossborder-oem-contract", { targetRoute: "/redact" });
                  }}
                >
                  <FileText size={15} />
                  <span>立即载入「深圳智造 × 德国买家 OEM 合同」开始体验</span>
                </button>
              </div>
            </div>
          </div>
        )}
      </div>
    </WorkbenchActivityProvider>
  );
}

function WorkspaceNav() {
  const { activity } = useWorkbenchActivity();
  return (
    <nav className="workspace-switch" aria-label="工作区">
      <NavLink to="/redact" className={({ isActive }) => (isActive ? "active" : "")}>
        数据脱敏
        <QueueNavHint {...activity} />
      </NavLink>
      <NavLink to="/zhihu-audit" className={({ isActive }) => (isActive ? "active" : "")}>
        知乎直答审单
      </NavLink>
      <NavLink to="/zhihu-pitfalls" className={({ isActive }) => (isActive ? "active" : "")}>
        知乎避坑实录
      </NavLink>
      <NavLink to="/zhihu-post" className={({ isActive }) => (isActive ? "active" : "")}>
        防开盒发知乎
      </NavLink>
      <NavLink to="/settings" className={({ isActive }) => (isActive ? "active" : "")}>
        设置
      </NavLink>
    </nav>
  );
}

export function RequireAuth({ children }) {
  const { user, ready, trial, signedOut } = useAuth();
  if (!ready) return <div className="boot-screen">正在进入青椒跨境隐私工作台…</div>;
  if (!user) return trial?.enabled && !signedOut ? <TrialStarter /> : <LoginPage />;
  return children;
}

function TrialStarter() {
  const { startGuest } = useAuth();
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    startGuest().catch(() => setFailed(true));
  }, [startGuest]);
  return failed ? <LoginPage /> : <div className="boot-screen">正在进入青椒跨境隐私工作台…</div>;
}

export function HomeRedirect() {
  const { user, ready, trial } = useAuth();
  const navigate = useNavigate();
  useEffect(() => {
    if (!ready) return;
    navigate(user || trial?.enabled ? "/redact" : "/login", { replace: true });
  }, [ready, user, trial, navigate]);
  return <div className="boot-screen">正在进入青椒跨境隐私工作台…</div>;
}
