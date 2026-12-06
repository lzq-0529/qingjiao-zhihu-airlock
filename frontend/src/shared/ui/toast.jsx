import React, { createContext, useCallback, useContext, useEffect, useRef, useState } from "react";
import { CheckCircle2, Info, Loader2, ShieldAlert, ShieldCheck, TriangleAlert, X } from "lucide-react";
import "./ui.css";

const ToastContext = createContext(null);
const MAX_VISIBLE = 3;
const DEFAULT_MS = 4000;
const ACTION_MS = 8000;
let nextToastId = 1;

const TONE_ICON = {
  info: Info,
  success: CheckCircle2,
  warning: TriangleAlert,
  loading: Loader2,
  whitelist: ShieldCheck,
  blacklist: ShieldAlert,
};

/**
 * Light notifications with an optional action, e.g. "已设为不脱敏 · 撤销".
 *
 *   const toast = useToast();
 *   toast({ message, tone, actionLabel, onAction, duration });
 *
 * Toasts with an action stay longer, and every toast pauses while hovered.
 */
export function ToastProvider({ children }) {
  const [toasts, setToasts] = useState([]);
  const timersRef = useRef(new Map());

  const clearTimer = useCallback((id) => {
    const timer = timersRef.current.get(id);
    if (timer) clearTimeout(timer);
    timersRef.current.delete(id);
  }, []);

  const dismiss = useCallback(
    (id) => {
      clearTimer(id);
      setToasts((current) => current.filter((item) => item.id !== id));
    },
    [clearTimer]
  );

  const arm = useCallback(
    (id, ms) => {
      clearTimer(id);
      if (ms > 0) timersRef.current.set(id, setTimeout(() => dismiss(id), ms));
    },
    [clearTimer, dismiss]
  );

  const toast = useCallback(
    (input) => {
      const options = typeof input === "string" ? { message: input } : input || {};
      const id = options.id ?? nextToastId++;
      if (options.dismiss) {
        dismiss(id);
        return id;
      }
      const duration = options.duration ?? (options.actionLabel ? ACTION_MS : DEFAULT_MS);
      setToasts((current) => {
        const existingIndex = current.findIndex((item) => item.id === id);
        if (existingIndex >= 0) {
          const next = [...current];
          next[existingIndex] = {
            ...next[existingIndex],
            tone: "info",
            actionLabel: undefined,
            onAction: undefined,
            secondaryActionLabel: undefined,
            onSecondaryAction: undefined,
            ...options,
            id,
            duration,
          };
          return next;
        }
        const kept = current.slice(-(MAX_VISIBLE - 1));
        for (const dropped of current.slice(0, current.length - kept.length)) clearTimer(dropped.id);
        return [...kept, { id, tone: "info", ...options, duration }];
      });
      arm(id, duration);
      return id;
    },
    [arm, clearTimer, dismiss]
  );

  useEffect(() => {
    const timers = timersRef.current;
    return () => {
      for (const timer of timers.values()) clearTimeout(timer);
      timers.clear();
    };
  }, []);

  return (
    <ToastContext.Provider value={toast}>
      {children}
      <div className="ui-toast-region" role="region" aria-label="通知" aria-live="polite">
        {toasts.map((item) => {
          const Icon = TONE_ICON[item.tone] || Info;
          return (
            <div
              key={item.id}
              className={`ui-toast tone-${item.tone}`}
              onMouseEnter={() => clearTimer(item.id)}
              onMouseLeave={() => arm(item.id, 2000)}
            >
              <Icon
                size={16}
                className={`ui-toast-icon${item.tone === "loading" ? " is-spin" : ""}`}
                aria-hidden="true"
              />
              <span className="ui-toast-message">{item.message}</span>
              {item.actionLabel && (
                <button
                  type="button"
                  className="ui-toast-action"
                  onClick={() => {
                    dismiss(item.id);
                    item.onAction?.();
                  }}
                >
                  {item.actionLabel}
                </button>
              )}
              {item.secondaryActionLabel && (
                <button
                  type="button"
                  className="ui-toast-action"
                  onClick={() => {
                    dismiss(item.id);
                    item.onSecondaryAction?.();
                  }}
                >
                  {item.secondaryActionLabel}
                </button>
              )}
              <button type="button" className="ui-toast-close" aria-label="关闭提示" onClick={() => dismiss(item.id)}>
                <X size={14} />
              </button>
            </div>
          );
        })}
      </div>
    </ToastContext.Provider>
  );
}

export function useToast() {
  const toast = useContext(ToastContext);
  if (!toast) throw new Error("useToast must be used inside <ToastProvider>");
  return toast;
}
