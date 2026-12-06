import React, { createContext, useCallback, useContext, useEffect, useRef, useState } from "react";
import { Check, Copy, Download, ExternalLink, Eye, EyeOff, KeyRound, ShieldCheck, X } from "lucide-react";
import { useAuth } from "./auth";
import { resetDocumentLibrary } from "../features/documents/document-library";
import { DESKTOP_REQUIRED_EVENT, gateMessage, REGISTER_REQUIRED_EVENT } from "./guest-trial.js";
import { PRICING_URL, SITE_EDITION } from "./site";
import { trackEvent } from "./visibility";

const AccountGateContext = createContext(null);

// Guests work freely; taking a result away opens this dialog, and the action that
// asked for an account runs as soon as the guest has registered.
export function AccountGateProvider({ children }) {
  const { isGuest } = useAuth();
  const [prompt, setPrompt] = useState(null);
  const [desktopModalOpen, setDesktopModalOpen] = useState(false);
  const [uploadLimit, setUploadLimit] = useState(3);
  const pendingRef = useRef(null);

  const requireAccount = useCallback(
    (action, run) => {
      if (!isGuest) {
        return run?.();
      }
      pendingRef.current = run || null;
      setPrompt({ action, mode: "register" });
    },
    [isGuest]
  );

  useEffect(() => {
    function onRegisterRequired() {
      pendingRef.current = null;
      setPrompt((current) => current || { action: "", mode: "register" });
    }
    function onDesktopRequired(event) {
      setUploadLimit(Number(event.detail?.limit) || 3);
      setDesktopModalOpen(true);
    }
    window.addEventListener(REGISTER_REQUIRED_EVENT, onRegisterRequired);
    window.addEventListener(DESKTOP_REQUIRED_EVENT, onDesktopRequired);
    return () => {
      window.removeEventListener(REGISTER_REQUIRED_EVENT, onRegisterRequired);
      window.removeEventListener(DESKTOP_REQUIRED_EVENT, onDesktopRequired);
    };
  }, []);

  function close() {
    pendingRef.current = null;
    setPrompt(null);
  }

  function finish({ continueAction }) {
    const run = pendingRef.current;
    pendingRef.current = null;
    setPrompt(null);
    if (continueAction && run) window.setTimeout(run, 0);
  }

  return (
    <AccountGateContext.Provider
      value={{
        requireAccount,
        openAccountDialog: (mode = "register") => setPrompt({ action: "", mode }),
        openDesktopUpgradeDialog: () => setDesktopModalOpen(true),
      }}
    >
      {children}
      {prompt && <AccountDialog prompt={prompt} onClose={close} onDone={finish} />}
      {desktopModalOpen && <DesktopUpgradeDialog limit={uploadLimit} onClose={() => setDesktopModalOpen(false)} />}
    </AccountGateContext.Provider>
  );
}

export function useAccountGate() {
  const value = useContext(AccountGateContext);
  // Outside the workbench shell (tests, sign-in pages) nothing is gated.
  return value || { requireAccount: (_action, run) => run?.(), openAccountDialog: () => {} };
}

function AccountDialog({ prompt, onClose, onDone }) {
  const { register, login } = useAuth();
  const [mode, setMode] = useState(prompt.mode);
  const [email, setEmail] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [password, setPassword] = useState("");
  const [marketingOptIn, setMarketingOptIn] = useState(false);
  const [showPassword, setShowPassword] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const registering = mode === "register";

  useEffect(() => {
    function onKeyDown(event) {
      if (event.key === "Escape" && !busy) {
        event.preventDefault();
        event.stopPropagation();
        onClose();
      }
    }
    window.addEventListener("keydown", onKeyDown, true);
    return () => window.removeEventListener("keydown", onKeyDown, true);
  }, [busy, onClose]);

  async function onSubmit(event) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      if (registering) {
        await register({ email, password, display_name: displayName, marketing_opt_in: marketingOptIn });
        trackEvent("signup");
        onDone({ continueAction: true });
      } else {
        const data = await login({ email, password });
        // Trial files moved into an existing account: the workbench reloads that
        // account's list, so the guest clicks the download again from there.
        resetDocumentLibrary();
        onDone({ continueAction: !data?.merged_documents });
      }
    } catch (err) {
      setError(err.message || (registering ? "注册失败" : "登录失败"));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="confirm-overlay account-gate-overlay" role="presentation" onClick={onClose}>
      <form
        className="confirm-card account-gate-card"
        role="dialog"
        aria-modal="true"
        aria-labelledby="account-gate-title"
        onClick={(event) => event.stopPropagation()}
        onSubmit={onSubmit}
      >
        <button type="button" className="account-gate-close" title="关闭" onClick={onClose}>
          <X size={16} />
        </button>
        <strong id="account-gate-title">{prompt.action ? gateMessage(prompt.action) : "注册或登录"}</strong>
        <p>
          {registering
            ? "试用期间上传和复核的文件会全部保留到新账号，注册完成后自动继续。"
            : "登录后，试用期间的文件会并入你的账号。"}
        </p>
        <div className="account-gate-tabs" role="tablist">
          <button
            type="button"
            role="tab"
            aria-selected={registering}
            className={registering ? "active" : ""}
            onClick={() => {
              setMode("register");
              setError("");
            }}
          >
            注册新账号
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={!registering}
            className={!registering ? "active" : ""}
            onClick={() => {
              setMode("login");
              setError("");
            }}
          >
            已有账号登录
          </button>
        </div>
        <label>
          邮箱
          <input
            type={registering ? "email" : "text"}
            value={email}
            onChange={(event) => setEmail(event.target.value)}
            autoComplete={registering ? "email" : "username"}
            inputMode="email"
            placeholder={registering ? "name@example.com，用于登录" : "注册时填写的邮箱"}
            required
            autoFocus
          />
        </label>
        {registering && (
          <label>
            显示名
            <input value={displayName} onChange={(event) => setDisplayName(event.target.value)} placeholder="可选，用于顶栏展示" />
          </label>
        )}
        <label>
          密码
          <span className="auth-password">
            <input
              type={showPassword ? "text" : "password"}
              value={password}
              onChange={(event) => setPassword(event.target.value)}
              autoComplete={registering ? "new-password" : "current-password"}
              placeholder={registering ? "至少 6 位" : "请输入密码"}
              required
              minLength={6}
            />
            <button type="button" className="auth-eye" onClick={() => setShowPassword((open) => !open)} aria-label={showPassword ? "隐藏密码" : "显示密码"}>
              {showPassword ? <EyeOff size={16} /> : <Eye size={16} />}
            </button>
          </span>
        </label>
        {registering && (
          <label className="inline-check auth-opt-in">
            <input type="checkbox" checked={marketingOptIn} onChange={(event) => setMarketingOptIn(event.target.checked)} />
            <span>接收产品更新和优惠邮件（可随时退订）</span>
          </label>
        )}
        {error && <div className="auth-error">{error}</div>}
        <div className="confirm-actions">
          <button type="button" onClick={onClose} disabled={busy}>
            继续试用
          </button>
          <button type="submit" className="primary-action" disabled={busy}>
            {busy ? "请稍候…" : registering ? "注册并继续" : "登录"}
          </button>
        </div>
      </form>
    </div>
  );
}

function DesktopUpgradeDialog({ limit = 3, onClose }) {
  const [trialCode, setTrialCode] = useState("");
  const [claiming, setClaiming] = useState(false);
  const [copiedKey, setCopiedKey] = useState("");
  const pricingUrl = PRICING_URL;

  useEffect(() => {
    function onKeyDown(event) {
      if (event.key === "Escape") {
        event.preventDefault();
        event.stopPropagation();
        onClose();
      }
    }
    window.addEventListener("keydown", onKeyDown, true);
    return () => window.removeEventListener("keydown", onKeyDown, true);
  }, [onClose]);

  async function claimFreeCode() {
    if (claiming) return;
    setClaiming(true);
    try {
      const resp = await fetch("/api/licensing/claim-trial", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ edition: SITE_EDITION, source: "workbench_limit_modal" }),
      });
      const data = await resp.json().catch(() => ({}));
      if (data.code) {
        setTrialCode(data.code);
      }
    } catch {
      /* ignore */
    } finally {
      setClaiming(false);
    }
  }

  useEffect(() => {
    claimFreeCode();
  }, []);

  function copyText(key, val) {
    if (!val) return;
    navigator.clipboard?.writeText(val).then(() => {
      setCopiedKey(key);
      window.setTimeout(() => setCopiedKey(""), 2000);
    });
  }

  return (
    <div className="confirm-overlay account-gate-overlay" role="presentation" onClick={onClose}>
      <div
        className="confirm-card account-gate-card"
        role="dialog"
        aria-modal="true"
        aria-labelledby="desktop-upgrade-title"
        style={{ width: "min(560px, 94vw)", maxWidth: 560 }}
        onClick={(event) => event.stopPropagation()}
      >
        <button type="button" className="account-gate-close" title="关闭" onClick={onClose}>
          <X size={16} />
        </button>
        <div style={{ display: "flex", alignItems: "center", gap: 8, color: "#15803d", fontSize: 13, fontWeight: 600 }}>
          <ShieldCheck size={16} />
          <span>在线体验版限额提示 · 推荐升级本机离线桌面版</span>
        </div>
        <strong id="desktop-upgrade-title" style={{ fontSize: 18, marginTop: 4 }}>
          已使用 {limit} 份文件额度，下载客户端继续使用
        </strong>
        <p style={{ margin: "4px 0 12px", color: "#475569", lineHeight: 1.55 }}>
          在线体验额度已用完，上传和新建文本共用额度，删除文件不会恢复次数。已有文件仍可查看和继续处理，登录后可下载结果。下载<strong>青椒智能脱敏客户端</strong>，继续上传更多文件并使用本地批量脱敏。
        </p>

        <div style={{ display: "grid", gridTemplateColumns: "repeat(3, 1fr)", gap: 8, marginBottom: 14 }}>
          <a
            href="/d/win-x64?src=workbench-limit"
            className="primary-action"
            style={{ display: "flex", flexDirection: "column", alignItems: "center", justifyContent: "center", padding: "10px 8px", textDecoration: "none", borderRadius: 10, gap: 2 }}
          >
            <span style={{ display: "flex", alignItems: "center", gap: 5, fontWeight: 700, fontSize: 13.5 }}>
              <Download size={14} /> Windows 版
            </span>
            <small style={{ fontSize: 11, color: "#dbe3ee" }}>Win 10 / 11 (64位)</small>
          </a>
          <a
            href="/d/mac-arm64?src=workbench-limit"
            className="primary-action"
            style={{ display: "flex", flexDirection: "column", alignItems: "center", justifyContent: "center", padding: "10px 8px", textDecoration: "none", borderRadius: 10, gap: 2 }}
          >
            <span style={{ display: "flex", alignItems: "center", gap: 5, fontWeight: 700, fontSize: 13.5 }}>
              <Download size={14} /> Mac (M芯片)
            </span>
            <small style={{ fontSize: 11, color: "#dbe3ee" }}>Apple M1-M4</small>
          </a>
          <a
            href="/d/mac-x64?src=workbench-limit"
            className="primary-action"
            style={{ display: "flex", flexDirection: "column", alignItems: "center", justifyContent: "center", padding: "10px 8px", textDecoration: "none", borderRadius: 10, gap: 2 }}
          >
            <span style={{ display: "flex", alignItems: "center", gap: 5, fontWeight: 700, fontSize: 13.5 }}>
              <Download size={14} /> Mac (Intel)
            </span>
            <small style={{ fontSize: 11, color: "#dbe3ee" }}>Intel 处理器</small>
          </a>
        </div>

        <div style={{ background: "#f0fdf4", border: "1px solid #86efac", borderRadius: 10, padding: "12px 14px", marginBottom: 12 }}>
          <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8, marginBottom: 6 }}>
            <span style={{ display: "flex", alignItems: "center", gap: 6, fontWeight: 700, color: "#14532d", fontSize: 13.5 }}>
              <KeyRound size={15} />
              您的专属 7 天全功能免费体验激活码（一机一码）
            </span>
            <a
              href={pricingUrl}
              target="_blank"
              rel="noreferrer"
              style={{ fontSize: 12.5, color: "#15803d", display: "inline-flex", alignItems: "center", gap: 4, textDecoration: "none", fontWeight: 600 }}
            >
              官网价格与购买 <ExternalLink size={12} />
            </a>
          </div>
          <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", background: "#fff", border: "1px solid #bbf7d0", borderRadius: 8, padding: "8px 12px", gap: 8 }}>
            <code style={{ fontSize: 15.5, fontWeight: 700, color: "#0f172a", letterSpacing: "0.04em" }}>
              {trialCode || (claiming ? "正在生成免费体验激活码…" : "点击右侧按钮免费领取")}
            </code>
            {trialCode ? (
              <button
                type="button"
                onClick={() => copyText("code", trialCode)}
                style={{ padding: "5px 10px", fontSize: 12.5, borderRadius: 6, border: "1px solid #16a34a", background: "#16a34a", color: "#fff", cursor: "pointer", display: "inline-flex", alignItems: "center", gap: 4 }}
              >
                {copiedKey === "code" ? <Check size={13} /> : <Copy size={13} />}
                {copiedKey === "code" ? "已复制" : "复制激活码"}
              </button>
            ) : (
              <button
                type="button"
                onClick={claimFreeCode}
                disabled={claiming}
                style={{ padding: "5px 10px", fontSize: 12.5, borderRadius: 6, border: "1px solid #16a34a", background: "#16a34a", color: "#fff", cursor: "pointer" }}
              >
                免费领取
              </button>
            )}
          </div>
        </div>

        <div className="confirm-actions">
          <button type="button" onClick={onClose}>
            返回查看已处理文件
          </button>
          <a
            href={pricingUrl}
            target="_blank"
            rel="noreferrer"
            className="primary-action"
            style={{ textDecoration: "none", display: "inline-flex", alignItems: "center", gap: 6 }}
          >
            前往官网价格与下载页 <ExternalLink size={14} />
          </a>
        </div>
      </div>
    </div>
  );
}
