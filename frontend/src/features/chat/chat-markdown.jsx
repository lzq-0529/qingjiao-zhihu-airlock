import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { remarkCjkStrong } from "./markdown-cjk";
import { splitStreamingMarkdown } from "./streaming-markdown";

const remarkPlugins = [remarkGfm, remarkCjkStrong];

export function ChatMarkdown({ text, streaming = false }) {
  const content = String(text || "");
  if (!content.trim()) return null;
  if (!streaming) {
    return (
      <div className="chat-md">
        <ReactMarkdown remarkPlugins={remarkPlugins} components={components}>
          {content}
        </ReactMarkdown>
      </div>
    );
  }
  const { ready, tail } = splitStreamingMarkdown(content);
  return (
    <div className="chat-md">
      {ready.trim() ? (
        <ReactMarkdown remarkPlugins={remarkPlugins} components={components}>
          {ready}
        </ReactMarkdown>
      ) : null}
      {tail ? <div className="chat-md-tail">{tail}</div> : null}
      <span className="chat-stream-caret" aria-hidden="true">
        ▍
      </span>
    </div>
  );
}

const components = {
  a: ({ href, children }) => (
    <a href={href} target="_blank" rel="noreferrer">
      {children}
    </a>
  ),
  pre: ({ children }) => <pre className="chat-md-pre">{children}</pre>,
  code: ({ node: _node, className, children, ...props }) => {
    const inline = !className;
    if (inline) return <code {...props}>{children}</code>;
    return (
      <code className={className} {...props}>
        {children}
      </code>
    );
  },
};
