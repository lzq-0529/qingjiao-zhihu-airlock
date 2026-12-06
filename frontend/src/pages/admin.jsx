import React, { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Navigate } from "react-router-dom";
import {
  Check,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  ClipboardList,
  Download,
  FileScan,
  KeyRound,
  Shield,
  UserPlus,
  Users,
  X,
} from "lucide-react";
import { ModelMark } from "../shared/model-mark";
import { getJson, postJson } from "../app/api";
import { useAuth } from "../app/auth";

const ACCOUNTS_PAGE_SIZE = 8;
const AUDIT_PAGE_SIZE = 12;
const ROLE_OPTIONS = [
  { value: "user", label: "普通用户" },
  { value: "admin", label: "超管" },
];

function AdminSelect({ value, onChange, options, disabled, className }) {
  const [open, setOpen] = useState(false);
  const rootRef = useRef(null);
  const menuRef = useRef(null);
  const [menuStyle, setMenuStyle] = useState({});
  const current = options.find((item) => item.value === value);

  function placeMenu() {
    const box = rootRef.current?.getBoundingClientRect();
    if (!box) return;
    const width = Math.max(box.width, 148);
    const left = Math.min(box.left, window.innerWidth - width - 8);
    const spaceBelow = window.innerHeight - box.bottom;
    const openUp = spaceBelow < 240 && box.top > spaceBelow;
    setMenuStyle({
      position: "fixed",
      left: Math.max(8, left),
      width,
      zIndex: 90,
      ...(openUp ? { bottom: window.innerHeight - box.top + 6 } : { top: box.bottom + 6 }),
    });
  }

  useEffect(() => {
    if (!open) return undefined;
    placeMenu();
    function onPointerDown(event) {
      if (rootRef.current?.contains(event.target) || menuRef.current?.contains(event.target)) return;
      setOpen(false);
    }
    function onKeyDown(event) {
      if (event.key === "Escape") setOpen(false);
    }
    function onReposition() {
      placeMenu();
    }
    document.addEventListener("mousedown", onPointerDown);
    window.addEventListener("keydown", onKeyDown);
    window.addEventListener("resize", onReposition);
    window.addEventListener("scroll", onReposition, true);
    return () => {
      document.removeEventListener("mousedown", onPointerDown);
      window.removeEventListener("keydown", onKeyDown);
      window.removeEventListener("resize", onReposition);
      window.removeEventListener("scroll", onReposition, true);
    };
  }, [open]);

  return (
    <div className={`admin-select${open ? " is-open" : ""}${className ? ` ${className}` : ""}`} ref={rootRef}>
      <button
        type="button"
        className="admin-select-trigger"
        disabled={disabled}
        aria-expanded={open}
        onClick={() => setOpen((currentOpen) => !currentOpen)}
      >
        <span>{current?.label || "请选择"}</span>
        <ChevronDown size={13} />
      </button>
      {open &&
        createPortal(
          <div className="admin-select-menu" ref={menuRef} style={menuStyle} role="listbox">
            {options.map((item) => (
              <button
                key={item.value}
                type="button"
                role="option"
                aria-selected={item.value === value}
                className={item.value === value ? "active" : ""}
                disabled={item.disabled}
                onClick={() => {
                  if (item.disabled) return;
                  onChange(item.value);
                  setOpen(false);
                }}
              >
                <Check size={13} />
                <span>{item.label}</span>
              </button>
            ))}
          </div>,
          document.body
        )}
    </div>
  );
}

export function isSuperAdmin(user) {
  return user?.role === "admin";
}

export function AdminPage() {
  const { user } = useAuth();
  const [users, setUsers] = useState([]);
  const [audit, setAudit] = useState([]);
  const [settings, setSettings] = useState(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  async function refresh() {
    const [userData, settingData, auditData] = await Promise.all([
      getJson("/api/admin/users"),
      getJson("/api/admin/settings"),
      getJson("/api/admin/audit"),
    ]);
    setUsers(userData.items || []);
    setSettings(settingData);
    setAudit(auditData.items || []);
  }

  useEffect(() => {
    if (!isSuperAdmin(user)) return;
    refresh().catch((err) => setError(err.message || "加载管理数据失败"));
  }, [user]);

  if (!isSuperAdmin(user)) {
    return <Navigate to="/redact" replace />;
  }

  return (
    <div className="admin-workspace">
      <div className="admin-hero">
        <div>
          <div className="admin-kicker">仅超管可见</div>
          <h1>系统管理</h1>
          <p>配置全站问答模型、文档解析引擎、开放注册，以及账号启用、权限与密码重置。</p>
        </div>
        <div className="admin-stat-strip">
          <div>
            <strong>{users.length}</strong>
            <span>账号数</span>
          </div>
          <div>
            <strong>{users.filter((item) => item.role === "admin").length}</strong>
            <span>超管数</span>
          </div>
          <div>
            <strong>{settings?.configured ? "已接入" : "未配置"}</strong>
            <span>问答模型</span>
          </div>
          <div>
            <strong>{parseEngineLabel(settings)}</strong>
            <span>文档解析</span>
          </div>
        </div>
      </div>
      {error && <div className="admin-banner error">{error}</div>}
      {notice && <div className="admin-banner">{notice}</div>}
      <div className="admin-grid">
        <ModelCard settings={settings} onSaved={refresh} onNotice={setNotice} onError={setError} />
        <ParseCard settings={settings} onSaved={refresh} onNotice={setNotice} onError={setError} />
        <div className="admin-split-row">
          <AccountsCard users={users} currentId={user.id} onSaved={refresh} onNotice={setNotice} onError={setError} />
          <AuditCard items={audit} users={users} />
        </div>
      </div>
    </div>
  );
}

function ModelCard({ settings, onSaved, onNotice, onError }) {
  const [model, setModel] = useState("");
  const [agnesApiKey, setAgnesApiKey] = useState("");
  const [agnesBaseUrl, setAgnesBaseUrl] = useState("");
  const [registrationOpen, setRegistrationOpen] = useState(true);
  const [busy, setBusy] = useState(false);
  const catalog = settings?.models || [];

  useEffect(() => {
    if (!settings) return;
    setModel(settings.model || "");
    setAgnesBaseUrl(settings.agnes_base_url || "");
    setRegistrationOpen(Boolean(settings.registration_open));
  }, [settings]);

  async function save() {
    setBusy(true);
    onError("");
    try {
      const payload = { model, agnes_base_url: agnesBaseUrl, registration_open: registrationOpen };
      if (agnesApiKey.trim()) payload.agnes_api_key = agnesApiKey.trim();
      await postJson("/api/admin/settings", payload);
      setAgnesApiKey("");
      onNotice("模型与站点设置已保存");
      onSaved();
    } catch (err) {
      onError(err.message || "保存失败");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="admin-card">
      <div className="admin-card-head">
        <div className="admin-card-icon">
          <KeyRound size={18} />
        </div>
        <div>
          <h2>模型配置</h2>
          <small>智能问答使用 Agnes 3.0 Flash（免费，每分钟有调用次数上限）</small>
        </div>
      </div>
      <div className="model-catalog">
        <div className="model-catalog-label">可选模型</div>
        <div className="model-catalog-list">
          {catalog.map((item) => (
            <button
              key={item.id}
              type="button"
              className={`${model === item.id ? "model-option active" : "model-option"}${item.available ? "" : " is-unavailable"}`}
              disabled={!item.available}
              onClick={() => {
                if (item.available) setModel(item.id);
              }}
            >
              <ModelMark id={item.id} mark={item.mark} />
              <span className="model-copy">
                <strong>{item.name}</strong>
                <small>{item.id}</small>
              </span>
              <span className={`model-badge ${item.available ? "is-ready" : "is-down"}`}>
                {item.status || item.badge || "不可用"}
              </span>
            </button>
          ))}
        </div>
      </div>
      <label>
        默认模型
        <AdminSelect
          value={model}
          onChange={setModel}
          options={catalog.map((item) => ({
            value: item.id,
            label: `${item.name}（${item.status || item.badge || item.id}）`,
            disabled: !item.available,
          }))}
        />
      </label>
      <label>
        Agnes AI API Key
        <input
          type="password" autoComplete="new-password"
          value={agnesApiKey}
          onChange={(event) => setAgnesApiKey(event.target.value)}
          placeholder={settings?.agnes_configured ? "已配置，留空则不改" : "从 Agnes 控制台复制的密钥"}
        />
        <small className="field-hint">密钥只保存在服务器，不会回显。国内站和海外站的密钥不通用。</small>
      </label>
      <label>
        Agnes AI Base URL
        <input
          value={agnesBaseUrl}
          onChange={(event) => setAgnesBaseUrl(event.target.value)}
          placeholder="https://api.agnes-ai.cn/v1"
        />
      </label>
      <div className="admin-toggles">
        <label className="switch-row">
          <input type="checkbox" checked={registrationOpen} onChange={(event) => setRegistrationOpen(event.target.checked)} />
          <span>开放用户自助注册</span>
        </label>
      </div>
      <p className={settings?.configured ? "admin-status ok" : "admin-status warn"}>
        {settings?.configured
          ? `当前默认 ${settings.model || "已接入"}${settings.agnes_base_url ? ` · ${settings.agnes_base_url}` : ""}`
          : "尚未配置密钥，问答不可用"}
      </p>
      <div className="admin-card-actions">
        <button type="button" className="primary-action" disabled={busy} onClick={save}>
          {busy ? "保存中…" : "保存模型设置"}
        </button>
      </div>
    </section>
  );
}

function parseEngineLabel(settings) {
  if (settings?.ocr_engine === "mineru") return settings?.mineru_configured ? "MinerU" : "待填 Key";
  if (settings?.ocr_engine === "paddleocr_api") return settings?.paddleocr_configured ? "PaddleOCR API" : "待填 Key";
  return "本机 OCR";
}

function ParseCard({ settings, onSaved, onNotice, onError }) {
  const engines = settings?.ocr_engines || [
    { id: "paddleocr", name: "本机 PaddleOCR", hint: "轻量本地模型，不用填 Key，精度一般" },
    { id: "paddleocr_api", name: "PaddleOCR 官方 API", hint: "官网同款，填写 AI Studio Access Token" },
    { id: "mineru", name: "MinerU 官方 API", hint: "管理员填写 Token 后走官方接口" },
  ];
  const paddleModels = settings?.paddleocr_models || ["PaddleOCR-VL-1.6", "PaddleOCR-VL-1.5", "PP-OCRv6"];
  const nerModel = settings?.ner_engines?.[0] || {
    id: "ernie",
    name: "ELECTRA 本地模型",
    hint: "人名、机构、地址、职位、法规、项目等 10 类，可识别嵌套",
  };
  const [engine, setEngine] = useState("paddleocr");
  const [mineruToken, setMineruToken] = useState("");
  const [mineruBaseUrl, setMineruBaseUrl] = useState("https://mineru.net");
  const [mineruModel, setMineruModel] = useState("vlm");
  const [paddleToken, setPaddleToken] = useState("");
  const [paddleBaseUrl, setPaddleBaseUrl] = useState("https://paddleocr.aistudio-app.com");
  const [paddleModel, setPaddleModel] = useState("PaddleOCR-VL-1.6");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!settings) return;
    setEngine(settings.ocr_engine || "paddleocr");
    setMineruBaseUrl(settings.mineru_base_url || "https://mineru.net");
    setMineruModel(settings.mineru_model || "vlm");
    setPaddleBaseUrl(settings.paddleocr_base_url || "https://paddleocr.aistudio-app.com");
    setPaddleModel(settings.paddleocr_model || "PaddleOCR-VL-1.6");
  }, [settings]);

  async function save() {
    setBusy(true);
    onError("");
    try {
      const payload = {
        ocr_engine: engine,
        mineru_base_url: mineruBaseUrl,
        mineru_model: mineruModel,
        paddleocr_base_url: paddleBaseUrl,
        paddleocr_model: paddleModel,
      };
      if (mineruToken.trim()) payload.mineru_token = mineruToken.trim();
      if (paddleToken.trim()) payload.paddleocr_token = paddleToken.trim();
      await postJson("/api/admin/settings", payload);
      setMineruToken("");
      setPaddleToken("");
      onNotice("文档解析与实体识别设置已保存");
      onSaved();
    } catch (err) {
      onError(err.message || "保存失败");
    } finally {
      setBusy(false);
    }
  }

  const mineruReady = Boolean(settings?.mineru_configured);
  const paddleReady = Boolean(settings?.paddleocr_configured);
  const statusOk =
    engine === "paddleocr"
    || engine === "rapidocr"
    || (engine === "mineru" && mineruReady)
    || (engine === "paddleocr_api" && paddleReady);

  return (
    <section className="admin-card">
      <div className="admin-card-head">
        <div className="admin-card-icon">
          <FileScan size={18} />
        </div>
        <div>
          <h2>文档解析与实体识别</h2>
          <small>扫描件 OCR、版面还原和增强实体模型，全站用户共用</small>
        </div>
      </div>
      <div className="model-catalog">
        <div className="model-catalog-label">解析引擎</div>
        <div className="model-catalog-list">
          {engines.map((item) => (
            <button
              key={item.id}
              type="button"
              className={engine === item.id ? "model-option active" : "model-option"}
              onClick={() => setEngine(item.id)}
            >
              <span className="model-copy">
                <strong>{item.name}</strong>
                <small>{item.hint || item.id}</small>
              </span>
            </button>
          ))}
        </div>
      </div>
      {engine === "paddleocr_api" && (
        <>
          <label>
            AI Studio Access Token
            <input
              type="password" autoComplete="new-password"
              value={paddleToken}
              onChange={(event) => setPaddleToken(event.target.value)}
              placeholder={paddleReady ? "已配置，留空则不改" : "在 AI Studio 复制 Access Token"}
            />
          </label>
          <label>
            Base URL
            <input
              value={paddleBaseUrl}
              onChange={(event) => setPaddleBaseUrl(event.target.value)}
              placeholder="https://paddleocr.aistudio-app.com"
            />
          </label>
          <label>
            模型
            <AdminSelect
              value={paddleModel}
              onChange={setPaddleModel}
              options={paddleModels.map((item) => ({
                value: item,
                label: item === "PaddleOCR-VL-1.6" ? "PaddleOCR-VL-1.6（官网文档解析，推荐）" : item,
              }))}
            />
          </label>
          <small className="admin-meta">
            Token 在{" "}
            <a href="https://aistudio.baidu.com/account/accessToken" target="_blank" rel="noreferrer">
              aistudio.baidu.com/account/accessToken
            </a>{" "}
            复制。走官网同款任务接口，扫描 PDF 会上传到百度云端解析。
          </small>
        </>
      )}
      {engine === "mineru" && (
        <>
          <label>
            MinerU Token
            <input
              type="password" autoComplete="new-password"
              value={mineruToken}
              onChange={(event) => setMineruToken(event.target.value)}
              placeholder={mineruReady ? "已配置，留空则不改" : "在 mineru.net 创建后粘贴"}
            />
          </label>
          <label>
            Base URL
            <input
              value={mineruBaseUrl}
              onChange={(event) => setMineruBaseUrl(event.target.value)}
              placeholder="https://mineru.net"
            />
          </label>
          <label>
            模型
            <AdminSelect
              value={mineruModel}
              onChange={setMineruModel}
              options={[
                { value: "vlm", label: "vlm（推荐，版面更稳）" },
                { value: "pipeline", label: "pipeline（更快，额度更省）" },
              ]}
            />
          </label>
          <small className="admin-meta">
            Token 在{" "}
            <a href="https://mineru.net/apiManage/token" target="_blank" rel="noreferrer">
              mineru.net/apiManage/token
            </a>{" "}
            申请。Word / Excel 仍走本机 OOXML，只有扫描 PDF 会调用 MinerU。
          </small>
        </>
      )}
      {engine === "paddleocr" && (
        <small className="admin-meta">本机 PaddleOCR 是轻量模型，不用填 Key，但扫描件精度一般。要官网同款效果，请改选「PaddleOCR 官方 API」。</small>
      )}
      <p className={statusOk ? "admin-status ok" : "admin-status warn"}>
        {engine === "mineru"
          ? mineruReady
            ? `MinerU 已接入 · ${settings?.mineru_model || "vlm"} · ${settings?.mineru_base_url || "https://mineru.net"}`
            : "已选择 MinerU，请填写 Token 后保存"
          : engine === "paddleocr_api"
            ? paddleReady
              ? `PaddleOCR 官方 API 已接入 · ${settings?.paddleocr_model || "PaddleOCR-VL-1.6"}`
              : "已选择官方 API，请填写 Access Token 后保存"
            : engine === "rapidocr"
              ? "当前使用本机 RapidOCR（PP-OCRv6），离线运行，返回逐字坐标"
              : "当前使用本机轻量 PaddleOCR，精度有限"}
      </p>
      <div className="model-catalog">
        <div className="model-catalog-label">增强实体识别</div>
        <div className="model-catalog-list">
          <div className="model-option active" aria-disabled="true">
            <span className="model-copy">
              <strong>{nerModel.name}</strong>
              <small>{nerModel.hint || nerModel.id}</small>
            </span>
            <span className="model-badge is-ready">固定使用</span>
          </div>
        </div>
      </div>
      <small className="admin-meta">实体识别固定使用产品内置的最新模型，不能在这里切换；自定义类型仍按示例做精确匹配。</small>
      <div className="admin-card-actions">
        <button type="button" className="primary-action" disabled={busy} onClick={save}>
          {busy ? "保存中…" : "保存识别设置"}
        </button>
      </div>
    </section>
  );
}

function CreateAccountDialog({ open, onClose, onSaved, onNotice, onError }) {
  const [username, setUsername] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [password, setPassword] = useState("");
  const [role, setRole] = useState("user");
  const [busy, setBusy] = useState(false);
  const [dialogError, setDialogError] = useState("");

  useEffect(() => {
    if (open) setDialogError("");
  }, [open]);

  useEffect(() => {
    if (!open) return undefined;
    function onKeyDown(event) {
      if (event.key === "Escape" && !busy) onClose();
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [open, busy, onClose]);

  if (!open) return null;

  async function create() {
    const cleanUsername = username.trim();
    if (cleanUsername.length < 2) {
      setDialogError("用户名至少 2 个字符");
      return;
    }
    setBusy(true);
    setDialogError("");
    onError("");
    try {
      await postJson("/api/admin/users", { username: cleanUsername, password, display_name: displayName, role });
      setUsername("");
      setDisplayName("");
      setPassword("");
      setRole("user");
      onNotice("账号已创建");
      onSaved();
      onClose();
    } catch (err) {
      const msg = err.message || "创建失败";
      setDialogError(msg);
      onError(msg);
    } finally {
      setBusy(false);
    }
  }

  return createPortal(
    <div className="admin-overlay" role="presentation" onClick={() => !busy && onClose()}>
      <div
        className="admin-dialog"
        role="dialog"
        aria-modal="true"
        aria-labelledby="create-account-title"
        onClick={(event) => event.stopPropagation()}
      >
        <div className="admin-dialog-head">
          <div>
            <strong id="create-account-title">新增账号</strong>
            <p>由超管直接开通体验或管理账号</p>
          </div>
          <button type="button" className="upload-close" title="关闭" disabled={busy} onClick={onClose}>
            <X size={16} />
          </button>
        </div>
        {dialogError && (
          <div className="admin-banner error" role="alert" style={{ marginBottom: 8 }}>
            {dialogError}
          </div>
        )}
        <label>
          用户名
          <input value={username} onChange={(event) => { setUsername(event.target.value); setDialogError(""); }} required minLength={2} placeholder="登录名" autoFocus />
        </label>
        <label>
          显示名
          <input value={displayName} onChange={(event) => setDisplayName(event.target.value)} placeholder="可选" />
        </label>
        <label>
          初始密码
          <input type="password" autoComplete="new-password" value={password} onChange={(event) => { setPassword(event.target.value); setDialogError(""); }} required minLength={6} placeholder="至少 6 位" />
        </label>
        <label>
          权限
          <AdminSelect value={role} onChange={setRole} options={ROLE_OPTIONS} />
        </label>
        <div className="admin-dialog-actions">
          <button type="button" disabled={busy} onClick={onClose}>
            取消
          </button>
          <button type="button" className="primary-action" disabled={busy || username.trim().length < 2 || password.length < 6} onClick={create}>
            {busy ? "创建中…" : "创建账号"}
          </button>
        </div>
      </div>
    </div>,
    document.body
  );
}

function AccountsCard({ users, currentId, onSaved, onNotice, onError }) {
  const [passwords, setPasswords] = useState({});
  const [createOpen, setCreateOpen] = useState(false);
  const [page, setPage] = useState(1);
  const totalPages = Math.max(1, Math.ceil((users || []).length / ACCOUNTS_PAGE_SIZE));
  const activePage = Math.min(page, totalPages);
  const pageUsers = (users || []).slice(
    (activePage - 1) * ACCOUNTS_PAGE_SIZE,
    activePage * ACCOUNTS_PAGE_SIZE
  );

  useEffect(() => {
    if (page > totalPages) setPage(totalPages);
  }, [page, totalPages]);

  async function patch(id, payload, okText) {
    onError("");
    try {
      await postJson(`/api/admin/users/${id}`, payload);
      onNotice(okText);
      onSaved();
    } catch (err) {
      onError(err.message || "操作失败");
    }
  }

  return (
    <section className="admin-card">
      <div className="admin-card-head">
        <div className="admin-card-icon">
          <Users size={18} />
        </div>
        <div>
          <h2>账号与权限</h2>
          <small>
            {`启用、禁用、改角色或重置密码 · 注册邮箱 ${(users || []).filter((item) => item.email).length} 个，其中同意接收产品邮件 ${(users || []).filter((item) => item.email && item.marketing_opt_in).length} 个`}
          </small>
        </div>
        <a className="ghost-btn admin-export-emails" href="/api/admin/users/emails.csv" download title="导出注册邮箱（CSV，可用 Excel 打开）">
          导出邮箱
        </a>
        <button type="button" className="primary-action admin-add-user" onClick={() => setCreateOpen(true)}>
          <UserPlus size={15} />
          新增账号
        </button>
      </div>
      <CreateAccountDialog
        open={createOpen}
        onClose={() => setCreateOpen(false)}
        onSaved={onSaved}
        onNotice={onNotice}
        onError={onError}
      />
      <div className="admin-table">
        <div className="admin-table-row head">
          <span>账号</span>
          <span>权限</span>
          <span>状态</span>
          <span>操作</span>
        </div>
        {pageUsers.map((item) => (
          <div key={item.id} className="admin-table-row">
            <span>
              <strong>{item.display_name || item.username}</strong>
              <small>
                {item.email || item.username}
                {item.email && item.marketing_opt_in ? " · 接收产品邮件" : ""}
                {item.id === currentId ? " · 当前登录" : ""}
              </small>
            </span>
            <span>
              <AdminSelect
                value={item.role}
                disabled={item.id === currentId}
                onChange={(next) => patch(item.id, { role: next }, "权限已更新")}
                options={ROLE_OPTIONS}
              />
            </span>
            <span>
              <span className={item.disabled ? "status-pill danger" : "status-pill ok"}>
                {item.disabled ? "已禁用" : "正常"}
              </span>
            </span>
            <span className="admin-actions">
              <input
                type="password" autoComplete="new-password"
                placeholder="新密码"
                value={passwords[item.id] || ""}
                onChange={(event) => setPasswords((current) => ({ ...current, [item.id]: event.target.value }))}
              />
              <span className="admin-account-action-buttons">
                <button
                  type="button"
                  className="ghost-btn"
                  disabled={(passwords[item.id] || "").length < 6}
                  onClick={() =>
                    patch(item.id, { password: passwords[item.id] }, "密码已重置").then(() =>
                      setPasswords((current) => ({ ...current, [item.id]: "" }))
                    )
                  }
                >
                  重置
                </button>
                {item.role !== "admin" || item.id !== currentId ? (
                  <button
                    type="button"
                    className={`ghost-btn admin-account-toggle ${item.disabled ? "enable" : "disable"}`}
                    onClick={() => patch(
                      item.id,
                      { disabled: !item.disabled },
                      item.disabled ? "已启用" : "已禁用"
                    )}
                  >
                    {item.disabled ? "启用" : "禁用"}
                  </button>
                ) : (
                  <span className="admin-shield" title="当前超管">
                    <Shield size={14} />
                  </span>
                )}
              </span>
            </span>
          </div>
        ))}
      </div>
      <TablePagination
        page={activePage}
        pageSize={ACCOUNTS_PAGE_SIZE}
        totalItems={(users || []).length}
        label="账号"
        onPageChange={setPage}
      />
    </section>
  );
}

function AuditCard({ items, users }) {
  const [query, setQuery] = useState("");
  const [action, setAction] = useState("all");
  const [page, setPage] = useState(1);
  const names = Object.fromEntries((users || []).map((item) => [item.id, item.display_name || item.username]));
  const actions = [...new Set((items || []).map((item) => item.action))].sort();
  const filtered = (items || []).filter((item) => {
    if (action !== "all" && item.action !== action) return false;
    const needle = query.trim().toLowerCase();
    if (!needle) return true;
    return [
      item.action,
      item.target_type,
      item.target_id,
      item.detail,
      names[item.user_id],
      item.user_id,
    ].some((value) => String(value || "").toLowerCase().includes(needle));
  });
  const totalPages = Math.max(1, Math.ceil(filtered.length / AUDIT_PAGE_SIZE));
  const activePage = Math.min(page, totalPages);
  const pageItems = filtered.slice(
    (activePage - 1) * AUDIT_PAGE_SIZE,
    activePage * AUDIT_PAGE_SIZE
  );

  useEffect(() => {
    setPage(1);
  }, [query, action]);

  useEffect(() => {
    if (page > totalPages) setPage(totalPages);
  }, [page, totalPages]);

  function exportCsv() {
    const rows = [
      ["时间", "用户", "动作", "对象类型", "对象ID", "详情"],
      ...filtered.map((item) => [
        formatAuditTime(item.created_at),
        names[item.user_id] || item.user_id,
        item.action,
        item.target_type,
        item.target_id,
        item.detail,
      ]),
    ];
    const csv = "\ufeff" + rows.map((row) => row.map(csvCell).join(",")).join("\r\n");
    const url = URL.createObjectURL(new Blob([csv], { type: "text/csv;charset=utf-8" }));
    const link = document.createElement("a");
    link.href = url;
    link.download = `审计日志_${new Date().toISOString().slice(0, 10)}.csv`;
    link.click();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  return (
    <section className="admin-card audit-card">
      <div className="admin-card-head">
        <div className="admin-card-icon"><ClipboardList size={18} /></div>
        <div>
          <h2>审计日志</h2>
          <small>{`最近 ${items.length} 条账号、文件、配置与导出操作`}</small>
        </div>
        <button type="button" className="ghost-btn admin-add-user" disabled={!filtered.length} onClick={exportCsv}>
          <Download size={15} />导出 CSV
        </button>
      </div>
      <div className="audit-filters">
        <input value={query} onChange={(event) => setQuery(event.target.value)} placeholder="搜索用户、动作、文件或详情" />
        <AdminSelect
          value={action}
          onChange={setAction}
          options={[
            { value: "all", label: "全部动作" },
            ...actions.map((item) => ({ value: item, label: auditActionLabel(item) })),
          ]}
        />
        <span>{`${filtered.length} 条`}</span>
      </div>
      <div className="audit-table">
        <div className="audit-table-row head">
          <span>时间</span><span>用户</span><span>动作</span><span>对象</span><span>详情</span>
        </div>
        {pageItems.map((item) => (
          <div className="audit-table-row" key={item.id}>
            <span>{formatAuditTime(item.created_at)}</span>
            <span>{names[item.user_id] || item.user_id || "系统"}</span>
            <span>{auditActionLabel(item.action)}</span>
            <span title={item.target_id}>{item.target_type || "-"}{item.target_id ? ` · ${item.target_id.slice(0, 8)}` : ""}</span>
            <span title={item.detail}>{item.detail || "-"}</span>
          </div>
        ))}
        {!filtered.length && <div className="config-empty">没有匹配的审计记录。</div>}
      </div>
      <TablePagination
        page={activePage}
        pageSize={AUDIT_PAGE_SIZE}
        totalItems={filtered.length}
        label="日志"
        onPageChange={setPage}
      />
    </section>
  );
}

function TablePagination({ page, pageSize, totalItems, label, onPageChange }) {
  const totalPages = Math.max(1, Math.ceil(totalItems / pageSize));
  const start = totalItems ? (page - 1) * pageSize + 1 : 0;
  const end = Math.min(page * pageSize, totalItems);

  return (
    <nav className="admin-pagination" aria-label={`${label}分页`}>
      <span>{totalItems ? `第 ${start}–${end} 条，共 ${totalItems} 条` : `共 0 条${label}`}</span>
      <div>
        <button
          type="button"
          title="上一页"
          aria-label="上一页"
          disabled={page <= 1}
          onClick={() => onPageChange(page - 1)}
        >
          <ChevronLeft size={15} />
        </button>
        <strong>{page} / {totalPages}</strong>
        <button
          type="button"
          title="下一页"
          aria-label="下一页"
          disabled={page >= totalPages}
          onClick={() => onPageChange(page + 1)}
        >
          <ChevronRight size={15} />
        </button>
      </div>
    </nav>
  );
}

function csvCell(value) {
  const text = String(value || "").replace(/"/g, '""');
  return `"${text}"`;
}

// Shown in China time whatever the browser's zone, matching 运营分析.
function formatAuditTime(value) {
  if (!value) return "-";
  const date = new Date(value);
  return Number.isNaN(date.valueOf())
    ? value
    : date.toLocaleString("zh-CN", { timeZone: "Asia/Shanghai", hour12: false });
}

function auditActionLabel(action) {
  return ({
    login: "登录",
    login_sso: "OA 单点登录",
    logout: "退出",
    register: "注册",
    guest_start: "访客试用",
    register_from_guest: "访客转正",
    guest_merge: "访客合并",
    upload: "上传文件",
    redact: "脱敏",
    restore: "还原",
    export: "导出",
    download: "下载文件",
    download_archive: "批量下载",
    save_document: "保存审阅",
    delete_document: "删除文件",
    add_whitelist: "添加白名单",
    update_whitelist: "更新白名单",
    delete_whitelist: "删除白名单",
    enable_whitelist: "启用白名单",
    disable_whitelist: "停用白名单",
    add_blacklist: "添加黑名单",
    update_blacklist: "更新黑名单",
    delete_blacklist: "删除黑名单",
    enable_blacklist: "启用黑名单",
    disable_blacklist: "停用黑名单",
    update_personal_redaction_preferences: "更新个人脱敏设置",
    create_custom_type: "新增脱敏类型",
    create_custom_category: "新增脱敏分类",
    update_custom_category: "更新脱敏分类",
    delete_custom_category: "删除脱敏分类",
    update_custom_type: "更新脱敏类型",
    delete_custom_type: "删除脱敏类型",
    detect_seal_regions: "查找印章",
    chat: "智能问答",
    chat_local_restore: "问答本地还原",
    quote_unredacted: "引用未脱敏原件",
    admin_settings: "系统设置",
    admin_create_user: "新增账号",
    admin_user: "修改账号",
    admin_export_emails: "导出注册邮箱",
    admin_analytics_source: "运营数据源",
  })[action] || action;
}
