import type { ReactNode } from "react";
import { Logo } from "@/components/logo";
import { PaperLight } from "@/components/paper-light";

/** Sign in, sign up, invitations and a new company: the form beside a quiet sheet of paper. */
export default function EntryLayout({ children }: { children: ReactNode }) {
  return (
    <div className="entry">
      <div className="entry-side">
        <div className="flex items-center gap-2 text-heading font-semibold tracking-[-0.01em]">
          <Logo />
          SpendPilot
        </div>
        <main className="entry-main">{children}</main>
      </div>
      {/* The still paper surface in CSS, with the moving one drawn over it once the page is idle. */}
      <aside className="entry-art" aria-hidden>
        <PaperLight look="entry" />
        <div className="entry-words">
          <p className="entry-big">
            From messy receipt
            <br />
            to clean record.
          </p>
          <p className="entry-small">
            SpendPilot reads each receipt, splits it across your client projects and checks it against your bank.
          </p>
        </div>
      </aside>
    </div>
  );
}
