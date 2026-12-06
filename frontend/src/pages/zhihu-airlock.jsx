import React, { useCallback, useEffect, useState } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import {
  AlertTriangle,
  CheckCircle2,
  Copy,
  ExternalLink,
  FileText,
  RefreshCw,
  Search,
  Send,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
} from "lucide-react";
import { getJson, postJson } from "../app/api";

const AUDIT_PRESETS = [
  {
    label: "L/C 软条款 & OA 账期排雷",
    prompt:
      "审阅这份跨境 OEM 合同里的 OA 90 天账期、信用证（L/C）软条款、买方个人签字检验证书陷阱与付款风险，给出可直接发给买家的谈判修改建议。",
  },
  {
    label: "欧盟 GDPR / 数据出境体检",
    prompt:
      "从欧盟 GDPR 第 44 条与我国数据出境合规视角，排查设备日志回传与无限连带罚款条款红线，给出端侧脱敏与责任封顶修改方案。",
  },
  {
    label: "英文 D/P 拒付与 BEC 账号诈骗",
    prompt:
      "分析这封英文外贸邮件中的临时改 D/P 托收风险、追溯扣款陷阱与变更第三国 IBAN 账户的 BEC 诈骗信号，起草专业强硬的回复要点。",
  },
  {
    label: "OEM 模具费与知识产权归属",
    prompt:
      "审查 OEM 模具垫付费用、背景知识产权（Background IP）与固件源码独占归属条款是否失衡，给出对赌与保护方案。",
  },
];

export function ZhihuAirlockPage({
  mode = "audit",
  samples = [],
  zhihuStatus = null,
  preferredDocId = "",
  preferredFocus = "",
  onSelectDocId,
  onLoadSample,
  loadingSampleId = "",
}) {
  const [docs, setDocs] = useState([]);
  const [docsLoading, setDocsLoading] = useState(true);
  const [activeDocId, setActiveDocId] = useState(preferredDocId || "");

  // Audit state
  const [focus, setFocus] = useState(preferredFocus || AUDIT_PRESETS[0].prompt);
  const [auditLoading, setAuditLoading] = useState(false);
  const [auditResult, setAuditResult] = useState(null);
  const [showOutbound, setShowOutbound] = useState(false);

  // Pitfalls state
  const [customQuery, setCustomQuery] = useState("");
  const [pitfallLoading, setPitfallLoading] = useState(false);
  const [pitfallResult, setPitfallResult] = useState(null);

  // Safe post state
  const [postType, setPostType] = useState("question");
  const [extraQuestion, setExtraQuestion] = useState("");
  const [safePostLoading, setSafePostLoading] = useState(false);
  const [safePostResult, setSafePostResult] = useState(null);

  const [error, setError] = useState("");
  const [toast, setToast] = useState("");

  const showToast = (msg) => {
    setToast(msg);
    setTimeout(() => setToast((prev) => (prev === msg ? "" : prev)), 2500);
  };

  const fetchDocs = useCallback(async () => {
    setDocsLoading(true);
    try {
      const data = await getJson("/api/zhihu/documents");
      const list = data?.documents || [];
      setDocs(list);
      setActiveDocId((prev) => {
        if (preferredDocId && list.some((d) => d.id === preferredDocId)) return preferredDocId;
        if (prev && list.some((d) => d.id === prev)) return prev;
        const firstReady = list.find((d) => d.ready_for_airlock) || list[0];
        return firstReady ? firstReady.id : "";
      });
    } catch (err) {
      setError(err?.message || "读取文档列表失败");
    } finally {
      setDocsLoading(false);
    }
  }, [preferredDocId]);

  useEffect(() => {
    fetchDocs();
  }, [fetchDocs]);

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

  const activeDoc = docs.find((d) => d.id === activeDocId) || null;

  const selectDoc = (id) => {
    setActiveDocId(id);
    onSelectDocId?.(id);
    setAuditResult(null);
    setPitfallResult(null);
    setSafePostResult(null);
    setError("");
  };

  const runAudit = async (simulateTamper = false) => {
    if (!activeDoc) return;
    setAuditLoading(true);
    setError("");
    try {
      const res = await postJson(`/api/zhihu/documents/${encodeURIComponent(activeDoc.id)}/audit`, {
        focus,
        simulate_tamper: simulateTamper,
      });
      setAuditResult(res);
      showToast(
        simulateTamper
          ? "Fail-Closed 熔断演示已触发：成功拦截异常占位符！"
          : `零泄漏校验通过，已本地精准还原 ${res.restore_result.replaced_count} 处敏感实体`
      );
    } catch (err) {
      setError(err?.message || "知乎直答安全审单失败");
    } finally {
      setAuditLoading(false);
    }
  };

  const runPitfalls = useCallback(
    async (queryOverride) => {
      if (!activeDoc) return;
      setPitfallLoading(true);
      setError("");
      try {
        const q = queryOverride !== undefined ? queryOverride : customQuery;
        const res = await postJson(
          `/api/zhihu/documents/${encodeURIComponent(activeDoc.id)}/pitfalls`,
          { custom_query: q.trim() || null, limit: 6 }
        );
        setPitfallResult(res);
      } catch (err) {
        setError(err?.message || "匹配知乎避坑实录失败");
      } finally {
        setPitfallLoading(false);
      }
    },
    [activeDoc, customQuery]
  );

  const runSafePost = useCallback(
    async (typeOverride) => {
      if (!activeDoc) return;
      const chosen = typeOverride || postType;
      setSafePostLoading(true);
      setError("");
      try {
        const res = await postJson(
          `/api/zhihu/documents/${encodeURIComponent(activeDoc.id)}/safe-post`,
          { post_type: chosen, extra_question: extraQuestion }
        );
        setSafePostResult(res);
      } catch (err) {
        setError(err?.message || "生成防开盒知乎帖失败");
      } finally {
        setSafePostLoading(false);
      }
    },
    [activeDoc, postType, extraQuestion]
  );

  useEffect(() => {
    if (!activeDoc || !activeDoc.ready_for_airlock) return;
    if (mode === "pitfalls" && !pitfallResult && !pitfallLoading) {
      runPitfalls("");
    }
    if (mode === "post" && !safePostResult && !safePostLoading) {
      runSafePost(postType);
    }
  }, [mode, activeDoc, pitfallResult, pitfallLoading, safePostResult, safePostLoading, postType, runPitfalls, runSafePost]);

  const copyText = async (text, label) => {
    try {
      await navigator.clipboard.writeText(text);
      showToast(`已复制${label}`);
    } catch {
      showToast("复制失败，请手动复制");
    }
  };

  return (
    <div className="zhihu-workspace">
      {toast && <div className="zhihu-shell-toast">{toast}</div>}

      {/* Left quiet Apple rail: Document library synced from Data Redaction workbench */}
      <aside className="zhihu-rail">
        <div className="zhihu-rail-head">
          <div>
            <strong>已脱敏文档库</strong>
            <span>来自「数据脱敏」工作台（支持全格式）</span>
          </div>
          <button type="button" className="zhihu-icon-btn" onClick={fetchDocs} title="刷新列表">
            <RefreshCw size={14} />
          </button>
        </div>

        <div className="zhihu-rail-list">
          {docsLoading ? (
            <div className="zhihu-rail-empty">加载文档中…</div>
          ) : docs.length === 0 ? (
            <div className="zhihu-rail-empty">
              <p>当前还没有已脱敏文档。可直接一键载入下方跨境样稿，或先在「数据脱敏」上传 Word / PDF / Excel 合同。</p>
            </div>
          ) : (
            docs.map((d) => (
              <button
                key={d.id}
                type="button"
                className={`zhihu-doc-item ${d.id === activeDocId ? "is-active" : ""}`}
                onClick={() => selectDoc(d.id)}
              >
                <div className="zhihu-doc-name">
                  <FileText size={14} />
                  <span>{d.name}</span>
                </div>
                <div className="zhihu-doc-meta">
                  <span className={d.ready_for_airlock ? "zhihu-meta-ok" : "zhihu-meta-warn"}>
                    {d.ready_for_airlock ? `已保护 ${d.entity_count} 处` : "待脱敏"}
                  </span>
                </div>
              </button>
            ))
          )}
        </div>

        <div className="zhihu-rail-samples">
          <div className="zhihu-rail-subhead">
            <Sparkles size={13} />
            <span>一键载入 S3 跨境演示样稿</span>
          </div>
          {samples.map((s) => (
            <button
              key={s.id}
              type="button"
              className="zhihu-mini-sample"
              disabled={Boolean(loadingSampleId)}
              onClick={() => onLoadSample?.(s.id)}
            >
              <span className="zhihu-sample-badge">{s.category}</span>
              <strong>{s.title}</strong>
            </button>
          ))}
        </div>
      </aside>

      {/* Main content area */}
      <section className="zhihu-main">
        {error && (
          <div className="zhihu-alert-error">
            <AlertTriangle size={16} />
            <span>{error}</span>
            <button type="button" onClick={() => setError("")}>关闭</button>
          </div>
        )}

        {!activeDoc ? (
          <div className="zhihu-empty-card">
            <div className="zhihu-empty-kicker">知乎黑客松 S3 · AI × 出海 隐私合规基础设施</div>
            <h2>先选一份文档，即可开启零泄漏知乎生态闭环</h2>
            <p>
              无论你在「数据脱敏」工作台上传的是 Word、Excel、PPT、扫描件 PDF 还是中英外贸合同，只要完成本地可逆脱敏，就能在这里零泄漏调用<strong>知乎直答 Agent</strong>审单、匹配<strong>知乎高赞避坑实录</strong>，并一键生成<strong>防开盒知乎求助帖</strong>。
            </p>
            <div className="zhihu-empty-actions">
              {samples.slice(0, 2).map((s, idx) => (
                <button
                  key={s.id}
                  type="button"
                  className={idx === 0 ? "primary-action" : "zhihu-btn-secondary"}
                  disabled={Boolean(loadingSampleId)}
                  onClick={() => onLoadSample?.(s.id)}
                >
                  <Sparkles size={14} />
                  <span>{loadingSampleId === s.id ? "正在本地脱敏…" : `一键载入：${s.title}`}</span>
                </button>
              ))}
            </div>
          </div>
        ) : mode === "audit" ? (
          <div className="zhihu-stack">
            <div className="zhihu-card">
              <div className="zhihu-card-head">
                <div>
                  <h2>安全问知乎直答 Agent · 出境前零泄漏校验 + 本地 Fail-Closed 严格还原</h2>
                  <p>
                    当前文档：<strong>{activeDoc.name}</strong>（本地已保护 <strong>{activeDoc.entity_count}</strong> 处敏感实体，通道：{zhihuStatus?.mode === "live" ? "知乎开放平台实时 API" : "离线演示模式"}）
                  </p>
                </div>
              </div>

              <div className="zhihu-preset-list">
                {AUDIT_PRESETS.map((p) => (
                  <button
                    key={p.label}
                    type="button"
                    className="zhihu-chip-btn"
                    onClick={() => setFocus(p.prompt)}
                  >
                    {p.label}
                  </button>
                ))}
              </div>

              <textarea
                className="zhihu-textarea"
                rows={2}
                value={focus}
                onChange={(e) => setFocus(e.target.value)}
                placeholder="输入你希望知乎直答重点排雷的跨境条款或合规方向…"
              />

              <div className="zhihu-action-row">
                <button
                  type="button"
                  className="primary-action"
                  disabled={auditLoading || !activeDoc.ready_for_airlock}
                  onClick={() => runAudit(false)}
                >
                  <Send size={14} />
                  <span>{auditLoading ? "零泄漏校验 & 调用知乎直答中…" : "安全问知乎直答并本地严格还原"}</span>
                </button>
                <button
                  type="button"
                  className="zhihu-btn-danger"
                  disabled={auditLoading || !activeDoc.ready_for_airlock}
                  onClick={() => runAudit(true)}
                >
                  <ShieldAlert size={14} />
                  <span>模拟 AI 篡改占位符（演示 Fail-Closed 熔断）</span>
                </button>
              </div>
            </div>

            {auditResult && (
              <>
                <div className="zhihu-receipt-card">
                  <div className="zhihu-receipt-row">
                    <div className="zhihu-receipt-left">
                      <span className="zhihu-ok-pill">
                        <ShieldCheck size={14} />
                        出境前取证校验通过 · 原文泄漏 {auditResult.outbound_audit.leaked_count} 处
                      </span>
                      <span className="zhihu-receipt-sub">
                        保护 {auditResult.outbound_audit.protected_count} 项映射实体 · 模型 {auditResult.model_used} · {auditResult.elapsed_ms} ms
                      </span>
                    </div>
                    <button
                      type="button"
                      className="zhihu-btn-secondary sm"
                      onClick={() => setShowOutbound((v) => !v)}
                    >
                      {showOutbound ? "收起出境载荷" : "核验实际发往知乎直答的脱敏正文"}
                    </button>
                  </div>
                  <div className="zhihu-compliance-row">
                    {auditResult.outbound_audit.compliance_tags.map((t) => (
                      <span key={t} className="zhihu-compliance-tag">
                        <CheckCircle2 size={12} /> {t}
                      </span>
                    ))}
                  </div>
                  {auditResult.notice && <div className="zhihu-notice-line">{auditResult.notice}</div>}
                  {showOutbound && (
                    <pre className="zhihu-outbound-pre">{auditResult.outbound_text_preview}</pre>
                  )}
                </div>

                <div className="zhihu-split-two">
                  <div className="zhihu-card zhihu-pane-card">
                    <div className="zhihu-pane-head">
                      <strong>知乎直答返回的脱敏分析（云端仅见占位符）</strong>
                      <button
                        type="button"
                        className="zhihu-btn-secondary sm"
                        onClick={() => copyText(auditResult.redacted_reply, "脱敏审单报告")}
                      >
                        <Copy size={13} /> 复制
                      </button>
                    </div>
                    <div className="zhihu-markdown">
                      <ReactMarkdown remarkPlugins={[remarkGfm]}>
                        {auditResult.redacted_reply}
                      </ReactMarkdown>
                    </div>
                  </div>

                  <div className={`zhihu-card zhihu-pane-card ${auditResult.restore_result.ok ? "is-restored" : "is-blocked"}`}>
                    {auditResult.restore_result.ok ? (
                      <>
                        <div className="zhihu-pane-head is-green">
                          <strong>
                            本地 100% 严格还原后的真实审单报告（精准还原 {auditResult.restore_result.replaced_count} 处）
                          </strong>
                          <button
                            type="button"
                            className="zhihu-btn-secondary sm"
                            onClick={() =>
                              copyText(auditResult.restore_result.restored_text || "", "还原真稿")
                            }
                          >
                            <Copy size={13} /> 复制真稿
                          </button>
                        </div>
                        <div className="zhihu-markdown">
                          <ReactMarkdown remarkPlugins={[remarkGfm]}>
                            {auditResult.restore_result.restored_text || ""}
                          </ReactMarkdown>
                        </div>
                      </>
                    ) : (
                      <div className="zhihu-fail-closed">
                        <div className="zhihu-fail-title">
                          <ShieldAlert size={20} />
                          <span>Fail-Closed 严格还原已自动熔断！</span>
                        </div>
                        <p>{auditResult.restore_result.error}</p>
                        <div className="zhihu-fail-tokens">
                          <span>拦截到的异常占位符：</span>
                          {auditResult.restore_result.unmatched_placeholders.map((tok) => (
                            <code key={tok}>{tok}</code>
                          ))}
                        </div>
                        <p className="zhihu-fail-note">
                          外部大模型偶发会出现幻觉、改坏占位符编号。青椒商业级严格还原器采用 Fail-Closed 策略：只要发现任一未知占位符立即中止并高亮报警，绝不静默输出残缺脏合同。
                        </p>
                      </div>
                    )}
                  </div>
                </div>
              </>
            )}
          </div>
        ) : mode === "pitfalls" ? (
          <div className="zhihu-stack">
            <div className="zhihu-card">
              <div className="zhihu-card-head">
                <div>
                  <h2>知乎真实外贸 / 合规避坑实录（零隐私风险词检索）</h2>
                  <p>
                    自动从脱敏文档中提取不含任何客户名、金额或账号的风险标签，通过 <code>zhihu_search</code> 匹配知乎高赞一线从业者的真实踩坑经验。
                  </p>
                </div>
              </div>
              <div className="zhihu-search-bar">
                <input
                  type="text"
                  value={customQuery}
                  onChange={(e) => setCustomQuery(e.target.value)}
                  placeholder="可选：输入不含客户隐私的检索词（试试输入原合同客户名 Nordlicht 验证 422 气闸拦截！）"
                />
                <button
                  type="button"
                  className="primary-action"
                  disabled={pitfallLoading}
                  onClick={() => runPitfalls()}
                >
                  <Search size={14} />
                  <span>{pitfallLoading ? "检索知乎中…" : "检索高赞避坑"}</span>
                </button>
                <button
                  type="button"
                  className="zhihu-btn-secondary"
                  disabled={pitfallLoading}
                  onClick={() => {
                    setCustomQuery("");
                    runPitfalls("");
                  }}
                >
                  按合同自动抽取
                </button>
              </div>
            </div>

            {pitfallResult && (
              <>
                <div className="zhihu-receipt-card">
                  <div className="zhihu-receipt-row">
                    <div className="zhihu-receipt-left">
                      <span className="zhihu-ok-pill">
                        <ShieldCheck size={14} /> 检索词零泄漏校验通过 · 0 处客户隐私外发
                      </span>
                      <span className="zhihu-receipt-sub">
                        风险标签：{pitfallResult.risk_tags.join(" · ")}
                      </span>
                    </div>
                  </div>
                  <div className="zhihu-notice-line">
                    实际执行检索词：<code>{pitfallResult.queries_executed.join("  |  ")}</code>
                  </div>
                </div>

                <div className="zhihu-pitfall-grid">
                  {pitfallResult.items.map((item, idx) => (
                    <article key={`${item.title}-${idx}`} className="zhihu-card zhihu-pitfall-card">
                      <div className="zhihu-pitfall-top">
                        <span className="zhihu-risk-tag">{item.risk_tag}</span>
                        <span className="zhihu-vote-tag">
                          {item.vote_up_count} 赞同 · {item.comment_count} 评论
                        </span>
                      </div>
                      <h3>{item.title}</h3>
                      <div className="zhihu-author-line">
                        <strong>{item.author_name}</strong>
                        {item.author_badge && <span>· {item.author_badge}</span>}
                      </div>
                      <p className="zhihu-excerpt">{item.excerpt}</p>
                      <div className="zhihu-pitfall-foot">
                        <span>{item.query_used}</span>
                        <a href={item.url} target="_blank" rel="noopener noreferrer" className="zhihu-link-btn">
                          前往知乎查看原回答 <ExternalLink size={13} />
                        </a>
                      </div>
                    </article>
                  ))}
                </div>
              </>
            )}
          </div>
        ) : (
          <div className="zhihu-stack">
            <div className="zhihu-card">
              <div className="zhihu-card-head">
                <div>
                  <h2>一键生成「防开盒知乎安全求助 / 案例复盘帖」</h2>
                  <p>
                    自动将机器占位符转换为人类可读自然代称（如「某合作企业 A」「对接人甲」），彻底剥离客户底价与账号并附零泄漏审计签章，解决专业人士不敢在知乎晒真案例的社区痛点。
                  </p>
                </div>
                <div className="zhihu-seg-mini">
                  {[
                    { id: "question", label: "知乎求助提问" },
                    { id: "answer", label: "实战案例回答" },
                    { id: "pin", label: "知乎想法动态" },
                  ].map((pt) => (
                    <button
                      key={pt.id}
                      type="button"
                      className={postType === pt.id ? "active" : ""}
                      onClick={() => {
                        setPostType(pt.id);
                        runSafePost(pt.id);
                      }}
                    >
                      {pt.label}
                    </button>
                  ))}
                </div>
              </div>

              <div className="zhihu-search-bar">
                <input
                  type="text"
                  value={extraQuestion}
                  onChange={(e) => setExtraQuestion(e.target.value)}
                  placeholder="可选：补充你想向知乎同行追问的具体问题…"
                />
                <button
                  type="button"
                  className="primary-action"
                  disabled={safePostLoading}
                  onClick={() => runSafePost(postType)}
                >
                  <Sparkles size={14} />
                  <span>{safePostLoading ? "取证生成中…" : "生成防开盒知乎帖"}</span>
                </button>
              </div>
            </div>

            {safePostResult && (
              <div className="zhihu-card zhihu-post-result">
                <div className="zhihu-receipt-row" style={{ marginBottom: 12 }}>
                  <div className="zhihu-receipt-left">
                    <span className="zhihu-ok-pill">
                      <ShieldCheck size={14} /> 防开盒取证通过 · 0 处原文残留 · 已自然化隐匿 {safePostResult.outbound_audit.protected_count} 项
                    </span>
                    <div className="zhihu-topic-row">
                      {safePostResult.suggested_topics.map((tp) => (
                        <span key={tp} className="zhihu-topic-pill">#{tp}</span>
                      ))}
                    </div>
                  </div>
                  <div className="zhihu-action-row">
                    <button
                      type="button"
                      className="primary-action"
                      onClick={() =>
                        copyText(
                          `${safePostResult.title}\n\n${safePostResult.body_markdown}`,
                          "防开盒知乎帖全文"
                        )
                      }
                    >
                      <Copy size={14} /> 一键复制发知乎
                    </button>
                    <a
                      href={safePostResult.zhihu_compose_url}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="zhihu-btn-secondary"
                    >
                      打开知乎发布页 <ExternalLink size={13} />
                    </a>
                  </div>
                </div>

                <div className="zhihu-post-title-box">
                  <span>推荐标题</span>
                  <strong>{safePostResult.title}</strong>
                </div>

                <div className="zhihu-markdown zhihu-post-md">
                  <ReactMarkdown remarkPlugins={[remarkGfm]}>
                    {safePostResult.body_markdown}
                  </ReactMarkdown>
                </div>
              </div>
            )}
          </div>
        )}
      </section>
    </div>
  );
}
