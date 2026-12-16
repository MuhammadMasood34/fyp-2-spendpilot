import type { ReactNode } from "react";
import { Logo } from "@/components/logo";

export default function EntryLayout({ children }: { children: ReactNode }) {
  return (
    <div className="mx-auto flex min-h-dvh w-full max-w-[400px] flex-col px-4 py-10">
      <div className="flex items-center gap-[9px] text-heading font-medium tracking-[-0.01em]">
        <Logo />
        SpendPilot
      </div>
      <main className="my-auto py-12">{children}</main>
    </div>
  );
}
