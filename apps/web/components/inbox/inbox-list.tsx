"use client";

import Link from "next/link";
import { LinkButton } from "@/components/ui/button";
import { cn } from "@/components/ui/cn";
import { Flag, Spinner, Tick } from "@/components/ui/icons";
import type { InboxRow } from "@/lib/api/client";
import { isBeingRead } from "@/lib/inbox";
import { stateWords } from "@/lib/inbox-words";
import { formatMoney } from "@/lib/money";

type Props = {
  label: string;
  rows: InboxRow[];
  /** How many there are when not all of them are loaded. */
  more?: { busy: boolean; load: () => void };
  openId: string | null;
  onOpen: () => void;
};

export function InboxGroup({ label, rows, more, openId, onOpen }: Props) {
  if (rows.length === 0) return null;
  return (
    <section>
      <h2 className="px-3.5 pt-3 pb-1 text-small text-ink-3">
        {label} {rows.length}
        {more && "+"}
      </h2>
      <ul>
        {rows.map((row) => (
          <li key={row.id}>
            <Link
              href={{ pathname: "/inbox", query: { receipt: row.id } }}
              scroll={false}
              onClick={onOpen}
              aria-current={row.id === openId ? "true" : undefined}
              className={cn(
                "flex w-full gap-2.5 px-3.5 py-2 -outline-offset-2 hover:bg-hover",
                row.id === openId && "bg-selected",
              )}
            >
              <RowIcon row={row} />
              <span className="min-w-0 flex-1">
                <span className="flex items-baseline gap-2.5">
                  <span className="min-w-0 flex-1 truncate">{row.vendor_name ?? row.file_name}</span>
                  {row.total && (
                    <span className="text-small whitespace-nowrap tabular-nums">{formatMoney(row.total)}</span>
                  )}
                </span>
                <span className="block truncate text-small text-ink-2">{stateWords(row)}</span>
              </span>
            </Link>
          </li>
        ))}
      </ul>
      {more && (
        <LinkButton className="px-3.5 py-1.5 text-small" disabled={more.busy} onClick={more.load}>
          Show more
        </LinkButton>
      )}
    </section>
  );
}

function RowIcon({ row }: { row: InboxRow }) {
  const place = "mt-[3px]";
  if (isBeingRead(row.status)) return <Spinner className={place} />;
  if (row.status === "needs_check" || row.status === "failed") return <Flag className={place} />;
  return <Tick className={place} />;
}
