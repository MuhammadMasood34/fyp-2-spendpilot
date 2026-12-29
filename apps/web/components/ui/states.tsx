import type { ReactNode } from "react";
import { cn } from "./cn";

/** Opens every screen: one sentence that matters, then a gray one that says what to do. */
export function PageHead({ title, detail, actions }: { title: ReactNode; detail?: ReactNode; actions?: ReactNode }) {
  return (
    <div className="mb-7 flex flex-wrap items-end justify-between gap-5">
      <h1 className="text-statement font-semibold text-balance max-[760px]:text-figure">
        {title}
        {detail && <span className="mt-1 block text-body font-normal text-ink-2">{detail}</span>}
      </h1>
      {actions && <div className="flex flex-wrap gap-2">{actions}</div>}
    </div>
  );
}

/** Nothing here yet, no permission, or something failed: say so, and offer the next step. */
export function Message({ title, detail, action, alert }: { title: ReactNode; detail?: ReactNode; action?: ReactNode; alert?: boolean }) {
  return (
    <div role={alert ? "alert" : undefined} className="max-w-[56ch] py-10">
      <p className="text-heading font-semibold">{title}</p>
      {detail && <p className="text-ink-2">{detail}</p>}
      {action && <div className="mt-4 flex flex-wrap gap-2">{action}</div>}
    </div>
  );
}

/** A gray shape where something will appear. Hidden from screen readers; see Loading. */
export const Skeleton = ({ className }: { className?: string }) => (
  <div aria-hidden className={cn("animate-pulse rounded-control bg-hover", className)} />
);

export function Loading({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div role="status" aria-label={label}>
      {children}
    </div>
  );
}
