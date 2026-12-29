import { useId, type ComponentProps, type ReactNode } from "react";
import { cn } from "./cn";

const control = cn(
  "min-h-9 w-full rounded-control border border-control bg-surface px-2.5 py-1 text-ink",
  "transition-[border-color,box-shadow] duration-(--sp-fast) ease-(--sp-ease-out)",
  "focus-visible:border-accent focus-visible:shadow-[0_0_0_3px_color-mix(in_srgb,var(--sp-accent)_22%,transparent)] focus-visible:outline-none",
  "aria-invalid:border-bad pointer-coarse:min-h-11",
);

type Shared = { label: ReactNode; hint?: ReactNode; error?: string };

function Frame({ id, label, hint, error, children }: Shared & { id: string; children: ReactNode }) {
  return (
    <div>
      <label htmlFor={id} className="mb-1.5 block text-small font-medium">
        {label}
      </label>
      {children}
      {error ? (
        <p id={`${id}-note`} role="alert" className="mt-1 text-small text-bad">
          {error}
        </p>
      ) : (
        hint && (
          <p id={`${id}-note`} className="mt-1 text-small text-ink-2">
            {hint}
          </p>
        )
      )}
    </div>
  );
}

type InputProps = Shared & ComponentProps<"input"> & { prefix?: string };

export function TextField({ label, hint, error, prefix, className, ...rest }: InputProps) {
  const id = useId();
  const input = (
    <input
      id={id}
      aria-invalid={error ? true : undefined}
      aria-describedby={error || hint ? `${id}-note` : undefined}
      className={cn(control, prefix && "pl-(--prefix)", className)}
      {...rest}
    />
  );
  return (
    <Frame id={id} label={label} hint={hint} error={error}>
      {prefix ? (
        <div
          className="relative"
          style={{ "--prefix": `calc(${prefix.length}ch + 16px)` } as React.CSSProperties}
        >
          <span aria-hidden className="absolute inset-y-0 left-2.5 flex items-center text-ink-3">
            {prefix}
          </span>
          {input}
        </div>
      ) : (
        input
      )}
    </Frame>
  );
}

export function SelectField({ label, hint, error, className, ...rest }: Shared & ComponentProps<"select">) {
  const id = useId();
  return (
    <Frame id={id} label={label} hint={hint} error={error}>
      <select
        id={id}
        aria-invalid={error ? true : undefined}
        aria-describedby={error || hint ? `${id}-note` : undefined}
        className={cn(control, "px-2", className)}
        {...rest}
      />
    </Frame>
  );
}

/** A problem with the whole form rather than one field. */
export function FormError({ children }: { children: ReactNode }) {
  return (
    <div role="alert" className="rounded-panel border border-bad/25 bg-bad-soft px-3 py-2.5 text-small text-bad">
      {children}
    </div>
  );
}
