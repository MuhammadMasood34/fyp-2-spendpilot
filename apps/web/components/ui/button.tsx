import type { ComponentProps } from "react";
import { cn } from "./cn";

const LOOKS = {
  primary: "border-ink bg-ink text-page hover:opacity-88",
  secondary: "border-line-strong hover:bg-hover",
  quiet: "border-transparent text-ink-2 hover:bg-hover hover:text-ink",
};

type Look = keyof typeof LOOKS;

export const buttonClass = (look: Look = "secondary") =>
  cn(
    "inline-flex min-h-[34px] items-center justify-center gap-1.5 rounded-full border px-3.5",
    "whitespace-nowrap transition-[background,opacity] duration-120",
    "disabled:cursor-not-allowed disabled:opacity-40 max-[760px]:min-h-10",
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
        "text-accent underline-offset-3 hover:underline disabled:opacity-40 max-[760px]:min-h-10",
        className,
      )}
      {...rest}
    />
  );
}
