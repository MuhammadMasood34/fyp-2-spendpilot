"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, type ReactNode } from "react";
import { useToast } from "@/components/ui/toast";
import { messageOf } from "@/lib/api/errors";
import { formatMoney } from "@/lib/money";
import type { Money, ReceiptRow, Share } from "@/lib/simple";

// Words and numbers

/** "Rs 23,650" or "$638.42", from whole minor units. */
export const rs = (money: Money | null | undefined) => (money ? formatMoney(money) : "");

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const LONG_MONTHS = [
  "January", "February", "March", "April", "May", "June",
  "July", "August", "September", "October", "November", "December",
];

/** "9 Dec" from "2026-12-09". Read as text, so no time zone can move the day. */
export function day(iso: string | null | undefined): string {
  if (!iso) return "";
  const [, month = 1, date = 1] = iso.split("-").map(Number);
  return `${date} ${MONTHS[month - 1] ?? ""}`;
}

export function longDay(iso: string | null | undefined): string {
  if (!iso) return "";
  const [year, month = 1, date = 1] = iso.split("-").map(Number);
  return `${date} ${LONG_MONTHS[month - 1] ?? ""} ${year}`;
}

export function monthName(iso: string | null | undefined): string {
  if (!iso) return "";
  return LONG_MONTHS[Number(iso.split("-")[1]) - 1] ?? "";
}

export const plural = (count: number, word: string) => `${count} ${word}${count === 1 ? "" : "s"}`;

export const projectColor = (slot: number | null | undefined) =>
  ({ "--c": `var(--p${slot && slot >= 1 && slot <= 3 ? slot : 4})` }) as React.CSSProperties;

export const whereTo = (projects: Share[]) =>
  projects.length ? projects.map((project) => project.name).join(" and ") : "No project yet";

// Icons: one set, drawn on a 20px grid with a 1.5px line

const PATHS: Record<string, ReactNode> = {
  check: <path d="M4.5 10.5 8 14l7.5-8" />,
  updown: <path d="M7 7.5 10 4.5l3 3M7 12.5l3 3 3-3" />,
  more: (
    <>
      <circle cx="4.5" cy="10" r="0.6" fill="currentColor" />
      <circle cx="10" cy="10" r="0.6" fill="currentColor" />
      <circle cx="15.5" cy="10" r="0.6" fill="currentColor" />
    </>
  ),
  close: <path d="m5 5 10 10M15 5 5 15" />,
  alert: <path d="M10 6.5v4.5M10 13.75v.25M10 2.75l8 14H2z" />,
  home: <path d="M3 9l7-6 7 6v8H3z" />,
  receipts: <path d="M5 2.5h10v15l-2.5-1.6L10 17.5l-2.5-1.6L5 17.5zM8 7h4M8 10.5h4" />,
  bank: <path d="M3 8l7-5 7 5zM5 8v7M10 8v7M15 8v7M3 17h14" />,
  projects: <path d="M2.5 5h5l2 2h8v9h-15z" />,
  payments: <path d="M2.5 5.5h15v10h-15zM2.5 9h15M5.5 12.5h3" />,
  reimbursements: <path d="M7 5.5H17v10H3v-6m4-7-3 3 3 3m5 1.5h2" />,
  subs: <path d="M4 8a6.5 6.5 0 0112-1M16 3v4h-4M16 12a6.5 6.5 0 01-12 1M4 17v-4h4" />,
  ask: <path d="M3 4h14v10H9l-4 3v-3H3z" />,
  approvals: <path d="M4 2.5h8l4 4v11H4zM12 2.5v4h4M7 12l2 2 4-4.5" />,
  team: (
    <>
      <circle cx="7.5" cy="7" r="3" />
      <path d="M2 17c0-3 2.5-5 5.5-5s5.5 2 5.5 5M13 4.5a3 3 0 010 5M15 12.5c2 .6 3 2.3 3 4.5" />
    </>
  ),
};

export function Icon({ name, size = 20 }: { name: keyof typeof PATHS | string; size?: number }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 20 20"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.5"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden
    >
      {PATHS[name]}
    </svg>
  );
}

export const Logo = () => (
  <svg width="22" height="22" viewBox="0 0 20 20" aria-hidden>
    <path d="M3 2h14v16l-3.5-2.2L10 18l-3.5-2.2L3 18z" fill="var(--ink)" />
    <path d="M6.3 10.6 13.8 6l-2.3 8-1.7-2.9z" fill="var(--sp-mark)" />
  </svg>
);

// Page parts

export function Head({ title, lead, action }: { title: ReactNode; lead?: ReactNode; action?: ReactNode }) {
  return (
    <div className="hd">
      <div>
        <h1>{title}</h1>
        {lead ? <p className="lead">{lead}</p> : null}
      </div>
      {action}
    </div>
  );
}

export function Loading({ label = "Loading" }: { label?: string }) {
  return (
    <div role="status" aria-label={label}>
      <div className="sk" style={{ height: 44, width: 280, maxWidth: "100%", marginBottom: 24 }} />
      <div className="sk" style={{ height: 120, marginBottom: 12 }} />
      <div className="sk" style={{ height: 60 }} />
    </div>
  );
}

export function Failed({ error, retry }: { error: unknown; retry?: () => void }) {
  const noPermission = (error as { status?: number })?.status === 403;
  return (
    <div className="err" role="alert">
      <p>{noPermission ? "Only an owner can see this." : messageOf(error)}</p>
      {retry && !noPermission ? (
        <button className="btn" style={{ marginTop: 12 }} onClick={retry}>
          Try again
        </button>
      ) : null}
    </div>
  );
}

const STATE: Record<string, [string, string]> = {
  check: ["w", "Needs a check"],
  duplicate: ["b", "Added twice?"],
  reading: ["", "Reading"],
  failed: ["b", "Couldn’t read"],
};

/** One receipt in a list. With a project, shows that project's part. */
export function ReceiptLine({ row, project }: { row: ReceiptRow; project?: string }) {
  const part = project ? row.projects.find((item) => item.project_id === project) : undefined;
  const reading = row.state === "reading" && !row.reading_delayed;
  const badge = row.reading_delayed ? ["w", "Reading delayed"] : STATE[row.state];
  const label =
    row.note === "no_receipt"
      ? ", no receipt"
      : row.note === "waiting"
        ? ", not on the statement yet"
        : row.note === "cash"
          ? ", paid in cash"
          : "";
  const body = (
    <>
      {reading ? <span className="spin" /> : null}
      <div className="t">
        {row.vendor}
        <small>
          {[day(row.on), project ? row.kind : row.state === "done" ? whereTo(row.projects) : row.kind]
            .filter(Boolean)
            .join(", ")}
          {label}
        </small>
      </div>
      {badge ? <span className={`tag ${badge[0]}`}>{badge[1]}</span> : null}
      <div className="a n">
        {rs(part?.amount ?? row.amount)}
        {row.original && !project ? <small>{rs(row.original)}</small> : null}
      </div>
    </>
  );
  return row.document_id ? (
    <Link className="row" href={`/receipts/${row.document_id}`}>
      {body}
    </Link>
  ) : (
    <div className="row">{body}</div>
  );
}

// Toasts: the app has one set of notifications (components/ui/toast), in one corner.

type Say = (message: string, tone?: "success" | "error") => void;
export function useSay(): Say {
  const toast = useToast();
  return useCallback<Say>((message, tone) => toast(message, undefined, tone), [toast]);
}

/** Kept so screens need no change; the notifications live in the app's providers. */
export const Toasts = ({ children }: { children: ReactNode }) => children;

// Dialogs

const FOCUSABLE = 'a[href], button:not(:disabled), input:not(:disabled), select:not(:disabled), textarea:not(:disabled), [tabindex]:not([tabindex="-1"])';

/** For short decisions. Escape, a click outside or the close button cancel; Tab stays inside. */
export function Dialog({ title, onClose, children }: { title: string; onClose: () => void; children: ReactNode }) {
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const before = document.activeElement as HTMLElement | null;
    box.current?.focus();
    return () => before?.focus?.();
  }, []);
  useEffect(() => {
    const key = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
      if (event.key !== "Tab" || !box.current) return;
      const items = [...box.current.querySelectorAll<HTMLElement>(FOCUSABLE)];
      const first = items[0];
      const last = items[items.length - 1];
      if (!first || !last) return;
      if (event.shiftKey && (document.activeElement === first || document.activeElement === box.current)) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first.focus();
      }
    };
    addEventListener("keydown", key);
    return () => removeEventListener("keydown", key);
  }, [onClose]);
  return (
    <div className="ov" onClick={(event) => event.target === event.currentTarget && onClose()}>
      <div className="dg" role="dialog" aria-modal="true" aria-label={title} ref={box} tabIndex={-1}>
        <h2>{title}</h2>
        <button className="x" aria-label="Close" onClick={onClose}>
          <Icon name="close" size={16} />
        </button>
        {children}
      </div>
    </div>
  );
}

/** Copy text, and say whether it worked. */
export async function copyText(text: string, say: Say, done: string) {
  try {
    await navigator.clipboard.writeText(text);
    say(done);
  } catch {
    say("Copying is blocked here. Select the text and copy it yourself.", "error");
  }
}
