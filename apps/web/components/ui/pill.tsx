import type { ComponentProps } from "react";
import { cn } from "./cn";

type Props = ComponentProps<"button"> & { pressed: boolean };

/** A filter that is on or off. */
export function Pill({ pressed, className, ...rest }: Props) {
  return (
    <button
      type="button"
      aria-pressed={pressed}
      className={cn(
        "inline-flex min-h-[30px] items-center gap-1.5 rounded-full px-[11px] py-1 text-small",
        "hover:bg-selected hover:text-ink max-[760px]:min-h-10",
        pressed ? "bg-selected text-ink" : "bg-hover text-ink-2",
        className,
      )}
      {...rest}
    />
  );
}
