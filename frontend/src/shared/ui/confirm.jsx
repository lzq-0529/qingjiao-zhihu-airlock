import React, { createContext, useCallback, useContext, useEffect, useRef, useState } from "react";
import { AlertTriangle, Info } from "lucide-react";
import { Modal } from "./modal";

const ConfirmContext = createContext(null);

/**
 * Replacement for window.confirm / window.alert that matches the rest of the UI.
 *
 *   const confirm = useConfirm();
 *   const ok = await confirm({ title, message, details, confirmText, cancelText, tone });
 *
 * Resolves true for the confirm button and false for the cancel button, Esc or a click
 * on the backdrop. `tone: "danger"` focuses the cancel button first and colours the
 * confirm button red. `cancelText: null` makes it an alert with a single button.
 * `altText` adds a third button between them that resolves "alt".
 */
export function ConfirmProvider({ children }) {
  const [request, setRequest] = useState(null);
  const resolverRef = useRef(null);

  const settle = useCallback((value) => {
    const resolve = resolverRef.current;
    resolverRef.current = null;
    setRequest(null);
    resolve?.(value);
  }, []);

  const confirm = useCallback((options) => {
    const normalized = typeof options === "string" ? { message: options } : options || {};
    return new Promise((resolve) => {
      resolverRef.current?.(false);
      resolverRef.current = resolve;
      setRequest(normalized);
    });
  }, []);

  useEffect(
    () => () => {
      resolverRef.current?.(false);
      resolverRef.current = null;
    },
    []
  );

  return (
    <ConfirmContext.Provider value={confirm}>
      {children}
      {request && <ConfirmDialog request={request} onSettle={settle} />}
    </ConfirmContext.Provider>
  );
}

export function useConfirm() {
  const confirm = useContext(ConfirmContext);
  if (!confirm) throw new Error("useConfirm must be used inside <ConfirmProvider>");
  return confirm;
}

function ConfirmDialog({ request, onSettle }) {
  const {
    title = "请确认",
    message = "",
    details = [],
    confirmText = "确定",
    cancelText = "取消",
    altText = "",
    tone = "primary",
  } = request;
  const confirmRef = useRef(null);
  const cancelRef = useRef(null);
  const danger = tone === "danger";
  const Icon = danger || tone === "warning" ? AlertTriangle : Info;

  return (
    <Modal
      label={title}
      width={440}
      onClose={() => onSettle(false)}
      initialFocus={danger && cancelText ? cancelRef : confirmRef}
    >
      <div className="ui-dialog-body">
        <div className="ui-dialog-head">
          <span className={`ui-dialog-icon tone-${tone}`} aria-hidden="true">
            <Icon size={18} />
          </span>
          <div>
            <strong>{title}</strong>
            {message && <p className="ui-dialog-message">{message}</p>}
          </div>
        </div>
        {details.length > 0 && (
          <ul className="ui-dialog-details">
            {details.map((line) => (
              <li key={line}>{line}</li>
            ))}
          </ul>
        )}
        <div className="ui-dialog-actions">
          {cancelText && (
            <button type="button" ref={cancelRef} onClick={() => onSettle(false)}>
              {cancelText}
            </button>
          )}
          {altText && (
            <button type="button" onClick={() => onSettle("alt")}>
              {altText}
            </button>
          )}
          <button
            type="button"
            ref={confirmRef}
            className={danger ? "ui-btn-danger" : "ui-btn-primary"}
            onClick={() => onSettle(true)}
          >
            {confirmText}
          </button>
        </div>
      </div>
    </Modal>
  );
}
