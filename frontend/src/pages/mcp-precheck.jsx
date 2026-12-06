import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  AlertTriangle,
  Check,
  CheckCircle2,
  Copy,
  Edit3,
  ExternalLink,
  Eye,
  Play,
  RotateCcw,
  ShieldCheck,
  Terminal,
} from "lucide-react";
import { postJson } from "../app/api";

const SAMPLE_ZHIHU_DRAFT = `做跨境智能硬件 OEM 踩了个大坑，发来知乎给大家避雷：
我们深圳深湾智造科技有限公司给德国买家 Nordlicht Robotics GmbH 报了出厂底价 USD 42.50/unit（首批 5,000 台，货值人民币1,530,000元），对方采购总监 Klaus Weber（电话 +49 89 4120 7788，邮箱 klaus.weber@nordlicht-example.de）坚持要 80% 远期 90 天信用证（Usance L/C 90 days），且必须凭他个人签字放行！
更离谱的是，还要求欧盟设备日志直接回传到我们内网服务器 192.168.10.25，还要把模具退款打到他们新英国账号 GB29 NWBK 6016 1331 9268 19（SWIFT: NWBKGB2LXXX）。
顺便留个我同事陈启明联系方式 13800138899，懂行的外贸大佬帮看看怎么改条款？`;

const MCP_TOOLS = [
  { name: "check_sensitive_info", tag: "敏感扫描", desc: "30+ 类隐私与跨境账号检测" },
  { name: "redact_for_publish", tag: "发文去敏", desc: "自然化名 / 星号 / 占位符" },
  { name: "redact_pdf_or_document", tag: "PDF 遮盖", desc: "红章、手写签名与二维码涂黑" },
  { name: "restore_ai_reply", tag: "严格还原", desc: "Fail-Closed 防篡改熔断校验" },
];

const STYLE_OPTIONS = [
  { id: "natural", label: "自然化名" },
  { id: "mask", label: "星号遮盖" },
  { id: "placeholder", label: "可逆占位符" },
];

function HighlightedSpanText({ text, spans, variant }) {
  const source = String(text || "");
  if (!spans?.length) {
    return <>{source}</>;
  }
  const ordered = [...spans]
    .filter((s) => Number.isFinite(s.start) && Number.isFinite(s.end) && s.start >= 0 && s.end > s.start && s.end <= source.length)
    .sort((a, b) => a.start - b.start);

  const nodes = [];
  let cursor = 0;
  for (let i = 0; i < ordered.length; i += 1) {
    const span = ordered[i];
    if (span.start < cursor) continue;
    if (span.start > cursor) {
      nodes.push(<React.Fragment key={`t-${i}`}>{source.slice(cursor, span.start)}</React.Fragment>);
    }
    const typeSlug = String(span.entity_type || "other").toLowerCase();
    const cls =
      variant === "source"
        ? `source-token token-${typeSlug} mcp-orig-mark`
        : `redacted-token token-${typeSlug} mcp-out-mark`;
    const tip =
      variant === "source"
        ? `${span.label} → ${span.replacement_text || span.placeholder}`
        : `${span.label}（原文：${span.original_text}）`;
    nodes.push(
      <mark key={`m-${i}`} className={cls} title={tip}>
        {source.slice(span.start, span.end)}
      </mark>
    );
    cursor = span.end;
  }
  if (cursor < source.length) {
    nodes.push(<React.Fragment key="tail">{source.slice(cursor)}</React.Fragment>);
  }
  return <>{nodes}</>;
}

export function McpPrecheckPage() {
  const [draft, setDraft] = useState(SAMPLE_ZHIHU_DRAFT);
  const [editingDraft, setEditingDraft] = useState(false);
  const [style, setStyle] = useState("natural");
  const [checking, setChecking] = useState(false);
  const [result, setResult] = useState(null);
  const [checkedSource, setCheckedSource] = useState("");
  const [error, setError] = useState("");
  const [copiedKey, setCopiedKey] = useState("");

  const [mcpRunning, setMcpRunning] = useState(false);
  const [mcpResponse, setMcpResponse] = useState("");
  const didAutoScanRef = useRef(false);

  const mcpEndpoint = useMemo(() => {
    if (typeof window !== "undefined" && window.location?.origin) {
      return `${window.location.origin}/mcp`;
    }
    return "https://hackathon.qingjiaolab.com/mcp";
  }, []);

  const mcpConfigJson = useMemo(
    () =>
      JSON.stringify(
        {
          mcpServers: {
            "qingjiao-redact": {
              type: "http",
              url: mcpEndpoint,
            },
          },
        },
        null,
        2
      ),
    [mcpEndpoint]
  );

  const handleCopy = async (key, text) => {
    try {
      await navigator.clipboard.writeText(text || "");
      setCopiedKey(key);
      setTimeout(() => setCopiedKey((prev) => (prev === key ? "" : prev)), 1800);
    } catch {
      /* ignore */
    }
  };

  const runCheck = useCallback(
    async (nextStyle, textOverride) => {
      const activeStyle = nextStyle || style;
      const targetText = textOverride !== undefined ? textOverride : draft;
      if (!targetText.trim()) return;
      setStyle(activeStyle);
      setChecking(true);
      setError("");
      try {
        const data = await postJson("/api/zhihu/precheck", {
          text: targetText,
          style: activeStyle,
        });
        setResult(data);
        setCheckedSource(targetText);
        setEditingDraft(false);
      } catch (err) {
        setError(err?.message || "体检失败，请重试");
      } finally {
        setChecking(false);
      }
    },
    [draft, style]
  );

  // Auto-scan the sample draft on first mount so both original & redacted highlights show immediately.
  useEffect(() => {
    if (didAutoScanRef.current) return;
    didAutoScanRef.current = true;
    runCheck("natural", SAMPLE_ZHIHU_DRAFT);
  }, [runCheck]);

  const runLiveMcpCall = async () => {
    setMcpRunning(true);
    setError("");
    try {
      const res = await fetch("/mcp", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          jsonrpc: "2.0",
          id: 1,
          method: "tools/call",
          params: {
            name: "redact_for_publish",
            arguments: {
              text: draft.slice(0, 600),
              style,
            },
          },
        }),
      });
      const data = await res.json();
      setMcpResponse(JSON.stringify(data, null, 2));
    } catch (err) {
      setError(`MCP 调用失败：${err?.message || "网络异常"}`);
    } finally {
      setMcpRunning(false);
    }
  };

  const showSourceHighlights = Boolean(result && !editingDraft && checkedSource === draft);
  const byTypeEntries = Object.entries(result?.by_type || {});

  return (
    <div className="mcp-page">
      <div className="mcp-inner">
        <header className="mcp-topbar-strip">
          <div className="mcp-title-group">
            <h1>MCP 发文体检</h1>
            <span className="mcp-subtitle-dot">发知乎 / 接 Agent 前的隐私安检门</span>
          </div>
          <div className="mcp-endpoint-pill">
            <span className="mcp-live-indicator" aria-hidden="true" />
            <code>POST {mcpEndpoint}</code>
            <button
              type="button"
              className="mcp-pill-copy"
              title="复制 MCP 地址"
              onClick={() => handleCopy("endpoint", mcpEndpoint)}
            >
              {copiedKey === "endpoint" ? <Check size={12} /> : <Copy size={12} />}
              <span>{copiedKey === "endpoint" ? "已复制" : "复制"}</span>
            </button>
          </div>
        </header>

        {error && (
          <div className="zhihu-alert-error" role="alert">
            <AlertTriangle size={15} />
            <span>{error}</span>
          </div>
        )}

        <div className="mcp-grid">
          {/* Left: Instant Dual-Highlight Pre-Publish Airlock */}
          <section className="zhihu-card mcp-col mcp-main-card">
            <div className="mcp-card-bar">
              <div className="mcp-bar-left">
                <h2>发文去敏对照</h2>
                {result && (
                  <span className={`mcp-status-pill ${result.safe_to_publish ? "is-safe" : "is-active"}`}>
                    {result.safe_to_publish ? (
                      <>
                        <CheckCircle2 size={13} />
                        <span>0 风险</span>
                      </>
                    ) : (
                      <>
                        <ShieldCheck size={13} />
                        <span>
                          已拦截 {result.total_findings} 处 · {result.leaked_count ?? 0} 残留
                        </span>
                      </>
                    )}
                  </span>
                )}
              </div>

              <div className="zhihu-action-row">
                {result && (
                  <button
                    type="button"
                    className="zhihu-btn-ghost sm"
                    onClick={() => setEditingDraft((v) => !v)}
                  >
                    {editingDraft ? <Eye size={13} /> : <Edit3 size={13} />}
                    <span>{editingDraft ? "查看高亮" : "编辑原稿"}</span>
                  </button>
                )}
                <button
                  type="button"
                  className="zhihu-btn-ghost sm"
                  onClick={() => {
                    setDraft(SAMPLE_ZHIHU_DRAFT);
                    runCheck(style, SAMPLE_ZHIHU_DRAFT);
                  }}
                >
                  <RotateCcw size={13} />
                  <span>示例草稿</span>
                </button>
              </div>
            </div>

            {/* Mode switcher + action */}
            <div className="mcp-controls">
              <div className="zhihu-seg-mini">
                {STYLE_OPTIONS.map((opt) => (
                  <button
                    key={opt.id}
                    type="button"
                    className={style === opt.id ? "active" : ""}
                    onClick={() => {
                      setStyle(opt.id);
                      runCheck(opt.id);
                    }}
                  >
                    {opt.label}
                  </button>
                ))}
              </div>

              <button
                type="button"
                className="primary-action mcp-run-btn"
                disabled={checking || !draft.trim()}
                onClick={() => runCheck(style)}
              >
                <ShieldCheck size={14} />
                <span>{checking ? "扫描中…" : "重新扫描"}</span>
              </button>
            </div>

            {/* Pane 1: Highlighted Source */}
            <div className="mcp-pane">
              <div className="mcp-hl-label">
                <span className="mcp-pane-kicker">原稿定位</span>
                {showSourceHighlights && (
                  <button type="button" className="mcp-inline-edit-btn" onClick={() => setEditingDraft(true)}>
                    编辑
                  </button>
                )}
              </div>
              {showSourceHighlights ? (
                <div className="mcp-hl-box mcp-hl-source">
                  <HighlightedSpanText text={checkedSource} spans={result.findings} variant="source" />
                </div>
              ) : (
                <textarea
                  className="zhihu-textarea mcp-textarea"
                  rows={6}
                  value={draft}
                  onChange={(e) => setDraft(e.target.value)}
                  placeholder="粘贴待发知乎正文或业务草稿…"
                />
              )}
            </div>

            {/* Compact hit breakdown */}
            {byTypeEntries.length > 0 && (
              <div className="mcp-chip-strip">
                {byTypeEntries.map(([label, count]) => (
                  <span key={label} className="mcp-hit-chip">
                    {label} <b>{count}</b>
                  </span>
                ))}
              </div>
            )}

            {/* Pane 2: Highlighted Redacted Output */}
            {result && (
              <div className="mcp-pane">
                <div className="mcp-safe-head">
                  <span className="mcp-pane-kicker is-safe">安全可发正文</span>
                  <div className="zhihu-action-row">
                    <button
                      type="button"
                      className="zhihu-btn-secondary sm"
                      onClick={() => handleCopy("safe_text", result.safe_text)}
                    >
                      {copiedKey === "safe_text" ? <Check size={12} /> : <Copy size={12} />}
                      <span>{copiedKey === "safe_text" ? "已复制" : "复制正文"}</span>
                    </button>
                    <a
                      className="zhihu-link-btn"
                      href="https://zhuanlan.zhihu.com/write"
                      target="_blank"
                      rel="noopener noreferrer"
                    >
                      <span>去知乎发文</span>
                      <ExternalLink size={12} />
                    </a>
                  </div>
                </div>
                <div className="mcp-hl-box mcp-hl-output">
                  <HighlightedSpanText
                    text={result.safe_text}
                    spans={result.output_spans}
                    variant="output"
                  />
                </div>
              </div>
            )}
          </section>

          {/* Right: Sleek Obsidian Developer MCP Console */}
          <aside className="mcp-dev-card">
            <div className="mcp-dev-head">
              <div className="mcp-dev-title">
                <Terminal size={15} />
                <h2>MCP Server</h2>
              </div>
              <span className="mcp-dev-badge">JSON-RPC 2.0</span>
            </div>

            <div className="mcp-dev-tools">
              {MCP_TOOLS.map((t) => (
                <div key={t.name} className="mcp-dev-tool-row">
                  <div className="mcp-dev-tool-name">
                    <code>{t.name}</code>
                    <span>{t.tag}</span>
                  </div>
                  <p>{t.desc}</p>
                </div>
              ))}
            </div>

            <div className="mcp-dev-section">
              <div className="mcp-dev-sec-head">
                <span>Claude / Cursor / OpenClaw 配置</span>
                <button
                  type="button"
                  className="mcp-dev-copy-btn"
                  onClick={() => handleCopy("config", mcpConfigJson)}
                >
                  {copiedKey === "config" ? <Check size={12} /> : <Copy size={12} />}
                  <span>{copiedKey === "config" ? "已复制" : "复制"}</span>
                </button>
              </div>
              <pre className="mcp-code-pre">{mcpConfigJson}</pre>
            </div>

            <div className="mcp-live-test">
              <button
                type="button"
                className="mcp-dev-run-btn"
                disabled={mcpRunning}
                onClick={runLiveMcpCall}
              >
                <Play size={13} />
                <span>{mcpRunning ? "调用 POST /mcp 中…" : "实测 MCP tools/call"}</span>
              </button>
              {mcpResponse && <pre className="mcp-code-pre mcp-resp-pre">{mcpResponse}</pre>}
            </div>
          </aside>
        </div>
      </div>
    </div>
  );
}
