"use client";

import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from "react";

type Tone = "success" | "error";
type Toast = { id: number; message: string; tone: Tone; undo?: () => void };
type Say = (message: string, undo?: () => void, tone?: Tone) => void;

const ToastContext = createContext<Say>(() => {});

/** Say what just happened, using the same verb as the button. Pass undo when it can be undone. */
export const useToast = () => useContext(ToastContext);

const VISIBLE_FOR = 5000;
const MOST = 3;

const ICON = {
  success: <path d="M3.5 8.5 6.5 11.5 12.5 4.5" />,
  error: <path d="M8 4.5v4.25M8 11.25v.25M8 1.75 14.75 13.5H1.25z" />,
};

/** One note. It leaves by itself after a few seconds, except while hovered, and errors stay. */
function Note({ toast, paused, close }: { toast: Toast; paused: boolean; close: (id: number) => void }) {
  const left = useRef(VISIBLE_FOR);
  useEffect(() => {
    if (toast.tone === "error" || paused) return;
    const started = Date.now();
    const timer = setTimeout(() => close(toast.id), left.current);
    return () => {
      clearTimeout(timer);
      left.current -= Date.now() - started;
    };
  }, [toast, paused, close]);
  return (
    <div className="sp-toast" data-tone={toast.tone} role={toast.tone === "error" ? "alert" : undefined}>
      <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
        {ICON[toast.tone]}
      </svg>
      <span>{toast.message}</span>
      {toast.undo && (
        <button
          type="button"
          className="undo"
          onClick={() => {
            toast.undo?.();
            close(toast.id);
          }}
        >
          Undo
        </button>
      )}
      <button type="button" aria-label="Close" onClick={() => close(toast.id)}>
        <svg width="12" height="12" viewBox="0 0 12 12" aria-hidden>
          <path d="m2 2 8 8M10 2 2 10" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" />
        </svg>
      </button>
    </div>
  );
}

export function ToastProvider({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<Toast[]>([]);
  const [paused, setPaused] = useState(false);
  const next = useRef(0);
  const say = useCallback<Say>((message, undo, tone = "success") => {
    next.current += 1;
    const id = next.current;
    setToasts((shown) => [...shown.filter((item) => item.message !== message), { id, message, tone, undo }].slice(-MOST));
  }, []);
  const close = useCallback((id: number) => setToasts((shown) => shown.filter((item) => item.id !== id)), []);

  return (
    <ToastContext value={say}>
      {children}
      <div
        className="sp-toasts"
        role="status"
        aria-live="polite"
        onMouseEnter={() => setPaused(true)}
        onMouseLeave={() => setPaused(false)}
      >
        {toasts.map((toast) => (
          <Note key={toast.id} toast={toast} paused={paused} close={close} />
        ))}
      </div>
    </ToastContext>
  );
}
