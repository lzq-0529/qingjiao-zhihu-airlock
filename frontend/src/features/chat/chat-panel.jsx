import React, { useEffect, useRef, useState } from "react";
import { Loader2, MessageCircle, Send } from "lucide-react";

export function ChatPanel({ apiBase, documentContext, refreshToken = 0 }) {
  const listRef = useRef(null);
  const [messages, setMessages] = useState([]);
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [status, setStatus] = useState({ configured: false, model: "", web_search: false });

  useEffect(() => {
    fetch(`${apiBase}/api/chat/status`)
      .then((response) => response.json())
      .then((data) => setStatus(data))
      .catch(() => {});
  }, [apiBase, refreshToken]);

  useEffect(() => {
    const node = listRef.current;
    if (node) node.scrollTop = node.scrollHeight;
  }, [messages, busy]);

  async function sendMessage(event) {
    event.preventDefault();
    const text = draft.trim();
    if (!text || busy) return;

    const next = [...messages, { role: "user", content: text }];
    setMessages(next);
    setDraft("");
    setBusy(true);
    setError("");

    try {
      const response = await fetch(`${apiBase}/api/chat`, {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({
          messages: next,
          document: documentContext,
        }),
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.error || "问答失败");
      setMessages((current) => [...current, { role: "assistant", content: data.reply }]);
      if (data.model) {
        setStatus((current) => ({
          ...current,
          configured: true,
          model: data.model,
          web_search: Boolean(data.web_search),
        }));
      }
    } catch (err) {
      setError(err.message || "问答失败");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="side-section chat-panel">
      <div className="section-kicker">
        问答
        <small>{status.configured ? "已接入" : "未配置"}</small>
      </div>
      <div className="chat-thread" ref={listRef}>
        {messages.length === 0 && (
          <div className="chat-empty">
            <MessageCircle size={16} />
            <span>问脱敏规则、当前文档，或让助手检索公开资料。</span>
          </div>
        )}
        {messages.map((item, index) => (
          <div key={`${item.role}-${index}`} className={`chat-bubble ${item.role}`}>
            {item.content}
          </div>
        ))}
        {busy && (
          <div className="chat-bubble assistant pending">
            <Loader2 size={14} className="spin" />
            正在思考…
          </div>
        )}
      </div>
      {error && <div className="chat-error">{error}</div>}
      <form className="chat-composer" onSubmit={sendMessage}>
        <textarea
          value={draft}
          onChange={(event) => setDraft(event.target.value)}
          placeholder={status.configured ? "输入问题，回车发送" : "先在设置里填问答密钥"}
          rows={2}
          disabled={busy}
          onKeyDown={(event) => {
            if (event.key === "Enter" && !event.shiftKey) {
              event.preventDefault();
              sendMessage(event);
            }
          }}
        />
        <button type="submit" disabled={busy || !draft.trim()} title="发送">
          <Send size={14} />
        </button>
      </form>
    </section>
  );
}
