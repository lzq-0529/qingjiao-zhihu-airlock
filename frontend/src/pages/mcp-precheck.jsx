import React, { useMemo, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Copy,
  Edit3,
  ExternalLink,
  Eye,
  Play,
  ShieldCheck,
  Sparkles,
  Terminal,
} from "lucide-react";
import { postJson } from "../app/api";

const SAMPLE_ZHIHU_DRAFT = `做跨境智能硬件 OEM 踩了个大坑，发来知乎给大家避雷：
我们深圳深湾智造科技有限公司给德国买家 Nordlicht Robotics GmbH 报了出厂底价 USD 42.50/unit（首批 5,000 台，货值人民币1,530,000元），对方采购总监 Klaus Weber（电话 +49 89 4120 7788，邮箱 klaus.weber@nordlicht-example.de）坚持要 80% 远期 90 天信用证（Usance L/C 90 days），且必须凭他个人签字放行！
更离谱的是，还要求欧盟设备日志直接回传到我们内网服务器 192.168.10.25，还要把模具退款打到他们新英国账号 GB29 NWBK 6016 1331 9268 19（SWIFT: NWBKGB2LXXX）。
顺便留个我同事陈启明联系方式 13800138899，懂行的外贸大佬帮看看怎么改条款？`;

const MCP_TOOL_CARDS = [
  {
    name: "check_sensitive_info",
    tag: "发文前扫描",
    desc: "扫描草稿里的 30+ 类敏感信息（客户名、手机号、邮箱、身份证、银行卡/IBAN、底价、IP 等），返回风险等级与命中清单。",
  },
  {
    name: "redact_for_publish",
    tag: "一键去敏",
    desc: "支持自然化名（某合作企业A / 对接人甲）、星号打码或可逆占位符，发知乎提问/写文章不怕被开盒或泄密。",
  },
  {
    name: "redact_pdf_or_document",
    tag: "PDF/红章/签名",
    desc: "传入 Base64 PDF/文档，自动识别并原位遮盖文字隐私、红色圆形公章、手写签名与二维码。",
  },
  {
    name: "restore_ai_reply",
    tag: "安全还原",
    desc: "把知乎直答/AI 审单结果严格还原为真实主体与金额，内置 Fail-Closed 防篡改校验。",
  },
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
        ? `${span.label}：已检出，将替换为 ${span.replacement_text || span.placeholder}`
        : `${span.label}：已脱敏替换（原文：${span.original_text}）`;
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
  const [editingDraft, setEditingDraft] = useState(true);
  const [style, setStyle] = useState("natural");
  const [checking, setChecking] = useState(false);
  const [result, setResult] = useState(null);
  const [checkedSource, setCheckedSource] = useState("");
  const [error, setError] = useState("");
  const [copiedKey, setCopiedKey] = useState("");

  const [mcpRunning, setMcpRunning] = useState(false);
  const [mcpResponse, setMcpResponse] = useState("");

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
      setTimeout(() => setCopiedKey((prev) => (prev === key ? "" : prev)), 2000);
    } catch {
      /* ignore */
    }
  };

  const runCheck = async (nextStyle) => {
    const activeStyle = nextStyle || style;
    setStyle(activeStyle);
    setChecking(true);
    setError("");
    try {
      const data = await postJson("/api/zhihu/precheck", {
        text: draft,
        style: activeStyle,
      });
      setResult(data);
      setCheckedSource(draft);
      setEditingDraft(false);
    } catch (err) {
      setError(err?.message || "敏感信息体检失败，请重试");
    } finally {
      setChecking(false);
    }
  };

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
      setError(`MCP 实测调用失败：${err?.message || "网络异常"}`);
    } finally {
      setMcpRunning(false);
    }
  };

  const showSourceHighlights = Boolean(result && !editingDraft && checkedSource === draft);

  return (
    <div className="mcp-page">
      <div className="mcp-inner">
        <header className="mcp-hero">
          <div>
            <h1>MCP 发文体检 · 发知乎 / 接 Agent 前的隐私安检门</h1>
            <p>
              写完知乎文章、想法或让 AI Agent 自动发帖前，实时扫描正文里的客户名、底价、手机号、IBAN 账号与服务器 IP，
              一键替换为防暴露化名或打码；同时开放标准 MCP 协议接口，可直接接入 Claude、Cursor、Codex、OpenClaw。
            </p>
          </div>
          <span className="zhihu-ok-pill">
            <ShieldCheck size={14} />
            MCP JSON-RPC 2.0 已就绪
          </span>
        </header>

        {error && (
          <div className="zhihu-alert-error" role="alert">
            <AlertTriangle size={15} />
            <span>{error}</span>
          </div>
        )}

        <div className="mcp-grid">
          {/* Left: Interactive Zhihu Pre-Publish Checker */}
          <section className="zhihu-card mcp-col">
            <div className="zhihu-card-head">
              <div>
                <h2>在线发文体检 &amp; 一键去敏</h2>
                <p>点击扫描后，上方原稿与下方去敏稿均会彩色高亮全部敏感词，对照核验一目了然</p>
              </div>
              <div className="zhihu-action-row">
                {result && (
                  <button
                    type="button"
                    className="zhihu-btn-secondary sm"
                    onClick={() => setEditingDraft((v) => !v)}
                  >
                    {editingDraft ? <Eye size={13} /> : <Edit3 size={13} />}
                    <span>{editingDraft ? "查看原稿高亮" : "编辑原稿"}</span>
                  </button>
                )}
                <button
                  type="button"
                  className="zhihu-btn-secondary sm"
                  onClick={() => {
                    setDraft(SAMPLE_ZHIHU_DRAFT);
                    setResult(null);
                    setEditingDraft(true);
                  }}
                >
                  <Sparkles size={13} />
                  <span>填入示例草稿</span>
                </button>
              </div>
            </div>

            {showSourceHighlights ? (
              <div className="mcp-hl-wrap">
                <div className="mcp-hl-label">
                  <span>原稿敏感项定位（已标出 {result.total_findings} 处风险）</span>
                  <button type="button" className="mcp-inline-edit-btn" onClick={() => setEditingDraft(true)}>
                    点击修改原稿
                  </button>
                </div>
                <div className="mcp-hl-box mcp-hl-source">
                  <HighlightedSpanText text={checkedSource} spans={result.findings} variant="source" />
                </div>
              </div>
            ) : (
              <textarea
                className="zhihu-textarea mcp-textarea"
                rows={7}
                value={draft}
                onChange={(e) => setDraft(e.target.value)}
                placeholder="把准备发知乎的文章、想法、评论或案例复盘粘在这里…"
              />
            )}

            <div className="mcp-controls">
              <div className="zhihu-seg-mini">
                {[
                  { id: "natural", label: "自然化名（发知乎推荐）" },
                  { id: "mask", label: "星号遮盖" },
                  { id: "placeholder", label: "可逆占位符（发 AI）" },
                ].map((opt) => (
                  <button
                    key={opt.id}
                    type="button"
                    className={style === opt.id ? "active" : ""}
                    onClick={() => {
                      setStyle(opt.id);
                      if (result) runCheck(opt.id);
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
                <span>{checking ? "扫描去敏中…" : "扫描并生成可发知乎稿"}</span>
              </button>
            </div>

            {result && (
              <div className="mcp-result-box">
                <div className={`mcp-verdict ${result.safe_to_publish ? "is-safe" : "is-warn"}`}>
                  {result.safe_to_publish ? (
                    <>
                      <CheckCircle2 size={16} />
                      <strong>未检出敏感信息，可直接发布</strong>
                    </>
                  ) : (
                    <>
                      <AlertTriangle size={16} />
                      <strong>
                        发现 {result.total_findings} 处敏感隐私风险，已自动去敏（
                        {result.zero_leak_verified
                          ? `复核 ${result.leaked_count ?? 0} 处原文残留`
                          : `仍有 ${result.leaked_count ?? 0} 处原文残留待复核`}
                        ）
                      </strong>
                    </>
                  )}
                </div>

                {Object.keys(result.by_type || {}).length > 0 && (
                  <div className="zhihu-compliance-row">
                    {Object.entries(result.by_type).map(([label, count]) => (
                      <span key={label} className="mcp-hit-chip">
                        {label} × {count}
                      </span>
                    ))}
                  </div>
                )}

                <div className="mcp-safe-head">
                  <strong>
                    安全可发正文（{style === "natural" ? "自然化名防开盒" : style === "mask" ? "星号遮盖" : "可逆占位符"} · 彩色处为已脱敏替换）
                  </strong>
                  <div className="zhihu-action-row">
                    <button
                      type="button"
                      className="zhihu-btn-secondary sm"
                      onClick={() => handleCopy("safe_text", result.safe_text)}
                    >
                      <Copy size={13} />
                      <span>{copiedKey === "safe_text" ? "已复制" : "一键复制正文"}</span>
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

          {/* Right: Live Standard MCP Server Integration */}
          <section className="zhihu-card mcp-col">
            <div className="zhihu-card-head">
              <div>
                <h2>标准 MCP Server 接入</h2>
                <p>任何支持 MCP 的 AI Agent / IDE 均可直接调用，在自动发文前强制过一遍隐私安检</p>
              </div>
            </div>

            <div className="mcp-endpoint-bar">
              <code>POST {mcpEndpoint}</code>
              <button
                type="button"
                className="zhihu-btn-secondary sm"
                onClick={() => handleCopy("endpoint", mcpEndpoint)}
              >
                <Copy size={12} />
                <span>{copiedKey === "endpoint" ? "已复制" : "复制地址"}</span>
              </button>
            </div>

            <div className="mcp-tool-list">
              {MCP_TOOL_CARDS.map((t) => (
                <div key={t.name} className="mcp-tool-item">
                  <div className="mcp-tool-top">
                    <code>{t.name}</code>
                    <span className="zhihu-sample-badge">{t.tag}</span>
                  </div>
                  <p>{t.desc}</p>
                </div>
              ))}
            </div>

            <div className="mcp-config-head">
              <strong>
                <Terminal size={13} /> Claude / Cursor / OpenClaw 客户端配置
              </strong>
              <button
                type="button"
                className="zhihu-btn-secondary sm"
                onClick={() => handleCopy("config", mcpConfigJson)}
              >
                <Copy size={12} />
                <span>{copiedKey === "config" ? "已复制 JSON" : "复制配置 JSON"}</span>
              </button>
            </div>
            <pre className="mcp-code-pre">{mcpConfigJson}</pre>

            <div className="mcp-live-test">
              <button
                type="button"
                className="zhihu-btn-secondary"
                disabled={mcpRunning}
                onClick={runLiveMcpCall}
              >
                <Play size={13} />
                <span>{mcpRunning ? "正在调用 POST /mcp…" : "在线实测 MCP tools/call（真实 JSON-RPC）"}</span>
              </button>
              {mcpResponse && <pre className="mcp-code-pre mcp-resp-pre">{mcpResponse}</pre>}
            </div>
          </section>
        </div>
      </div>
    </div>
  );
}
