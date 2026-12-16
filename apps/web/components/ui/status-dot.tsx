import type { ReactNode } from "react";
import { cn } from "./cn";

const TONES = { good: "text-good", check: "text-accent", bad: "text-bad", quiet: "text-ink-3" };

/** A state in words, with a dot in the same color. Never the color alone. */
export function StatusDot({ tone, children }: { tone: keyof typeof TONES; children: ReactNode }) {
  return (
    <span className={cn("inline-flex items-center gap-1.5 text-small whitespace-nowrap", TONES[tone])}>
      <span aria-hidden className="size-1.5 rounded-full bg-current" />
      {children}
    </span>
  );
}
