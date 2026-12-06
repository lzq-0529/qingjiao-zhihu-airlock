import React, { useCallback, useEffect, useMemo, useState } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import {
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  Copy,
  ExternalLink,
  Eye,
  EyeOff,
  FileText,
  Lock,
  RefreshCw,
  Search,
  Send,
  Share2,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  Upload,
  X,
} from "lucide-react";
import { getJson, postJson } from "../app/api";

const AUDIT_PRESETS = [
  {
    label: "付款与 L/C",
    focus: "审阅这份合同里的付款方式、90 天远期信用证（Usance L/C）软条款与模具知识产权归属风险，给出可以直接发给买方的修改措辞。",
  },
  {
    label: "GDPR 出境",
    focus: "重点排查这份文稿中的跨境数据传输、欧盟 GDPR / 中国 PIPL 合规风险和违约赔偿上限，给出整改建议。",
  },
  {
    label: "模具与 IP",
    focus: "分析模具开发费垫付、背景知识产权与固件源码归属条款的不对等风险，给出保护卖方的修订方案。",
  },
  {
    label: "BEC 防骗",
    focus: "排查工单/邮件中的变更收款账户诈骗（BEC）信号、D/P 托收拒付风险与不合理扣款，并起草专业英文应对回复模板。",
  },
];

function defaultFocusForDocName(name) {
  const s = String(name || "");
  if (s.includes("TXT") || s.includes("售后") || s.includes("BEC") || s.includes("风控日志")) {
    return AUDIT_PRESETS[3].focus;
  }
  if (s.includes("Excel") || s.includes("底价表") || s.includes("账期")) {
    return "分析这份跨境客户底价与收款账期台账中的高危回款风险（OA 账期、BEC 变更收款账号、Prop 65 索赔），按优先级给出风控核查清单。";
  }
  if (s.includes("PPT") || s.includes("复盘")) {
    return "复核这份 Q4 出海大客户复盘 PPT 里的欧洲客户信用证条款和 GDPR 整改方案，指出对外汇报前的合规漏洞。";
  }
  if (s.includes("Word") || s.includes("保密协议")) {
    return "审查这份 Word 代理保密协议中的 OA 90 天赊账条款、欧盟客户数据回传合规风险与违约赔偿边界，给出修改建议。";
  }
  return AUDIT_PRESETS[0].focus;
}

function escapeRegExp(str) {
  return String(str || "").replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

function highlightInlineText(text, terms, className, titleText) {
  if (typeof text !== "string" || !terms?.length) return text;
  const usable = terms.filter((t) => typeof t === "string" && t.length >= 2).slice(0, 40);
  if (!usable.length) return text;
  const pattern = new RegExp(`(${usable.map(escapeRegExp).join("|")})`, "g");
  const parts = text.split(pattern);
  if (parts.length === 1) return text;
  const termSet = new Set(usable);
  return parts.map((part, idx) =>
    termSet.has(part) ? (
      <mark key={idx} className={className} title={titleText}>
        {part}
      </mark>
    ) : (
      part
    )
  );
}

function decorateChildren(children, terms, className, titleText) {
  return React.Children.map(children, (child) => {
    if (typeof child === "string") {
      return highlightInlineText(child, terms, className, titleText);
    }
    if (React.isValidElement(child) && child.props?.children) {
      return React.cloneElement(child, {
        ...child.props,
        children: decorateChildren(child.props.children, terms, className, titleText),
      });
    }
    return child;
  });
}

function HighlightedMarkdown({ content, terms, highlightKind }) {
  const className = highlightKind === "restored" ? "zhihu-restored-mark" : "zhihu-placeholder-mark";
  const titleText =
    highlightKind === "restored"
      ? "本地自动还原的真实内容（知乎云端从未见过）"
      : "发送给知乎直答的匿名占位符（真实信息已留在本地）";

  const components = useMemo(() => {
    if (!terms?.length) return undefined;
    const wrap =
      (Tag) =>
      ({ node, children, ...props }) => <Tag {...props}>{decorateChildren(children, terms, className, titleText)}</Tag>;
    return {
      p: wrap("p"),
      li: wrap("li"),
      strong: wrap("strong"),
      blockquote: wrap("blockquote"),
      td: wrap("td"),
      h1: wrap("h1"),
      h2: wrap("h2"),
      h3: wrap("h3"),
      h4: wrap("h4"),
    };
  }, [terms, className, titleText]);

  return (
    <ReactMarkdown remarkPlugins={[remarkGfm]} components={components}>
      {content || ""}
    </ReactMarkdown>
  );
}

export function ZhihuAirlockPage({
  isActive = true,
  zhihuStatus = null,
  preferredDocId = "",
  preferredFocus = "",
  onSelectDocId,
  onRestoreSamples,
  onGoRedact,
  onAuditBgChange,
  restoringSamples = false,
}) {
  const [docs, setDocs] = useState([]);
  const [loadingDocs, setLoadingDocs] = useState(true);
  const [activeDocId, setActiveDocId] = useState(preferredDocId || "");
  const [error, setError] = useState("");

  // Section 1: Zhihu Zhida Safe Audit (persisted per doc so switching tabs/docs never stops or wipes progress!)
  const [focus, setFocus] = useState(preferredFocus || AUDIT_PRESETS[0].focus);
  const [focusTouched, setFocusTouched] = useState(false);
  const [auditingDocIds, setAuditingDocIds] = useState({});
  const [auditElapsedByDoc, setAuditElapsedByDoc] = useState({});
  const [auditResultsByDoc, setAuditResultsByDoc] = useState({});
  const [tamperResultsByDoc, setTamperResultsByDoc] = useState({});
  const [tamperTesting, setTamperTesting] = useState(false);
  const [reportTab, setReportTab] = useState("restored"); // "restored" | "redacted"
  const [showOutbound, setShowOutbound] = useState(false);

  // Section 2: Zhihu Search Pitfalls (cached per doc)
  const [customQuery, setCustomQuery] = useState("");
  const [searchingPitfalls, setSearchingPitfalls] = useState(false);
  const [pitfallResultsByDoc, setPitfallResultsByDoc] = useState({});
  const [pitfallError, setPitfallError] = useState("");

  // Section 3: On-demand Anonymous Zhihu Post Modal
  const [postModalOpen, setPostModalOpen] = useState(false);
  const [postType, setPostType] = useState("question");
  const [extraQuestion, setExtraQuestion] = useState("");
  const [buildingPost, setBuildingPost] = useState(false);
  const [postResult, setPostResult] = useState(null);
  const [copiedKey, setCopiedKey] = useState("");

  const fetchDocs = useCallback(async () => {
    setLoadingDocs(true);
    try {
      const res = await getJson("/api/zhihu/documents");
      const list = res?.documents || [];
      setDocs(list);
      setActiveDocId((prev) => {
        if (preferredDocId && list.some((d) => d.id === preferredDocId)) return preferredDocId;
        if (prev && list.some((d) => d.id === prev)) return prev;
        const firstReady = list.find((d) => d.ready_for_airlock);
        return firstReady?.id || list[0]?.id || "";
      });
    } catch (err) {
      setError(err?.message || "加载已脱敏文件失败");
    } finally {
      setLoadingDocs(false);
    }
  }, [preferredDocId]);

  useEffect(() => {
    if (isActive) {
      fetchDocs();
    }
  }, [isActive, fetchDocs]);

  useEffect(() => {
    if (preferredDocId) {
      setActiveDocId(preferredDocId);
    }
  }, [preferredDocId]);

  useEffect(() => {
    if (preferredFocus) {
      setFocus(preferredFocus);
    }
  }, [preferredFocus]);

  const activeDoc = useMemo(
    () => docs.find((d) => d.id === activeDocId) || docs[0] || null,
    [docs, activeDocId]
  );

  const auditing = Boolean(activeDoc?.id && auditingDocIds[activeDoc.id]);
  const auditElapsed = Number((activeDoc?.id && auditElapsedByDoc[activeDoc.id]) || 0);
  const normalAuditResult = (activeDoc?.id && auditResultsByDoc[activeDoc.id]) || null;
  const tamperAuditResult = (activeDoc?.id && tamperResultsByDoc[activeDoc.id]) || null;
  const auditResult = tamperAuditResult || normalAuditResult;
  const pitfallResult = (activeDoc?.id && pitfallResultsByDoc[activeDoc.id]) || null;

  // Auto-adapt default audit focus when switching between PDF/Word/Excel/PPT/TXT unless user typed a custom prompt
  useEffect(() => {
    if (activeDoc?.name && !focusTouched) {
      setFocus(defaultFocusForDocName(activeDoc.name));
    }
  }, [activeDoc?.id, activeDoc?.name, focusTouched]);

  // Live 1-second timer for any running background audit(s), notifies AppShell nav badge
  const runningIds = useMemo(
    () => Object.keys(auditingDocIds).filter((id) => auditingDocIds[id]),
    [auditingDocIds]
  );

  useEffect(() => {
    if (runningIds.length === 0) return;
    const timer = window.setInterval(() => {
      setAuditElapsedByDoc((prev) => {
        const next = { ...prev };
        for (const id of runningIds) {
          next[id] = (prev[id] || 0) + 1;
        }
        return next;
      });
    }, 1000);
    return () => window.clearInterval(timer);
  }, [runningIds]);

  useEffect(() => {
    const anyRunning = runningIds.length > 0;
    const maxElapsed = runningIds.reduce((acc, id) => Math.max(acc, auditElapsedByDoc[id] || 0), 0);
    onAuditBgChange?.({ running: anyRunning, elapsed: maxElapsed, justFinished: false });
  }, [runningIds, auditElapsedByDoc, onAuditBgChange]);

  // Auto-load verified cached Zhida audit immediately for preloaded demo samples (0 quota burned, instant highlight!)
  const autoAuditedRef = React.useRef(new Set());
  useEffect(() => {
    if (!isActive || !activeDoc?.id || !activeDoc.ready_for_airlock) return;
    if (!String(activeDoc.name || "").startsWith("示例-")) return;
    if (auditResultsByDoc[activeDoc.id] || auditingDocIds[activeDoc.id]) return;
    if (autoAuditedRef.current.has(activeDoc.id)) return;
    autoAuditedRef.current.add(activeDoc.id);
    const targetId = activeDoc.id;
    const defaultFocus = defaultFocusForDocName(activeDoc.name);
    setAuditingDocIds((prev) => ({ ...prev, [targetId]: true }));
    postJson(`/api/zhihu/documents/${encodeURIComponent(targetId)}/audit`, {
      focus: defaultFocus,
      simulate_tamper: false,
    })
      .then((res) => {
        setAuditResultsByDoc((prev) => ({ ...prev, [targetId]: res }));
        setReportTab(res?.restore_result?.ok ? "restored" : "redacted");
      })
      .catch(() => {})
      .finally(() => {
        setAuditingDocIds((prev) => ({ ...prev, [targetId]: false }));
      });
  }, [isActive, activeDoc?.id, activeDoc?.name, activeDoc?.ready_for_airlock, auditResultsByDoc, auditingDocIds]);

  // Auto-fetch relevant Zhihu peer pitfalls once per document (without resetting existing audit results!)
  useEffect(() => {
    setShowOutbound(false);
    setPitfallError("");
    setCustomQuery("");
    setPostResult(null);
    setError("");
    if (!activeDoc?.id || !activeDoc.ready_for_airlock) return;
    if (pitfallResultsByDoc[activeDoc.id]) return;
    let cancelled = false;
    const targetId = activeDoc.id;
    setSearchingPitfalls(true);
    postJson(`/api/zhihu/documents/${encodeURIComponent(targetId)}/pitfalls`, { limit: 4 })
      .then((res) => {
        if (!cancelled) {
          setPitfallResultsByDoc((prev) => ({ ...prev, [targetId]: res }));
        }
      })
      .catch(() => {})
      .finally(() => {
        if (!cancelled) setSearchingPitfalls(false);
      });
    return () => {
      cancelled = true;
    };
  }, [activeDoc?.id, activeDoc?.ready_for_airlock, pitfallResultsByDoc]);

  const selectDoc = (docId) => {
    setActiveDocId(docId);
    setFocusTouched(false);
    onSelectDocId?.(docId);
  };

  const handleCopy = async (key, text) => {
    try {
      await navigator.clipboard.writeText(text || "");
      setCopiedKey(key);
      setTimeout(() => setCopiedKey((prev) => (prev === key ? "" : prev)), 2000);
    } catch {
      /* ignore */
    }
  };

  const runAudit = async (simulateTamper = false) => {
    if (!activeDoc?.id) return;
    const targetId = activeDoc.id;
    setError("");
    if (simulateTamper) {
      setTamperTesting(true);
      try {
        const res = await postJson(`/api/zhihu/documents/${encodeURIComponent(targetId)}/audit`, {
          focus: focus.trim() || AUDIT_PRESETS[0].focus,
          simulate_tamper: true,
        });
        setTamperResultsByDoc((prev) => ({ ...prev, [targetId]: res }));
      } catch (err) {
        setError(err?.message || "防错拦截演练失败");
      } finally {
        setTamperTesting(false);
      }
      return;
    }

    setTamperResultsByDoc((prev) => {
      if (!prev[targetId]) return prev;
      const copy = { ...prev };
      delete copy[targetId];
      return copy;
    });
    setAuditingDocIds((prev) => ({ ...prev, [targetId]: true }));
    setAuditElapsedByDoc((prev) => ({ ...prev, [targetId]: 0 }));
    try {
      const res = await postJson(`/api/zhihu/documents/${encodeURIComponent(targetId)}/audit`, {
        focus: focus.trim() || AUDIT_PRESETS[0].focus,
        simulate_tamper: false,
      });
      setAuditResultsByDoc((prev) => ({ ...prev, [targetId]: res }));
      setReportTab(res?.restore_result?.ok ? "restored" : "redacted");
      onAuditBgChange?.({ running: false, elapsed: 0, justFinished: true });
    } catch (err) {
      setError(err?.message || "知乎直答审单请求失败");
    } finally {
      setAuditingDocIds((prev) => ({ ...prev, [targetId]: false }));
    }
  };

  const runPitfalls = async (overrideQuery) => {
    if (!activeDoc?.id) return;
    const targetId = activeDoc.id;
    setSearchingPitfalls(true);
    setPitfallError("");
    try {
      const q = overrideQuery !== undefined ? overrideQuery : customQuery.trim();
      const res = await postJson(`/api/zhihu/documents/${encodeURIComponent(targetId)}/pitfalls`, {
        custom_query: q || null,
        limit: 6,
      });
      setPitfallResultsByDoc((prev) => ({ ...prev, [targetId]: res }));
    } catch (err) {
      setPitfallError(err?.message || "知乎搜索匹配失败");
    } finally {
      setSearchingPitfalls(false);
    }
  };

  const runSafePost = async (typeOverride) => {
    if (!activeDoc?.id) return;
    const chosenType = typeOverride || postType;
    setPostType(chosenType);
    setPostModalOpen(true);
    setBuildingPost(true);
    setError("");
    try {
      const res = await postJson(`/api/zhihu/documents/${encodeURIComponent(activeDoc.id)}/safe-post`, {
        post_type: chosenType,
        extra_question: extraQuestion.trim(),
      });
      setPostResult(res);
    } catch (err) {
      setError(err?.message || "生成匿名求助帖失败");
    } finally {
      setBuildingPost(false);
    }
  };

  const placeholderTokensInReply = useMemo(() => {
    const reply = auditResult?.redacted_reply || "";
    const matches = reply.match(/\{\{[^{}]+\}\}/g) || [];
    return Array.from(new Set(matches));
  }, [auditResult?.redacted_reply]);

  return (
    <div className="zhihu-workspace">
      {/* Left rail: Synced documents from File Redaction Workbench */}
      <aside className="zhihu-rail">
        <div className="zhihu-rail-head">
          <div>
            <strong>已脱敏文件</strong>
            <span>PDF · Word · Excel · PPT · TXT</span>
          </div>
          <button
            type="button"
            className="zhihu-icon-btn"
            title="刷新"
            onClick={fetchDocs}
            disabled={loadingDocs}
          >
            <RefreshCw size={14} className={loadingDocs ? "spin" : ""} />
          </button>
        </div>

        <button type="button" className="zhihu-btn-secondary zhihu-rail-upload-btn" onClick={onGoRedact}>
          <Upload size={14} />
          <span>上传新文件</span>
        </button>

        <div className="zhihu-rail-list">
          {docs.length === 0 && !loadingDocs ? (
            <div className="zhihu-rail-empty">暂无已脱敏文件</div>
          ) : (
            docs.map((doc) => {
              const selected = activeDoc?.id === doc.id;
              return (
                <button
                  key={doc.id}
                  type="button"
                  className={`zhihu-doc-item ${selected ? "is-active" : ""}`}
                  onClick={() => selectDoc(doc.id)}
                >
                  <div className="zhihu-doc-name">
                    <FileText size={14} />
                    <span>{doc.name}</span>
                  </div>
                  <div className="zhihu-doc-meta">
                    {doc.ready_for_airlock ? (
                      <span className="zhihu-meta-ok">{doc.entity_count} 处已脱敏</span>
                    ) : (
                      <span className="zhihu-meta-warn">未脱敏</span>
                    )}
                  </div>
                </button>
              );
            })
          )}
        </div>
      </aside>

      {/* Main unified canvas */}
      <div className="zhihu-main" role="region" aria-label="知乎直答安全审单工作区">
        {error && (
          <div className="zhihu-alert-error" role="alert">
            <AlertTriangle size={16} />
            <span>{error}</span>
            <button type="button" onClick={() => setError("")}>
              关闭
            </button>
          </div>
        )}

        {!activeDoc || !activeDoc.ready_for_airlock ? (
          <section className="zhihu-empty-card">
            <div className="zhihu-empty-kicker">本地先脱敏 · 再问知乎直答</div>
            <h2>先选一份已脱敏的文件，即可开始安全审单</h2>
            <p>
              您可以在「文件脱敏」上传自己的 PDF / Word / Excel / PPT / TXT 文件，或一键恢复 5 份已脱敏的多格式演示示例。
              所有客户名、底价、账号都会留在本地，不会发给云端 AI。
            </p>
            <div className="zhihu-empty-actions">
              <button
                type="button"
                className="primary-action"
                disabled={restoringSamples}
                onClick={async () => {
                  await onRestoreSamples?.();
                  fetchDocs();
                }}
              >
                <Sparkles size={14} />
                <span>{restoringSamples ? "正在加载示例…" : "恢复 5 份默认演示示例"}</span>
              </button>
              <button type="button" className="zhihu-btn-secondary" onClick={onGoRedact}>
                <Upload size={14} />
                <span>去上传新文件</span>
              </button>
            </div>
          </section>
        ) : (
          <div className="zhihu-stack">
            {/* Minimal 1-line Airlock Pipeline Bar */}
            <section className="zhihu-flow-strip is-compact" aria-label="安全审单流程">
              <div className="zhihu-flow-step is-done">
                <span className="zhihu-flow-num">1</span>
                <strong>本地已隐 {activeDoc.entity_count} 处</strong>
              </div>
              <ArrowRight size={13} className="zhihu-flow-arrow" />
              <div className={`zhihu-flow-step ${auditResult ? "is-done" : "is-current"}`}>
                <span className="zhihu-flow-num">2</span>
                <strong>匿名直连知乎直答</strong>
              </div>
              <ArrowRight size={13} className="zhihu-flow-arrow" />
              <div className={`zhihu-flow-step ${auditResult?.restore_result?.ok ? "is-done" : ""}`}>
                <span className="zhihu-flow-num">3</span>
                <strong>本地无损还原 · 0 泄漏</strong>
              </div>
              <button
                type="button"
                className="zhihu-btn-ghost sm zhihu-flow-cta"
                onClick={() => runSafePost("question")}
                title="生成防开盒匿名知乎求助帖"
              >
                <Share2 size={13} />
                <span>生成匿名知乎帖</span>
              </button>
            </section>

            {/* Section 1: Compact Audit Command Bar */}
            <section className="zhihu-card zhihu-audit-card">
              <div className="zhihu-card-head">
                <div className="zhihu-doc-heading">
                  <h2>知乎直答审单</h2>
                  <span className="zhihu-doc-pill">{activeDoc.name}</span>
                </div>
                <div className="zhihu-preset-list">
                  {AUDIT_PRESETS.map((p) => (
                    <button
                      key={p.label}
                      type="button"
                      className={`zhihu-chip-btn ${focus === p.focus ? "is-selected" : ""}`}
                      onClick={() => {
                        setFocus(p.focus);
                        setFocusTouched(true);
                      }}
                    >
                      {p.label}
                    </button>
                  ))}
                </div>
              </div>

              <textarea
                className="zhihu-textarea"
                rows={2}
                value={focus}
                onChange={(e) => {
                  setFocus(e.target.value);
                  setFocusTouched(true);
                }}
                placeholder="输入审单重点…"
              />

              <div className="zhihu-action-row">
                <button
                  type="button"
                  className={`primary-action ${auditing ? "is-auditing" : ""}`}
                  disabled={auditing}
                  onClick={() => runAudit(false)}
                >
                  {auditing ? <RefreshCw size={14} className="spin" /> : <Send size={14} />}
                  <span>
                    {auditing
                      ? `审单中（${auditElapsed}s · 切页不中断）…`
                      : auditResult && !auditResult.tamper_simulated
                        ? "重新安全审单"
                        : "开始安全审单"}
                  </span>
                </button>
                <button
                  type="button"
                  className="zhihu-btn-secondary"
                  disabled={tamperTesting}
                  title="模拟 AI 篡改编号，演练 Fail-Closed 熔断（不耗配额）"
                  onClick={() => runAudit(true)}
                >
                  <ShieldAlert size={14} />
                  <span>{tamperTesting ? "演练中…" : "防错熔断演练"}</span>
                </button>
              </div>
            </section>

            {/* Audit Results: Unified Proof Header + Highlighted Report */}
            {auditResult && (
              <>
                {!auditResult.restore_result?.ok ? (
                  <section className="zhihu-card zhihu-pane-card is-blocked">
                    <div className="zhihu-fail-closed">
                      <div className="zhihu-fail-header-row">
                        <div className="zhihu-fail-title">
                          <ShieldAlert size={18} />
                          <span>Fail-Closed 熔断：检测到异常或篡改编号，已中止还原</span>
                        </div>
                        {activeDoc?.id && tamperResultsByDoc[activeDoc.id] && (
                          <button
                            type="button"
                            className="zhihu-btn-secondary sm"
                            onClick={() =>
                              setTamperResultsByDoc((prev) => {
                                const copy = { ...prev };
                                delete copy[activeDoc.id];
                                return copy;
                              })
                            }
                          >
                            <span>{normalAuditResult ? "退出防错演示 · 返回正常还原报告" : "关闭演示"}</span>
                          </button>
                        )}
                      </div>
                      <p>{auditResult.restore_result?.error}</p>
                      <div className="zhihu-fail-tokens">
                        <span>异常编号：</span>
                        {(auditResult.restore_result?.unmatched_placeholders || []).map((tok) => (
                          <code key={tok}>{tok}</code>
                        ))}
                      </div>
                    </div>
                  </section>
                ) : (
                  <section className="zhihu-card zhihu-report-card">
                    <div className="zhihu-report-proof-bar">
                      <div className="zhihu-receipt-left">
                        <span className="zhihu-ok-pill">
                          <CheckCircle2 size={13} />
                          0 泄漏
                        </span>
                        <span className="zhihu-receipt-sub">
                          保护 <strong>{auditResult.outbound_audit?.protected_count}</strong> 项 · 还原{" "}
                          <strong>{auditResult.restore_result.replaced_count}</strong> 处 ·{" "}
                          {auditResult.api_mode === "live" ? `实时 ${auditResult.model_used}` : "离线回放"}
                        </span>
                      </div>
                      <div className="zhihu-action-row">
                        <button
                          type="button"
                          className="zhihu-btn-ghost sm"
                          onClick={() => setShowOutbound((v) => !v)}
                        >
                          {showOutbound ? <EyeOff size={13} /> : <Eye size={13} />}
                          <span>{showOutbound ? "收起出境稿" : "查看出境稿"}</span>
                        </button>
                        <button
                          type="button"
                          className="zhihu-btn-secondary sm"
                          onClick={() =>
                            handleCopy(
                              "report",
                              reportTab === "restored"
                                ? auditResult.restore_result?.restored_text
                                : auditResult.redacted_reply
                            )
                          }
                        >
                          <Copy size={13} />
                          <span>{copiedKey === "report" ? "已复制" : "复制"}</span>
                        </button>
                      </div>
                    </div>

                    {auditResult.notice && auditResult.api_mode !== "live" && (
                      <div className="zhihu-notice-bar zhihu-notice-inset">{auditResult.notice}</div>
                    )}

                    {showOutbound && (
                      <div className="zhihu-outbound-drawer">
                        <pre className="zhihu-outbound-pre">{auditResult.outbound_text || auditResult.outbound_text_preview}</pre>
                      </div>
                    )}

                    <div className="zhihu-report-head">
                      <div className="zhihu-seg-mini">
                        <button
                          type="button"
                          className={reportTab === "restored" ? "active" : ""}
                          onClick={() => setReportTab("restored")}
                        >
                          <Lock size={13} />
                          <span>本地还原版（绿标为真名）</span>
                        </button>
                        <button
                          type="button"
                          className={reportTab === "redacted" ? "active" : ""}
                          onClick={() => setReportTab("redacted")}
                        >
                          <ShieldCheck size={13} />
                          <span>知乎直答匿名原稿</span>
                        </button>
                      </div>
                    </div>

                    <div className="zhihu-markdown zhihu-markdown-full">
                      {reportTab === "restored" ? (
                        <HighlightedMarkdown
                          content={auditResult.restore_result?.restored_text || ""}
                          terms={auditResult.restore_result?.restored_values || []}
                          highlightKind="restored"
                        />
                      ) : (
                        <HighlightedMarkdown
                          content={auditResult.redacted_reply || ""}
                          terms={placeholderTokensInReply}
                          highlightKind="placeholder"
                        />
                      )}
                    </div>
                  </section>
                )}
              </>
            )}

            {/* Section 2: Real Zhihu Peer Pitfalls */}
            <section className="zhihu-card">
              <div className="zhihu-card-head">
                <div className="zhihu-doc-heading">
                  <h2>知乎同行避坑实录</h2>
                  {pitfallResult?.outbound_audit?.passed && (
                    <span className="zhihu-ok-pill">
                      <CheckCircle2 size={12} />
                      检索词 0 泄漏
                    </span>
                  )}
                </div>
              </div>

              <div className="zhihu-search-bar">
                <input
                  type="text"
                  value={customQuery}
                  onChange={(e) => setCustomQuery(e.target.value)}
                  onKeyDown={(e) => e.key === "Enter" && runPitfalls()}
                  placeholder="搜通用风险词（如 信用证软条款；输入客户名将触发 422 拦截）"
                />
                <button
                  type="button"
                  className="zhihu-btn-secondary"
                  disabled={searchingPitfalls}
                  onClick={() => runPitfalls()}
                >
                  <Search size={14} />
                  <span>{searchingPitfalls ? "搜索中…" : "搜索"}</span>
                </button>
              </div>

              {pitfallError && (
                <div className="zhihu-alert-error" style={{ marginTop: 10 }} role="alert">
                  <ShieldAlert size={15} />
                  <span>{pitfallError}</span>
                </div>
              )}

              {pitfallResult?.items?.length > 0 && (
                <div className="zhihu-pitfall-grid" style={{ marginTop: 14 }}>
                  {pitfallResult.items.map((item, idx) => (
                    <article key={`${item.title}-${idx}`} className="zhihu-pitfall-card-flat">
                      <div className="zhihu-pitfall-top">
                        <span className="zhihu-risk-tag">{item.risk_tag}</span>
                        <span className="zhihu-vote-tag">
                          {(item.vote_up_count || 0) > 0 ? `▲ ${item.vote_up_count} 赞同` : "知乎实务回答"}
                        </span>
                      </div>
                      <h3>{item.title}</h3>
                      <div className="zhihu-author-line">
                        <strong>{item.author_name}</strong>
                        {item.author_badge && <span>· {item.author_badge}</span>}
                      </div>
                      <p className="zhihu-excerpt">{item.excerpt}</p>
                      <div className="zhihu-pitfall-foot">
                        <span>关键词：{item.query_used}</span>
                        <a
                          className="zhihu-link-btn"
                          href={item.url}
                          target="_blank"
                          rel="noopener noreferrer"
                        >
                          <span>{pitfallResult?.api_mode === "live" ? "去知乎看原回答" : "在知乎搜索同类实录"}</span>
                          <ExternalLink size={12} />
                        </a>
                      </div>
                    </article>
                  ))}
                </div>
              )}
            </section>
          </div>
        )}
      </div>

      {/* On-demand Modal: Anonymous Zhihu Post Generator */}
      {postModalOpen && (
        <div className="zhihu-modal-backdrop" onClick={() => setPostModalOpen(false)}>
          <div className="zhihu-modal zhihu-post-modal" onClick={(e) => e.stopPropagation()}>
            <div className="zhihu-modal-head">
              <div>
                <h2>一键生成匿名知乎求助帖（防暴露客户与底价）</h2>
                <p>
                  自动把脱敏编号转换成自然可读的「某合作企业A / 对接人甲」，保留完整合同条款逻辑，直接复制发到知乎问一线专家。
                </p>
              </div>
              <button type="button" className="logout-btn" onClick={() => setPostModalOpen(false)}>
                <X size={16} />
              </button>
            </div>

            <div className="zhihu-post-modal-bar">
              <div className="zhihu-seg-mini">
                {[
                  { id: "question", label: "知乎提问" },
                  { id: "answer", label: "知乎回答 / 专栏" },
                  { id: "pin", label: "知乎想法" },
                ].map((opt) => (
                  <button
                    key={opt.id}
                    type="button"
                    className={postType === opt.id ? "active" : ""}
                    onClick={() => runSafePost(opt.id)}
                  >
                    {opt.label}
                  </button>
                ))}
              </div>
              <div className="zhihu-action-row">
                {postResult && (
                  <>
                    <button
                      type="button"
                      className="zhihu-btn-secondary sm"
                      onClick={() => handleCopy("post", `${postResult.title}\n\n${postResult.body_markdown}`)}
                    >
                      <Copy size={13} />
                      <span>{copiedKey === "post" ? "已复制" : "一键复制全文"}</span>
                    </button>
                    <a
                      className="primary-action zhihu-modal-link-btn"
                      href={postResult.zhihu_compose_url}
                      target="_blank"
                      rel="noopener noreferrer"
                    >
                      <span>去知乎发布</span>
                      <ExternalLink size={13} />
                    </a>
                  </>
                )}
              </div>
            </div>

            <div className="zhihu-search-bar" style={{ marginBottom: 12 }}>
              <input
                type="text"
                value={extraQuestion}
                onChange={(e) => setExtraQuestion(e.target.value)}
                placeholder="补充你想问知乎老手的具体问题（可选）"
              />
              <button
                type="button"
                className="zhihu-btn-secondary"
                disabled={buildingPost}
                onClick={() => runSafePost(postType)}
              >
                <Sparkles size={14} />
                <span>{buildingPost ? "生成中…" : "重新生成"}</span>
              </button>
            </div>

            {postResult && (
              <div className="zhihu-post-modal-body">
                <div className="zhihu-post-title-box">
                  <span>建议标题</span>
                  <strong>{postResult.title}</strong>
                </div>
                <div className="zhihu-topic-row" style={{ marginBottom: 10 }}>
                  <span className="zhihu-ok-pill">
                    <CheckCircle2 size={12} />
                    已隐匿 {postResult.outbound_audit?.protected_count} 处 · 0 泄漏
                  </span>
                  {(postResult.suggested_topics || []).map((t) => (
                    <span key={t} className="zhihu-topic-pill">
                      #{t}
                    </span>
                  ))}
                </div>
                <div className="zhihu-markdown zhihu-post-md">
                  <ReactMarkdown remarkPlugins={[remarkGfm]}>{postResult.body_markdown}</ReactMarkdown>
                </div>
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
