import React, { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { Eye, EyeOff } from "lucide-react";
import { BrandMark } from "../shared/brand-mark";
import { useAuth } from "../app/auth";
import { isGuest } from "../app/guest-trial.js";
import { trackEvent } from "../app/visibility";

export function RegisterPage() {
  const { register, user } = useAuth();
  const navigate = useNavigate();
  const [email, setEmail] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [password, setPassword] = useState("");
  const [marketingOptIn, setMarketingOptIn] = useState(false);
  const [showPassword, setShowPassword] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    // Registering from a guest session converts it; only members skip the form.
    if (user && !isGuest(user)) navigate("/redact", { replace: true });
  }, [user, navigate]);

  async function onSubmit(event) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      await register({ email, password, display_name: displayName, marketing_opt_in: marketingOptIn });
      trackEvent("signup");
      navigate("/redact", { replace: true });
    } catch (err) {
      setError(err.message || "注册失败");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="auth-page">
      <div className="auth-stage">
        <aside className="auth-aside">
          <div className="auth-aside-brand">
            <BrandMark size={32} />
            <strong>青椒智能脱敏</strong>
          </div>
          <h2>创建你的工作台账号</h2>
          <p>注册后即可上传文件、确认脱敏结果，并在智能问答里引用自己的脱敏稿。</p>
          <ul>
            <li>文件与会话仅本人可见</li>
            <li>支持批量处理与映射还原</li>
            <li>超管统一配置问答模型</li>
          </ul>
        </aside>
        <form className="auth-card" onSubmit={onSubmit}>
          <div className="auth-card-kicker">新用户</div>
          <h1>注册</h1>
          <p className="auth-lead">创建账号后即可开始脱敏与问答闭环。</p>
          <label>
            邮箱
            <input
              type="email"
              value={email}
              onChange={(event) => setEmail(event.target.value)}
              autoComplete="email"
              placeholder="name@example.com，用于登录"
              required
            />
          </label>
          <label>
            显示名
            <input
              value={displayName}
              onChange={(event) => setDisplayName(event.target.value)}
              placeholder="可选，用于顶栏展示"
            />
          </label>
          <label>
            密码
            <span className="auth-password">
              <input
                type={showPassword ? "text" : "password"}
                value={password}
                onChange={(event) => setPassword(event.target.value)}
                placeholder="至少 6 位"
                required
                minLength={6}
              />
              <button type="button" className="auth-eye" onClick={() => setShowPassword((open) => !open)} aria-label={showPassword ? "隐藏密码" : "显示密码"}>
                {showPassword ? <EyeOff size={16} /> : <Eye size={16} />}
              </button>
            </span>
          </label>
          <label className="inline-check auth-opt-in">
            <input type="checkbox" checked={marketingOptIn} onChange={(event) => setMarketingOptIn(event.target.checked)} />
            <span>接收产品更新和优惠邮件（可随时退订）</span>
          </label>
          {error && <div className="auth-error">{error}</div>}
          <button className="primary-action auth-submit" type="submit" disabled={busy}>
            {busy ? "创建中…" : "创建账号"}
          </button>
          <div className="auth-foot">
            已有账号？<Link to="/login">返回登录</Link>
          </div>
        </form>
      </div>
    </div>
  );
}
