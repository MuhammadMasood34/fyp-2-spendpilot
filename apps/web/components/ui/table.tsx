import type { ComponentProps } from "react";
import { cn } from "./cn";

/** Scrolls sideways inside itself, so the page never does. Relative keeps hidden labels inside. */
export function Table({ className, ...rest }: ComponentProps<"table">) {
  return (
    <div className="relative overflow-x-auto">
      <table className={cn("w-full border-collapse", className)} {...rest} />
    </div>
  );
}

export function Th({ className, ...rest }: ComponentProps<"th">) {
  return (
    <th
      scope="col"
      className={cn(
        "border-b border-line-strong px-3 py-2 text-left text-small font-normal whitespace-nowrap",
        "text-ink-3 first:pl-0 last:pr-0",
        className,
      )}
      {...rest}
    />
  );
}

export function Td({ className, ...rest }: ComponentProps<"td">) {
  return (
    <td
      className={cn("border-b border-line px-3 py-2.5 align-middle first:pl-0 last:pr-0", className)}
      {...rest}
    />
  );
}
