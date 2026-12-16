"use client";

import { Switch } from "radix-ui";
import { useId, type ReactNode } from "react";

type Props = {
  label: ReactNode;
  hint?: ReactNode;
  checked: boolean;
  onChange: (checked: boolean) => void;
};

export function Toggle({ label, hint, checked, onChange }: Props) {
  const id = useId();
  return (
    <div className="flex min-h-10 items-center justify-between gap-4">
      <label htmlFor={id} className="flex-1 cursor-pointer">
        {label}
        {hint && (
          <span id={`${id}-hint`} className="block text-small text-ink-2">
            {hint}
          </span>
        )}
      </label>
      <Switch.Root
        id={id}
        checked={checked}
        onCheckedChange={onChange}
        aria-describedby={hint ? `${id}-hint` : undefined}
        className="relative h-5 w-[34px] flex-none rounded-full bg-ink-3 data-[state=checked]:bg-ink"
      >
        <Switch.Thumb className="absolute top-[3px] left-[3px] block size-3.5 rounded-full bg-page transition-[left] duration-150 data-[state=checked]:left-[17px]" />
      </Switch.Root>
    </div>
  );
}
