"use client";

import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";

type Toast = { id: number; message: string; undo?: () => void };
type Say = (message: string, undo?: () => void) => void;

const ToastContext = createContext<Say>(() => {});

/** Say what just happened, using the same verb as the button. Pass undo when it can be undone. */
export const useToast = () => useContext(ToastContext);

const VISIBLE_FOR = 6000;

export function ToastProvider({ children }: { children: ReactNode }) {
  const [toast, setToast] = useState<Toast | null>(null);
  const say = useCallback<Say>(
    (message, undo) => setToast((last) => ({ id: (last?.id ?? 0) + 1, message, undo })),
    [],
  );

  useEffect(() => {
    if (!toast) return;
    const timer = setTimeout(() => setToast(null), VISIBLE_FOR);
    return () => clearTimeout(timer);
  }, [toast]);

  return (
    <ToastContext value={say}>
      {children}
      <div role="status" className="pointer-events-none fixed inset-x-4 bottom-6 z-20 flex justify-center">
        {toast && (
          <div
            key={toast.id}
            className="pointer-events-auto flex animate-fade gap-3.5 rounded-full bg-ink px-[18px] py-[9px] text-page"
          >
            <span>{toast.message}</span>
            {toast.undo && (
              <button
                type="button"
                className="underline underline-offset-3"
                onClick={() => {
                  toast.undo?.();
                  setToast(null);
                }}
              >
                Undo
              </button>
            )}
          </div>
        )}
      </div>
    </ToastContext>
  );
}
