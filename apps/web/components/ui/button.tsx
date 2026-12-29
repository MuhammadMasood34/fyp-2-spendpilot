import type { ComponentProps } from "react";
import { cn } from "./cn";

const LOOKS = {
  primary: "border-accent bg-accent text-on-accent hover:border-accent-hover hover:bg-accent-hover",
  secondary: "border-line-strong bg-surface text-ink hover:bg-hover",
  quiet: "border-transparent text-ink-2 hover:bg-hover hover:text-ink",
};

type Look = keyof typeof LOOKS;

export const buttonClass = (look: Look = "secondary") =>
  cn(
    "inline-flex min-h-9 items-center justify-center gap-1.5 rounded-control border px-3.5 font-medium",
    "whitespace-nowrap select-none transition-[background-color,border-color,color,transform]",
    "duration-(--sp-fast) ease-(--sp-ease-out) active:enabled:scale-[0.98]",
    "disabled:cursor-not-allowed disabled:opacity-45 pointer-coarse:min-h-11",
    LOOKS[look],
  );

type Props = ComponentProps<"button"> & { look?: Look; busy?: boolean };

/** While busy it keeps its label and cannot be pressed again. */
export function Button({ look, busy = false, disabled, className, type, ...rest }: Props) {
  return (
    <button
      type={type ?? "button"}
      disabled={disabled || busy}
      aria-busy={busy || undefined}
      className={cn(buttonClass(look), className)}
      {...rest}
    />
  );
}

/** Orange text that acts, for small actions inside a row or a sentence. */
export function LinkButton({ className, type, ...rest }: ComponentProps<"button">) {
  return (
    <button
      type={type ?? "button"}
      className={cn(
        "font-medium text-accent underline-offset-3 hover:underline disabled:opacity-45 pointer-coarse:min-h-11",
        className,
      )}
      {...rest}
    />
  );
}
