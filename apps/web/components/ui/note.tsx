import type { ReactNode } from "react";
import { cn } from "./cn";

const TONES = {
  plain: "border-line bg-surface",
  bad: "border-bad/25 bg-bad-soft",
  good: "border-good/25 bg-good-soft",
};

/** Something worth knowing about what is on screen, with buttons that settle it. */
export function Note({
  tone = "plain",
  children,
  actions,
}: {
  tone?: keyof typeof TONES;
  children: ReactNode;
  actions?: ReactNode;
}) {
  return (
    <div className={cn("mt-3.5 rounded-panel border px-3.5 py-3 text-small", TONES[tone])}>
      {children}
      {actions && <div className="mt-[9px] flex flex-wrap gap-1.5">{actions}</div>}
    </div>
  );
}
