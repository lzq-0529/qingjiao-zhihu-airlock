import React, { useEffect, useMemo, useRef, useState } from "react";
import { useLocation, useNavigate, useSearchParams } from "react-router-dom";
import {
  Check,
  ChevronDown,
  Copy,
  FileText,
  FolderOpen,
  Loader2,
  Menu,
  MessageCircle,
  Paperclip,
  Pencil,
  Plus,
  Send,
  ShieldCheck,
  Square,
  X,
} from "lucide-react";
import { deleteJson, getJson, patchJson, postJson, streamSse, uploadFile } from "../app/api";
import { loadDocumentList } from "../features/documents/document-library";
import { useAuth } from "../app/auth";
import { localRestoreNotice, resolveChatAnswer } from "../features/chat/chat-answer";
import { ModelMark } from "../shared/model-mark";
import { useConfirm } from "../shared/ui";
import { ChatMarkdown } from "../features/chat/chat-markdown";

function isChatSafe(doc) {
  if (!doc || doc.kind === "restored") return false;
  return Boolean(doc.redactedText) || ["redacted", "generated", "attachment"].includes(doc.kind);
}

function pendingSourceMessage(source) {
  const lead = `「${source.name}」里没有脱敏占位符，也不是从本账号脱敏作业导出的涂黑稿，已放进文件库。`;
  const scan = source.scan;
  if (!scan) return `${lead}原件要先脱敏并确认，才能引用来问答。`;
  if (!scan.chars) return `「${source.name}」里没有读到文字（可能是扫描件或图片），已放进文件库。请先到数据脱敏识别，再引用来问答。`;
  if (scan.total === 0) return `${lead}快速检查没有发现明显的敏感信息；确认不需要脱敏，可以直接引用。`;
  const detail = scan.types.slice(0, 3).map((entry) => `${entry.label} ${entry.count}`).join("、");
  const amount = scan.truncated ? `至少 ${scan.total}` : `${scan.total}`;
  return `${lead}快速检查发现${amount} 处可能的敏感信息（${detail}），建议先脱敏再引用。`;
}

function fileKindLabel(kind) {
  if (kind === "restored") return "还原稿";
  if (kind === "generated") return "生成稿";
  if (kind === "attachment") return "附件";
  return "脱敏稿";
}

const SUGGESTIONS = [
  { title: "摘要这份脱敏稿", prompt: "请根据引用的脱敏文件，用中文写一份不超过 300 字的摘要，并列出待确认事项。" },
  { title: "改写成对外说明", prompt: "请把引用的脱敏稿改写成一份可对外发送的说明，保留占位符，不要还原任何真实信息。" },
  { title: "对照生成清单", prompt: "请根据引用文件生成一份检查清单：已脱敏字段、可能遗漏的风险、建议的下一步处理。" },
];

export function ChatWorkspace() {
  const { user } = useAuth();
  const askConfirm = useConfirm();
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const listRef = useRef(null);
  const uploadRef = useRef(null);
  const composerRef = useRef(null);
  const abortRef = useRef(null);
  const requestSeq = useRef(0);
  const turnRef = useRef(null);
  const skipRenameSave = useRef(false);
  const [threads, setThreads] = useState([]);
  const [activeId, setActiveId] = useState(params.get("thread") || "");
  const [messages, setMessages] = useState([]);
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [status, setStatus] = useState({ configured: false, model: "", models: [] });
  const [library, setLibrary] = useState([]);
  const [plusOpen, setPlusOpen] = useState(false);
  const [libraryOpen, setLibraryOpen] = useState(false);
  const [modelOpen, setModelOpen] = useState(false);
  const [selectedIds, setSelectedIds] = useState([]);
  const [modelId, setModelId] = useState("");
  const [copiedId, setCopiedId] = useState("");
  const [answerViews, setAnswerViews] = useState({});
  const [historyOpen, setHistoryOpen] = useState(false);
  const [editingId, setEditingId] = useState("");
  const [editTitle, setEditTitle] = useState("");
  const [confirmDeleteId, setConfirmDeleteId] = useState("");
  const [pendingSource, setPendingSource] = useState(null);
  const location = useLocation();
  // Pages stay mounted; the workbench's /redact?doc= must not pull a file into the chat.
  const onChatRoute = location.pathname.startsWith("/chat");
  const incomingDoc = onChatRoute ? params.get("doc") || "" : "";
  const incomingName = onChatRoute ? params.get("name") || "" : "";

  const selectedFiles = useMemo(() => {
    const fromLib = library.filter((item) => selectedIds.includes(item.id));
    const missing = selectedIds
      .filter((id) => !fromLib.some((item) => item.id === id))
      .map((id) => ({
        id,
        name: id === incomingDoc && incomingName ? incomingName : "已引用文件",
        kind: "redacted",
        entity_count: 0,
      }));
    return [...fromLib, ...missing];
  }, [library, selectedIds, incomingDoc, incomingName]);
  const modelOptions = status.models || [];
  const activeModel = useMemo(() => {
    return modelOptions.find((item) => item.id === modelId) || modelOptions.find((item) => item.available) || null;
  }, [modelOptions, modelId]);
  const greetName = user?.display_name || user?.username || "";

  useEffect(() => {
    getJson("/api/chat/status")
      .then((data) => {
        setStatus(data);
        const models = data.models || [];
        const preferred = models.find((item) => item.id === data.model && item.available)
          || models.find((item) => item.available)
          || models[0];
        if (preferred?.id) setModelId((current) => current || preferred.id);
      })
      .catch(() => {});
    refreshThreads();
    refreshLibrary();
    return () => abortRef.current?.abort();
  }, []);

  useEffect(() => {
    if (!onChatRoute) return;
    refreshLibrary({ force: true });
  }, [onChatRoute]);

  useEffect(() => {
    if (!libraryOpen) return;
    refreshLibrary({ force: true });
  }, [libraryOpen]);

  useEffect(() => {
    if (!incomingDoc) return;
    setActiveId("");
    setMessages([]);
    setError("");
    setPendingSource(null);
    setPlusOpen(false);
    setModelOpen(false);
    setLibraryOpen(false);
    setSelectedIds((current) => (current.includes(incomingDoc) ? current : [incomingDoc, ...current]));
    refreshLibrary({ force: true });
    getJson(`/api/documents/${incomingDoc}?blobs=0&views=none`)
      .then((doc) => {
        if (!isChatSafe(doc)) {
          setSelectedIds((current) => current.filter((id) => id !== incomingDoc));
          setError("这篇还没有脱敏稿。请先在数据脱敏里识别并确认，再来问答。");
          return;
        }
        setLibrary((current) => {
          if (current.some((item) => item.id === doc.id)) return current;
          return [
            {
              id: doc.id,
              name: doc.name || incomingName || "已引用文件",
              kind: doc.kind || "redacted",
              entity_count: doc.redactionMap?.statistics?.total || doc.redaction_map?.statistics?.total || 0,
              chat_safe: true,
              has_map: Boolean(doc.redactionMap || doc.redaction_map),
            },
            ...current,
          ];
        });
      })
      .catch(() => {});
  }, [incomingDoc]);

  useEffect(() => {
    const node = listRef.current;
    if (node) node.scrollTop = node.scrollHeight;
  }, [messages, busy]);

  useEffect(() => {
    if (!activeId) {
      if (!busy) {
        setMessages([]);
        setAnswerViews({});
      }
      return;
    }
    if (busy) return;
    setAnswerViews({});
    getJson(`/api/chat/threads/${activeId}`)
      .then((data) => {
        setMessages(data.messages || []);
        setSelectedIds(data.document_ids || []);
      })
      .catch(() => setActiveId(""));
  }, [activeId]);

  useEffect(() => {
    function onDocClick(event) {
      if (!composerRef.current?.contains(event.target)) {
        setPlusOpen(false);
        setModelOpen(false);
        setLibraryOpen(false);
      }
      if (!event.target.closest?.(".history-item")) {
        setConfirmDeleteId("");
      }
    }
    document.addEventListener("mousedown", onDocClick);
    return () => document.removeEventListener("mousedown", onDocClick);
  }, []);

  useEffect(() => {
    function onKey(event) {
      if (event.key === "Escape" && busy) {
        event.preventDefault();
        stopRequest({ abandon: true });
      }
    }
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [busy]);

  function refreshThreads() {
    return getJson("/api/chat/threads")
      .then((data) => setThreads(data.items || []))
      .catch(() => {});
  }

  function refreshLibrary({ force = false } = {}) {
    return loadDocumentList({ force })
      .then((items) => setLibrary(items.filter((item) => item.chat_safe)))
      .catch(() => {});
  }

  function newChat() {
    stopRequest();
    setActiveId("");
    setMessages([]);
    setSelectedIds([]);
    setAnswerViews({});
    setParams({});
    setError("");
    setPendingSource(null);
    setPlusOpen(false);
    setModelOpen(false);
    setLibraryOpen(false);
    setHistoryOpen(false);
    setEditingId("");
    setConfirmDeleteId("");
  }

  function stopRequest({ abandon = false } = {}) {
    const turn = turnRef.current;
    abortRef.current?.abort();
    abortRef.current = null;
    requestSeq.current += 1;
    setBusy(false);
    if (!turn) return;
    setMessages((current) => current.filter((item) => item.id !== turn.tempId && item.id !== turn.streamId));
    if (abandon) {
      if (turn.fromDraft) setDraft(turn.content);
      if (turn.startedFresh && turn.seenThreadId) {
        setActiveId((current) => (current === turn.seenThreadId ? "" : current));
        setParams((current) => (current.get("thread") === turn.seenThreadId ? {} : current));
        setThreads((current) => current.filter((item) => item.id !== turn.seenThreadId));
      }
    }
    turnRef.current = null;
  }

  async function send(text) {
    const content = (text ?? draft).trim();
    if (!content) return;
    if (busy) stopRequest();
    const fromDraft = text == null;
    const startedFresh = !activeId;
    let seenThreadId = activeId;
    const outgoingIds = selectedIds;
    const outgoingFiles = selectedFiles;
    const seq = ++requestSeq.current;
    const tempId = `local-${seq}`;
    const streamId = `stream-${seq}`;
    const controller = new AbortController();
    abortRef.current = controller;
    turnRef.current = { tempId, streamId, fromDraft, startedFresh, seenThreadId, content };
    setDraft("");
    if (composerRef.current) {
      const box = composerRef.current.querySelector("textarea");
      if (box) box.style.height = "auto";
    }
    setBusy(true);
    setError("");
    setPlusOpen(false);
    setModelOpen(false);
    setLibraryOpen(false);
    setMessages((current) => [
      ...current,
      { id: tempId, role: "user", content, documents: outgoingFiles },
      { id: streamId, role: "assistant", content: "", streaming: true },
    ]);
    try {
      let donePayload = null;
      await streamSse(
        "/api/chat/stream",
        {
          thread_id: activeId || null,
          content,
          document_ids: outgoingIds,
          model: activeModel?.available ? activeModel.id : undefined,
          title: SUGGESTIONS.find((item) => item.prompt === content)?.title || content.slice(0, 24),
        },
        {
          signal: controller.signal,
          onEvent({ event, data }) {
            if (event === "meta" && data.thread?.id) {
              seenThreadId = data.thread.id;
              if (turnRef.current?.streamId === streamId) turnRef.current.seenThreadId = data.thread.id;
              setActiveId(data.thread.id);
              setParams({ thread: data.thread.id });
              setSelectedIds(data.thread.document_ids || outgoingIds);
              setThreads((current) => [data.thread, ...current.filter((item) => item.id !== data.thread.id)]);
            } else if (event === "status" && data.text) {
              setMessages((current) =>
                current.map((item) => (item.id === streamId ? { ...item, status: data.text, streaming: true } : item))
              );
            } else if (event === "delta" && data.text) {
              setMessages((current) =>
                current.map((item) =>
                  item.id === streamId ? { ...item, content: `${item.content || ""}${data.text}`, streaming: true } : item
                )
              );
            } else if (event === "done") {
              donePayload = data;
            }
          },
        }
      );
      if (seq !== requestSeq.current) return;
      if (!donePayload) throw new Error("问答中断，没有收到完整回复");
      turnRef.current = null;
      setActiveId(donePayload.thread.id);
      setParams({ thread: donePayload.thread.id });
      setMessages(donePayload.messages || []);
      setSelectedIds(donePayload.thread?.document_ids || outgoingIds);
      refreshThreads();
      if (donePayload.generated?.length) refreshLibrary({ force: true });
    } catch (err) {
      setMessages((current) => current.filter((item) => item.id !== tempId && item.id !== streamId));
      if (seq !== requestSeq.current) return;
      if (startedFresh) {
        setActiveId((current) => (current === seenThreadId ? "" : current));
        setParams((current) => (current.get("thread") === seenThreadId ? {} : current));
        if (seenThreadId) {
          setThreads((current) => current.filter((item) => item.id !== seenThreadId));
        }
      }
      if (fromDraft) setDraft(content);
      if (err.name === "AbortError" || controller.signal.aborted) return;
      setError(err.message || "问答失败");
    } finally {
      if (seq === requestSeq.current) {
        abortRef.current = null;
        turnRef.current = null;
        setBusy(false);
      }
    }
  }

  async function attachUpload(file) {
    if (!file) return;
    try {
      const uploaded = await uploadFile("/api/documents/upload", file, { kind: "auto" });
      await refreshLibrary({ force: true });
      if (!isChatSafe(uploaded)) {
        setError("");
        setPendingSource({ id: uploaded.id, name: uploaded.name || file.name, scan: uploaded.quick_scan || null });
        setPlusOpen(false);
        setLibraryOpen(false);
        return;
      }
      setPendingSource(null);
      setSelectedIds((current) => Array.from(new Set([...current, uploaded.id])));
      setPlusOpen(false);
      setModelOpen(false);
      setLibraryOpen(false);
    } catch (err) {
      setError(err.message || "上传失败");
    }
  }

  async function quotePendingAsIs() {
    const source = pendingSource;
    if (!source) return;
    const total = source.scan?.total || 0;
    if (
      total > 0
      && !(await askConfirm({
        title: "直接引用会把原文发给大模型",
        message: `「${source.name}」快速检查发现 ${total} 处可能的敏感信息。建议先到「数据脱敏」处理后再引用。`,
        confirmText: "仍然引用原文",
        cancelText: "取消",
        tone: "warning",
      }))
    ) {
      return;
    }
    try {
      await postJson(`/api/documents/${source.id}/quote-as-is`, {});
      await refreshLibrary({ force: true });
      setSelectedIds((current) => Array.from(new Set([...current, source.id])));
      setPendingSource(null);
    } catch (err) {
      setError(err.message || "引用失败");
    }
  }

  async function copyMessage(id, text) {
    try {
      await navigator.clipboard.writeText(text);
      setCopiedId(id);
      window.setTimeout(() => setCopiedId(""), 1200);
    } catch {
      /* ignore */
    }
  }

  function autoGrow(event) {
    const node = event.target;
    node.style.height = "auto";
    node.style.height = `${Math.min(node.scrollHeight, 180)}px`;
  }

  async function saveThreadTitle(thread) {
    const title = editTitle.trim();
    if (!title) {
      setEditingId("");
      return;
    }
    try {
      const saved = await patchJson(`/api/chat/threads/${thread.id}`, { title });
      setThreads((current) => current.map((item) => (item.id === thread.id ? { ...item, title: saved.title } : item)));
      setEditingId("");
    } catch (err) {
      setError(err.message || "重命名失败");
    }
  }

  async function removeThread(thread) {
    try {
      stopRequest();
      await deleteJson(`/api/chat/threads/${thread.id}`);
      setConfirmDeleteId("");
      if (activeId === thread.id) newChat();
      refreshThreads();
    } catch (err) {
      setError(err.message || "删除失败");
    }
  }

  return (
    <div className={`chat-workspace${historyOpen ? " history-open" : ""}`}>
      <button
        type="button"
        className="chat-history-toggle"
        onClick={() => setHistoryOpen((open) => !open)}
      >
        <Menu size={15} />
        会话
      </button>
      <aside className="chat-history">
        <button type="button" className="new-chat-btn" onClick={newChat}>
          <Plus size={16} />
          新对话
        </button>
        <div className="chat-history-list">
          {threads.length === 0 && <div className="chat-empty-side">还没有会话</div>}
          {threads.map((thread) => (
            <div key={thread.id} className={thread.id === activeId ? "history-item active" : "history-item"}>
              {editingId === thread.id ? (
                <form
                  className="history-rename"
                  onSubmit={(event) => {
                    event.preventDefault();
                    saveThreadTitle(thread);
                  }}
                >
                  <input
                    value={editTitle}
                    autoFocus
                    maxLength={80}
                    onChange={(event) => setEditTitle(event.target.value)}
                    onBlur={(event) => {
                      if (skipRenameSave.current) {
                        skipRenameSave.current = false;
                        return;
                      }
                      if (event.relatedTarget?.closest?.(".history-rename")) return;
                      saveThreadTitle(thread);
                    }}
                    onKeyDown={(event) => {
                      if (event.key === "Escape") {
                        event.preventDefault();
                        event.stopPropagation();
                        skipRenameSave.current = true;
                        setEditingId("");
                      }
                    }}
                  />
                  <button type="submit" title="保存">
                    <Check size={13} />
                  </button>
                </form>
              ) : (
                <button
                  type="button"
                  onClick={() => {
                    stopRequest();
                    setActiveId(thread.id);
                    setParams({ thread: thread.id });
                    setHistoryOpen(false);
                    setConfirmDeleteId("");
                    setEditingId("");
                  }}
                >
                  <MessageCircle size={15} />
                  <span>{thread.title}</span>
                </button>
              )}
              {editingId !== thread.id && confirmDeleteId !== thread.id && (
                <button
                  type="button"
                  className="history-rename-btn"
                  title="重命名"
                  onClick={(event) => {
                    event.stopPropagation();
                    setEditingId(thread.id);
                    setEditTitle(thread.title || "");
                    setConfirmDeleteId("");
                  }}
                >
                  <Pencil size={12} />
                </button>
              )}
              {editingId === thread.id ? null : confirmDeleteId === thread.id ? (
                <button
                  type="button"
                  className="history-remove is-confirm"
                  title="确认删除"
                  onClick={(event) => {
                    event.stopPropagation();
                    removeThread(thread);
                  }}
                >
                  删除
                </button>
              ) : (
                <button
                  type="button"
                  className="history-remove"
                  title="删除会话"
                  onClick={(event) => {
                    event.stopPropagation();
                    setConfirmDeleteId(thread.id);
                    setEditingId("");
                  }}
                >
                  <X size={12} />
                </button>
              )}
            </div>
          ))}
        </div>
      </aside>

      <section className="chat-main">
        {messages.length === 0 ? (
          <div className="chat-hero chatgpt-style">
            <h1>{greetName ? `我能帮什么忙吗，${greetName}？` : "我能帮什么忙吗？"}</h1>
            <p>引用脱敏稿做摘要、改写或对外说明。原文和映射表不会进入模型。</p>
            <div className="chat-suggestions">
              {SUGGESTIONS.map((item) => (
                <button key={item.title} type="button" onClick={() => send(item.prompt)}>
                  {item.title}
                </button>
              ))}
            </div>
          </div>
        ) : (
          <div className="chat-thread-scroll" ref={listRef}>
            <div className="chat-thread-wide">
              {messages.map((item, index) => {
                const key = item.id || `${item.role}-${index}`;
                const answer = resolveChatAnswer(item, answerViews[key]);
                return (
                  <div key={key} className={`chat-turn ${item.role}${item.streaming ? " streaming" : ""}`}>
                    {item.role === "user" && item.documents?.length > 0 && (
                      <div className="chat-turn-files">
                        {item.documents.map((file) => (
                          <div key={file.id} className="composer-file is-sent">
                            <i>
                              <FileText size={16} />
                            </i>
                            <span>
                              <strong>{file.name}</strong>
                              <small>
                                {fileKindLabel(file.kind)}
                                {file.entity_count ? ` · ${file.entity_count} 个字段` : " · 已引用"}
                              </small>
                            </span>
                          </div>
                        ))}
                      </div>
                    )}
                    {answer.canRestore && (
                      <div className="chat-answer-switch" role="group" aria-label="回答版本">
                        <button
                          type="button"
                          className={answer.mode === "original" ? "active" : ""}
                          aria-pressed={answer.mode === "original"}
                          onClick={() => setAnswerViews((current) => ({ ...current, [key]: "original" }))}
                        >
                          AI 原始回答（脱敏）
                        </button>
                        <button
                          type="button"
                          className={answer.mode === "restored" ? "active" : ""}
                          aria-pressed={answer.mode === "restored"}
                          onClick={() => setAnswerViews((current) => ({ ...current, [key]: "restored" }))}
                        >
                          {`本地还原回答 · ${answer.restoration.applied_count} 处`}
                        </button>
                      </div>
                    )}
                    {answer.canRestore && answer.mode === "restored" && (
                      <div className="chat-local-restore-note">
                        <ShieldCheck size={15} />
                        <span>{localRestoreNotice(answer.restoration)}</span>
                      </div>
                    )}
                    <div className={`chat-turn-body${item.role === "assistant" ? " is-md" : ""}`}>
                      {item.role === "assistant" ? (
                        item.content ? (
                          <ChatMarkdown text={answer.content} streaming={Boolean(item.streaming)} />
                        ) : (
                          <span className="chat-thinking">
                            <Loader2 size={16} className="spin" />
                            {item.status || "正在思考…"}
                          </span>
                        )
                      ) : (
                        item.content
                      )}
                    </div>
                    {item.role === "assistant" && item.streaming && item.status && item.content ? (
                      <div className="chat-thinking is-follow">{item.status}</div>
                    ) : null}
                    {item.role === "assistant" && item.streaming && (
                      <button type="button" className="chat-stop" onClick={() => stopRequest({ abandon: true })}>
                        停止
                      </button>
                    )}
                    {item.role === "assistant" && !item.streaming && item.content && (
                      <button
                        type="button"
                        className="chat-copy"
                        onClick={() => copyMessage(`${key}-${answer.mode}`, answer.content)}
                        title={`复制${answer.mode === "restored" ? "本地还原" : "AI 原始"}回答`}
                      >
                        {copiedId === `${key}-${answer.mode}` ? <Check size={14} /> : <Copy size={14} />}
                      </button>
                    )}
                  </div>
                );
              })}
            </div>
          </div>
        )}

        {error && (
          <div className="chat-error">
            <span>{error}</span>
            <button type="button" onClick={() => setError("")} title="关闭">
              <X size={14} />
            </button>
          </div>
        )}

        {pendingSource && (
          <div className="chat-error chat-handoff">
            <span>{pendingSourceMessage(pendingSource)}</span>
            <button
              type="button"
              className={pendingSource.scan?.chars && pendingSource.scan.total === 0 ? "chat-handoff-alt" : "chat-handoff-go"}
              onClick={() => {
                setPendingSource(null);
                navigate(`/redact?${new URLSearchParams({ doc: pendingSource.id, recognize: "1" }).toString()}`);
              }}
            >
              去脱敏这份文件
            </button>
            {pendingSource.scan?.chars > 0 && (
              <button
                type="button"
                className={pendingSource.scan.total === 0 ? "chat-handoff-go" : "chat-handoff-alt"}
                onClick={quotePendingAsIs}
              >
                {pendingSource.scan.total === 0 ? "直接引用" : "仍然直接引用"}
              </button>
            )}
            <button type="button" onClick={() => setPendingSource(null)} title="关闭">
              <X size={14} />
            </button>
          </div>
        )}

        <div className="chat-composer chatgpt-composer" ref={composerRef}>
          <form
            className="composer-shell"
            onSubmit={(event) => {
              event.preventDefault();
              send();
            }}
          >
            {selectedFiles.length > 0 && (
              <div className="composer-files">
                {selectedFiles.map((file) => (
                  <div key={file.id} className="composer-file">
                    <i>
                      <FileText size={16} />
                    </i>
                    <span>
                      <strong>{file.name}</strong>
                      <small>
                        {fileKindLabel(file.kind)}
                        {file.entity_count ? ` · ${file.entity_count} 个字段` : " · 已引用"}
                      </small>
                    </span>
                    <button
                      type="button"
                      title="移除"
                      onClick={() => setSelectedIds((current) => current.filter((id) => id !== file.id))}
                    >
                      <X size={13} />
                    </button>
                  </div>
                ))}
              </div>
            )}
            <input
              ref={uploadRef}
              className="hidden-input"
              type="file"
              onChange={(event) => {
                attachUpload(event.target.files?.[0]);
                event.target.value = "";
              }}
            />

            <div className="composer-toolbar">
              <button
                type="button"
                className={`composer-plus${plusOpen ? " open" : ""}`}
                onClick={() => {
                  setPlusOpen((open) => !open);
                  setModelOpen(false);
                  setLibraryOpen(false);
                }}
                title="添加工具"
              >
                <Plus size={18} />
              </button>

              <textarea
                value={draft}
                onChange={(event) => {
                  setDraft(event.target.value);
                  autoGrow(event);
                }}
                placeholder={status.configured ? "问问脱敏助手…" : "管理员尚未配置问答密钥"}
                rows={1}
                onKeyDown={(event) => {
                  if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing && event.keyCode !== 229) {
                    event.preventDefault();
                    send();
                  }
                }}
              />

              <div className="composer-right">
                {modelOptions.length > 0 && (
                  <div className="model-menu">
                    <button
                      type="button"
                      className="model-trigger"
                      onClick={() => {
                        setModelOpen((open) => !open);
                        setPlusOpen(false);
                        setLibraryOpen(false);
                      }}
                    >
                      <ModelMark id={activeModel?.id} mark={activeModel?.mark} />
                      <span>{activeModel?.name || "选择模型"}</span>
                      <ChevronDown size={14} />
                    </button>
                    {modelOpen && (
                      <div className="model-dropdown">
                        {modelOptions.map((item) => (
                          <button
                            key={item.id}
                            type="button"
                            className={`${modelId === item.id ? "active" : ""}${item.available ? "" : " is-unavailable"}`}
                            disabled={!item.available}
                            onClick={() => {
                              if (!item.available) return;
                              setModelId(item.id);
                              setModelOpen(false);
                            }}
                          >
                            <ModelMark id={item.id} mark={item.mark} />
                            <span className="model-dropdown-copy">
                              <strong>{item.name}</strong>
                              <small>{item.id}</small>
                            </span>
                            <span className={`model-badge ${item.available ? "is-ready" : "is-down"}`}>
                              {item.status || (item.available ? "可用" : "不可用")}
                            </span>
                            {modelId === item.id && item.available ? <Check size={16} /> : null}
                          </button>
                        ))}
                      </div>
                    )}
                  </div>
                )}
                {busy && !draft.trim() ? (
                  <button type="button" className="composer-send is-stop" title="停止生成" onClick={() => stopRequest({ abandon: true })}>
                    <Square size={13} />
                  </button>
                ) : (
                  <button type="submit" className="composer-send" disabled={!draft.trim()} title={busy ? "停止当前回答并发送" : "发送"}>
                    <Send size={16} />
                  </button>
                )}
              </div>
            </div>

            {plusOpen && (
              <div className="plus-menu">
                <button
                  type="button"
                  onClick={() => {
                    uploadRef.current?.click();
                    setPlusOpen(false);
                  }}
                >
                  <span className="plus-icon">
                    <Paperclip size={16} />
                  </span>
                  <span>
                    <strong>添加文件</strong>
                    <small>上传参考材料或已下载的脱敏稿</small>
                  </span>
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setLibraryOpen(true);
                    setPlusOpen(false);
                  }}
                >
                  <span className="plus-icon library">
                    <FolderOpen size={16} />
                  </span>
                  <span>
                    <strong>从资料库添加</strong>
                    <small>浏览和引用你的脱敏稿</small>
                  </span>
                </button>
                <button type="button" onClick={() => navigate("/redact")}>
                  <span className="plus-icon redact">
                    <FileText size={16} />
                  </span>
                  <span>
                    <strong>去数据脱敏</strong>
                    <small>先处理文件再回来问答</small>
                  </span>
                </button>
              </div>
            )}

            {libraryOpen && (
              <div className="file-picker">
                <div className="file-picker-head">
                  <strong>从资料库添加</strong>
                  <div className="file-picker-actions">
                    <button type="button" className="file-picker-upload" onClick={() => uploadRef.current?.click()}>
                      <Paperclip size={14} />
                      上传
                    </button>
                    <button type="button" className="file-picker-done" onClick={() => setLibraryOpen(false)}>
                      完成
                    </button>
                  </div>
                </div>
                {library.length === 0 ? (
                  <div className="file-picker-empty">
                    <p>还没有可引用的脱敏文件。</p>
                    <button type="button" className="file-picker-link" onClick={() => navigate("/redact")}>
                      去数据脱敏
                    </button>
                  </div>
                ) : (
                  <div className="file-picker-list">
                    {library.map((item) => (
                      <label key={item.id}>
                        <input
                          type="checkbox"
                          checked={selectedIds.includes(item.id)}
                          onChange={(event) => {
                            setSelectedIds((current) =>
                              event.target.checked ? [...current, item.id] : current.filter((id) => id !== item.id)
                            );
                          }}
                        />
                        <span>
                          {item.name}
                          <small>
                            {`${fileKindLabel(item.kind)} · ${item.entity_count || 0} 个字段`}
                          </small>
                        </span>
                      </label>
                    ))}
                  </div>
                )}
              </div>
            )}
          </form>
        </div>
      </section>
    </div>
  );
}
