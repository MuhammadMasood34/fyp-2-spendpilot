import { cn } from "./cn";

/** Something is happening. With reduced motion it stands still, and the words beside it say so. */
export const Spinner = ({ className }: { className?: string }) => (
  <svg viewBox="0 0 16 16" aria-hidden className={cn("size-[15px] flex-none animate-spin text-ink-3", className)}>
    <circle cx="8" cy="8" r="6" fill="none" stroke="currentColor" strokeWidth="1.5" opacity=".3" />
    <path d="M8 2a6 6 0 0 1 6 6" fill="none" stroke="currentColor" strokeWidth="1.5" />
  </svg>
);

export const Tick = ({ className }: { className?: string }) => (
  <svg viewBox="0 0 16 16" aria-hidden className={cn("size-[15px] flex-none text-good", className)}>
    <path d="m3 8.5 3.2 3.2L13 4.8" fill="none" stroke="currentColor" strokeWidth="1.5" />
  </svg>
);

export const Flag = ({ className }: { className?: string }) => (
  <svg viewBox="0 0 16 16" aria-hidden className={cn("size-[15px] flex-none text-mark", className)}>
    <path d="M4 14V2.5h8L10 6l2 3.5H4" fill="none" stroke="currentColor" strokeWidth="1.4" />
  </svg>
);
