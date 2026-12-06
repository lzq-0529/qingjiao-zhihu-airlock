import React, { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { Eye, EyeOff } from "lucide-react";
import { BrandMark } from "../shared/brand-mark";
import { getJson } from "../app/api";
import { useAuth } from "../app/auth";
import { isGuest } from "../app/guest-trial.js";

export function LoginPage() {
  const { login, user, trial } = useAuth();
  const navigate = useNavigate();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [registrationOpen, setRegistrationOpen] = useState(true);
  const [sso, setSso] = useState(null);

  useEffect(() => {
    getJson("/api/auth/config")
      .then((data) => {
        setRegistrationOpen(Boolean(data.registration_open));
        setSso(data.sso || null);
      })
      .catch(() => {});
  }, []);

  useEffect(() => {
    // A guest came here on purpose to sign in; only members skip the form.
    if (user && !isGuest(user)) navigate("/redact", { replace: true });
  }, [user, navigate]);

  async function onSubmit(event) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      await login({ email, password });
      navigate("/redact", { replace: true });
    } catch (err) {
      setError(err.message || "登录失败");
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
          <h2>先脱敏，再问答</h2>
          <p>上传合同、文书与笔记，确认敏感字段后，用脱敏稿做摘要、改写与对外说明。账号互相隔离。</p>
          <ul>
            <li>本地处理，默认不把原文送上云</li>
            <li>识别结果可逐项确认与修改</li>
            <li>问答只引用脱敏稿与生成稿</li>
          </ul>
        </aside>
        <form className="auth-card" onSubmit={onSubmit}>
          <div className="auth-card-kicker">知乎黑客松 S3 · 免登录开放演示</div>
          <h1>登录或直接体验</h1>
          <p className="auth-lead">黑客松评审模式已默认免登录开放全部功能，可直接进入工作台。</p>
          <Link className="primary-action auth-submit" to="/redact" style={{ textDecoration: "none", justifyContent: "center", display: "inline-flex", marginBottom: 12 }}>
            免登录直接进入青椒脱敏工作台 →
          </Link>
          {sso?.enabled ? (
            <>
              <a className="primary-action auth-submit auth-sso" href={sso.login_path || "/api/auth/sso/login"}>
                {sso.display_name || "律所 OA 登录"}
              </a>
              <div className="auth-divider"><span>或使用本地账号</span></div>
            </>
          ) : null}
          <label>
            邮箱
            <input
              value={email}
              onChange={(event) => setEmail(event.target.value)}
              autoComplete="username"
              inputMode="email"
              placeholder="注册时填写的邮箱"
              required
            />
          </label>
          <label>
            密码
            <span className="auth-password">
              <input
                type={showPassword ? "text" : "password"}
                value={password}
                onChange={(event) => setPassword(event.target.value)}
                autoComplete="current-password"
                placeholder="请输入密码"
                required
              />
              <button type="button" className="auth-eye" onClick={() => setShowPassword((open) => !open)} aria-label={showPassword ? "隐藏密码" : "显示密码"}>
                {showPassword ? <EyeOff size={16} /> : <Eye size={16} />}
              </button>
            </span>
          </label>
          {error && <div className="auth-error">{error}</div>}
          <button className="primary-action auth-submit" type="submit" disabled={busy}>
            {busy ? "登录中…" : "进入工作台"}
          </button>
          {registrationOpen && (
            <div className="auth-foot">
              还没有账号？<Link to="/register">注册体验</Link>
              {trial?.enabled && (
                <>
                  <span aria-hidden="true"> · </span>
                  <Link to="/redact">先免登录试用</Link>
                </>
              )}
            </div>
          )}
        </form>
      </div>
    </div>
  );
}
