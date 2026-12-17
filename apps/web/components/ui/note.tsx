import type { ReactNode } from "react";
import { cn } from "./cn";

const TONES = {
  plain: "border-line bg-panel",
  bad: "border-transparent bg-bad/8",
  good: "border-transparent bg-good/8",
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
    <div className={cn("mt-3.5 rounded-card border px-3 py-[11px] text-small", TONES[tone])}>
      {children}
      {actions && <div className="mt-[9px] flex flex-wrap gap-1.5">{actions}</div>}
    </div>
  );
}
