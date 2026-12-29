"use client";

import { Dialog as Radix } from "radix-ui";
import type { ReactNode } from "react";
import { cn } from "./cn";

type Props = {
  open: boolean;
  onClose: () => void;
  title: ReactNode;
  /** The gray second sentence of the title. */
  detail?: ReactNode;
  children: ReactNode;
  wide?: boolean;
};

function Overlay({ open, onClose, title, detail, children, className }: Props & { className: string }) {
  return (
    <Radix.Root open={open} onOpenChange={(next) => !next && onClose()}>
      <Radix.Portal>
        <Radix.Overlay className="fixed inset-0 z-30 animate-fade bg-scrim" />
        <Radix.Content
          className={cn("fixed z-30 overflow-auto bg-surface text-ink outline-none", className)}
          {...(detail ? {} : { "aria-describedby": undefined })}
        >
          <div className="mb-[18px] flex items-start justify-between gap-4">
            <div>
              <Radix.Title className="text-figure font-semibold text-balance">{title}</Radix.Title>
              {detail && (
                <Radix.Description className="mt-1 text-ink-2">{detail}</Radix.Description>
              )}
            </div>
            <Radix.Close
              aria-label="Close"
              className="-mt-1 -mr-2 grid size-8 flex-none place-items-center rounded-control text-ink-2 transition-colors duration-(--sp-fast) hover:bg-hover hover:text-ink pointer-coarse:size-11"
            >
              <svg width="14" height="14" viewBox="0 0 14 14" aria-hidden>
                <path d="m2 2 10 10M12 2 2 12" stroke="currentColor" strokeWidth="1.4" />
              </svg>
            </Radix.Close>
          </div>
          {children}
        </Radix.Content>
      </Radix.Portal>
    </Radix.Root>
  );
}

/** In the middle, for making something new. */
export const Dialog = ({ wide, ...props }: Props) => (
  <Overlay
    {...props}
    className={cn(
      "top-1/2 left-1/2 max-h-[88dvh] -translate-1/2 animate-rise rounded-panel border border-line p-6 shadow-float",
      wide ? "w-[min(660px,calc(100%-32px))]" : "w-[min(480px,calc(100%-32px))]",
    )}
  />
);

/** From the right, for looking at or changing one thing in a list. */
export const Drawer = (props: Props) => (
  <Overlay {...props} className="inset-y-0 right-0 w-[min(440px,100%)] animate-slide border-l border-line p-6 shadow-float" />
);
