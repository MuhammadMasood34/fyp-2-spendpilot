"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import {
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  useSyncExternalStore,
  type ChangeEvent,
  type KeyboardEvent,
  type ReactNode,
} from "react";
import type { Me } from "@/lib/api/client";
import { messageOf } from "@/lib/api/errors";
import { useOrganization } from "@/lib/organization";
import { useApprovals } from "@/lib/approvals";
import { SAMPLE_COMPANIES, useOpenSample, useResetSample } from "@/lib/sample";
import { signOut } from "@/lib/sign-out";
import { useHome, useReceiptList, useRefresh } from "@/lib/simple";
import { chosenOrganization } from "@/lib/stored";
import { useUploads } from "@/lib/uploads";
import { Dialog, Icon, Logo, Toasts } from "./kit";

const ON: Record<string, (path: string) => boolean> = {
  home: (path) => path === "/",
  receipts: (path) => path.startsWith("/receipts"),
  reimbursements: (path) => path.startsWith("/reimbursements"),
  projects: (path) => path.startsWith("/projects"),
  payments: (path) => path.startsWith("/payments"),
  bank: (path) => path.startsWith("/bank"),
  subs: (path) => path.startsWith("/subscriptions"),
  ask: (path) => path.startsWith("/ask"),
  team: (path) => path.startsWith("/team"),
  approvals: (path) => path.startsWith("/approvals"),
};
const HREF: Record<string, string> = {
  home: "/",
  receipts: "/receipts",
  reimbursements: "/reimbursements",
  projects: "/projects",
  payments: "/payments",
  bank: "/bank",
  subs: "/subscriptions",
  ask: "/ask",
  team: "/team",
  approvals: "/approvals",
};

function Item({ name, label, count }: { name: string; label: string; count?: number }) {
  const path = usePathname();
  const on = ON[name]?.(path) ?? false;
  return (
    <Link className={`nv ${on ? "on" : ""}`} href={HREF[name] ?? "/"} aria-current={on ? "page" : undefined}>
      <Icon name={name} size={18} />
      <span>{label}</span>
      {count ? (
        <i>
          {count}
          <span style={{ position: "absolute", width: 1, height: 1, overflow: "hidden", clip: "rect(0 0 0 0)" }}>
            {" "}
            waiting
          </span>
        </i>
      ) : null}
    </Link>
  );
}

/** The whole app around every screen: the menu, the sample banner, and the toasts. */
export function SimpleShell({ me, children }: { me: Me; children: ReactNode }) {
  const { role } = useOrganization();
  const owner = role === "owner";
  const home = useHome(owner);
  const list = useReceiptList();
  const toCheck = owner
    ? home.data?.to_check
    : list.data?.to_check.filter((row) => row.state !== "reading").length;
  const missing = home.data ? home.data.missing + home.data.now_on_statement : 0;
  const approvals = useApprovals();
  const rising = home.data?.price_rise ? 1 : 0;
  const path = usePathname();
  const nav = useRef<HTMLElement>(null);
  const mark = useRef<HTMLDivElement>(null);
  const [more, setMore] = useState(false);

  // The selected marker glides to the item that was clicked.
  useLayoutEffect(() => {
    const place = () => {
      const on = nav.current?.querySelector<HTMLElement>(".nv.on");
      if (!mark.current || !nav.current) return;
      if (!on) {
        nav.current.classList.remove("marked");
        mark.current.style.opacity = "0";
        return;
      }
      mark.current.style.setProperty("--y", `${on.offsetTop}px`);
      mark.current.style.setProperty("--h", `${on.offsetHeight}px`);
      mark.current.style.opacity = "1";
      nav.current.classList.add("marked");
    };
    place();
    addEventListener("resize", place);
    return () => removeEventListener("resize", place);
  }, [path, owner]);

  // Phones: More closes after moving to another screen, on Escape, or on a tap outside.
  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setMore(false);
  }, [path]);
  useEffect(() => {
    if (!more) return;
    const outside = (event: MouseEvent) => !nav.current?.contains(event.target as Node) && setMore(false);
    const escape = (event: globalThis.KeyboardEvent) => event.key === "Escape" && setMore(false);
    addEventListener("mousedown", outside);
    addEventListener("keydown", escape);
    return () => {
      removeEventListener("mousedown", outside);
      removeEventListener("keydown", escape);
    };
  }, [more]);

  return (
    <Toasts>
      <div className="s">
        <nav className="side" aria-label="Main" ref={nav}>
          <div className="nv-mark" ref={mark} aria-hidden />
          <div className="brand">
            <Logo />
            SpendPilot
          </div>
          {owner ? <Item name="home" label="Home" /> : null}
          <Item name="receipts" label="Receipts" count={toCheck} />
          <Item name="approvals" label="Approvals" count={approvals.data?.waiting.length} />
          {owner ? (
            <>
              <Item name="projects" label="Projects" />
              <Item name="payments" label="Client payments" />
            </>
          ) : null}
          <button
            className={`more ${["reimbursements", "bank", "subs", "ask", "team"].some((name) => ON[name]?.(path)) ? "on" : ""}`}
            aria-expanded={more}
            aria-controls="more-menu"
            onClick={() => setMore(!more)}
          >
            <Icon name="more" size={18} />
            <span>More</span>
            {missing || rising ? <span className="pip" aria-label="Something is waiting" /> : null}
          </button>
          <div className={`rest ${more ? "open" : ""}`} id="more-menu">
            <Item name="reimbursements" label="Reimbursements" />
            {owner ? (
              <>
                <h2>Once a month</h2>
                <Item name="bank" label="Bank check" count={missing} />
                <Item name="subs" label="Subscriptions" count={rising} />
                <h2>Help</h2>
                <Item name="ask" label="Ask" />
                <Item name="team" label="Team" />
              </>
            ) : null}
            <CompanyMenu me={me} />
          </div>
        </nav>
        <main className="m">
          <SampleBanner />
          {children}
        </main>
      </div>
    </Toasts>
  );
}

const MENU_ITEMS = ".menu [role^='menuitem']:not(:disabled)";

function CompanyMenu({ me }: { me: Me }) {
  const organization = useOrganization();
  const router = useRouter();
  const openSample = useOpenSample();
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  const items = () => [...(box.current?.querySelectorAll<HTMLElement>(MENU_ITEMS) ?? [])];
  const close = (focusButton: boolean) => {
    setOpen(false);
    if (focusButton) button.current?.focus();
  };
  const switchCompany = (id: string) => {
    chosenOrganization.write(id);
    setOpen(false);
    router.push("/");
  };
  useEffect(() => {
    if (!open) return;
    box.current?.querySelector<HTMLElement>(MENU_ITEMS)?.focus();
    const outside = (event: MouseEvent) => !box.current?.contains(event.target as Node) && setOpen(false);
    addEventListener("mousedown", outside);
    return () => removeEventListener("mousedown", outside);
  }, [open]);
  // Arrow keys move through the menu, Home and End jump, Escape and Tab close it.
  const keys = (event: KeyboardEvent<HTMLDivElement>) => {
    const list = items();
    const at = list.indexOf(document.activeElement as HTMLElement);
    const go = (index: number) => {
      event.preventDefault();
      list[(index + list.length) % list.length]?.focus();
    };
    if (event.key === "ArrowDown") go(at + 1);
    else if (event.key === "ArrowUp") go(at - 1);
    else if (event.key === "Home") go(0);
    else if (event.key === "End") go(list.length - 1);
    else if (event.key === "Escape") {
      event.preventDefault();
      event.stopPropagation();
      close(true);
    } else if (event.key === "Tab") close(false);
  };
  return (
    <div className="foot" ref={box} onKeyDown={open ? keys : undefined}>
      <button
        ref={button}
        className="who"
        aria-haspopup="menu"
        aria-expanded={open}
        onClick={() => setOpen(!open)}
        onKeyDown={(event) => {
          if (event.key === "ArrowUp" || event.key === "ArrowDown") {
            event.preventDefault();
            setOpen(true);
          }
        }}
      >
        <span className="avatar" aria-hidden>
          {organization.name.trim().charAt(0).toUpperCase() || "S"}
        </span>
        <span>
          <b>{organization.name}</b>
          <span className="g org">{me.name}</span>
        </span>
        <Icon name="updown" size={16} />
      </button>
      {open ? (
        <div className="menu" role="menu" aria-label="Company and account">
          <p className="who-email">{me.email}</p>
          <hr />
          {me.organizations.length > 1
            ? me.organizations.filter((item) => !item.is_sample).map((item) => (
                <button
                  key={item.id}
                  role="menuitemradio"
                  aria-checked={item.id === organization.id}
                  tabIndex={-1}
                  onClick={() => switchCompany(item.id)}
                >
                  {item.name}
                  {item.id === organization.id ? <Icon name="check" size={16} /> : null}
                </button>
              ))
            : null}
          {me.sample_login ? (
            <p className="g" style={{ padding: "6px 12px", fontSize: 13 }}>
              A sample login. It can only use the sample company.
            </p>
          ) : null}
          {!me.sample_login ? SAMPLE_COMPANIES.map(({ scenario, name }) => {
            const existing = me.organizations.filter((item) => item.is_sample && item.name === name);
            if (existing.length) return existing.map((item) => (
              <button
                key={item.id}
                role="menuitemradio"
                aria-checked={item.id === organization.id}
                tabIndex={-1}
                onClick={() => switchCompany(item.id)}
              >
                {name}{existing.length > 1 ? (item.role === "owner" ? " · Your copy" : " · Shared") : ""}
                {item.id === organization.id ? <Icon name="check" size={16} /> : null}
              </button>
            ));
            return (
              <button
                key={scenario}
                role="menuitem"
                tabIndex={-1}
                disabled={openSample.isPending}
                onClick={() => openSample.mutate(scenario, { onSuccess: () => setOpen(false) })}
              >
                {openSample.isPending && openSample.variables === scenario ? "Opening…" : name}
              </button>
            );
          }) : null}
          {openSample.isError ? (
            <p className="err" role="alert" style={{ padding: "6px 12px", fontSize: 13 }}>
              {messageOf(openSample.error)}
            </p>
          ) : null}
          {!me.sample_login ? (
            <Link role="menuitem" tabIndex={-1} href="/new-organization">
              New company
            </Link>
          ) : null}
          <hr />
          <button role="menuitem" tabIndex={-1} onClick={() => void signOut()}>
            Sign out
          </button>
        </div>
      ) : null}
    </div>
  );
}

function SampleBanner() {
  const { is_sample: isSample, role } = useOrganization();
  const [asking, setAsking] = useState(false);
  const reset = useResetSample();
  if (!isSample) return null;
  return (
    <div className="banner">
      <span>
        <b style={{ fontWeight: 500 }}>Sample company.</b> <span className="g">Made-up data, separate from yours.</span>
      </span>
      {role === "owner" ? (
        <button className="btn" onClick={() => setAsking(true)}>
          Reset
        </button>
      ) : null}
      {asking ? (
        <Dialog title="Start the sample again?" onClose={() => !reset.isPending && setAsking(false)}>
          <p className="g">Everything you changed here is set aside and the sample starts as new. Your own company is not touched.</p>
          {reset.isPending ? (
            <p style={{ marginTop: 12, display: "flex", gap: 10, alignItems: "center" }}>
              <span className="spin" /> Setting it up again…
            </p>
          ) : null}
          {reset.isError ? (
            <p className="err" style={{ marginTop: 12 }}>
              {messageOf(reset.error)}
            </p>
          ) : null}
          <div className="ft">
            <button
              className="btn p"
              disabled={reset.isPending}
              onClick={() => reset.mutate(undefined, { onSuccess: () => setAsking(false) })}
            >
              Start again
            </button>
            <button className="btn" disabled={reset.isPending} onClick={() => setAsking(false)}>
              Keep it
            </button>
          </div>
        </Dialog>
      ) : null}
    </div>
  );
}

const ACCEPT = ".pdf,image/jpeg,image/png,image/webp,image/heic,.heic";

/** "Add a receipt": choose or drop files. One file opens it; several open the list. */
/** Send files to be read, then open the receipt (one file) or the list (several). */
export function useSendFiles() {
  const { uploads, add } = useUploads();
  const router = useRouter();
  const refresh = useRefresh();
  const [waiting, setWaiting] = useState<{ from: number; count: number } | null>(null);

  const start = (files: FileList | null) => {
    if (!files?.length) return;
    const from = uploads.reduce((last, item) => Math.max(last, item.id), 0);
    setWaiting({ from, count: files.length });
    add(files, null);
  };

  useEffect(() => {
    if (!waiting) return;
    const mine = uploads.filter((item) => item.id > waiting.from);
    if (mine.length < waiting.count) return;
    const finished = mine.every((item) => ["added", "already", "failed"].includes(item.state));
    if (!finished) return;
    // The uploads live outside React; this effect is where their end is noticed.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setWaiting(null);
    void refresh();
    const first = mine.find((item) => item.document)?.document;
    if (waiting.count === 1 && first) router.push(`/receipts/${first.id}`);
    else if (mine.some((item) => item.document)) router.push("/receipts");
  }, [uploads, waiting, router, refresh]);

  const failed = uploads.filter((item) => item.state === "failed").slice(-1)[0];
  return { uploads, waiting, start, failed };
}

export const ACCEPT_FILES = ACCEPT;

/** Phones and tablets: a touch screen is the main pointer. */
const TOUCH = "(pointer: coarse)";
function useTouch() {
  return useSyncExternalStore(
    (changed) => {
      const query = window.matchMedia(TOUCH);
      query.addEventListener("change", changed);
      return () => query.removeEventListener("change", changed);
    },
    () => window.matchMedia(TOUCH).matches,
    () => false,
  );
}

// On a phone any photo is offered, so the photo library opens; the server checks the type.
const PHONE_ACCEPT = `image/*,${ACCEPT}`;

export function AddReceipt() {
  const { uploads, waiting, start, failed } = useSendFiles();
  const input = useRef<HTMLInputElement>(null);
  const camera = useRef<HTMLInputElement>(null);
  const [over, setOver] = useState(false);
  const touch = useTouch();

  const mine = waiting ? uploads.filter((item) => item.id > waiting.from) : [];
  const picked = (event: ChangeEvent<HTMLInputElement>) => {
    start(event.target.files);
    event.target.value = "";
  };
  if (touch)
    return (
      <>
        <div className="drop" style={{ cursor: "default" }}>
          {waiting ? <span className="spin" style={{ width: 28, height: 28 }} /> : <Icon name="receipts" size={28} />}
          <span>
            <b>{waiting ? "Sending your receipt…" : "Add a receipt"}</b>
            <span className="g">
              {waiting
                ? `${mine.filter((item) => item.state === "added" || item.state === "already").length} of ${waiting.count} sent`
                : "Take a photo of it, or choose a photo or PDF. We read it for you."}
            </span>
          </span>
          <span style={{ display: "grid", gap: 8, width: "100%" }}>
            <button className="btn p" style={{ minHeight: 48 }} disabled={!!waiting} onClick={() => camera.current?.click()}>
              Take a photo
            </button>
            <button className="btn" style={{ minHeight: 48 }} disabled={!!waiting} onClick={() => input.current?.click()}>
              Photo or file
            </button>
          </span>
        </div>
        <input ref={camera} type="file" accept="image/*" capture="environment" hidden onChange={picked} />
        <input ref={input} type="file" multiple accept={PHONE_ACCEPT} hidden onChange={picked} />
        {failed && !waiting ? (
          <p className="err" style={{ marginTop: 10 }}>
            {failed.name}: {failed.message}
          </p>
        ) : null}
      </>
    );
  return (
    <>
      <button
        className={`drop ${over ? "over" : ""}`}
        onClick={() => input.current?.click()}
        onDragOver={(event) => {
          event.preventDefault();
          setOver(true);
        }}
        onDragLeave={() => setOver(false)}
        onDrop={(event) => {
          event.preventDefault();
          setOver(false);
          start(event.dataTransfer.files);
        }}
      >
        {waiting ? <span className="spin" style={{ width: 28, height: 28 }} /> : <Icon name="receipts" size={28} />}
        <span>
          <b>{waiting ? "Sending your receipt…" : "Add a receipt"}</b>
          <span className="g">
            {waiting
              ? `${mine.filter((item) => item.state === "added" || item.state === "already").length} of ${waiting.count} sent`
              : "Drop a PDF or photo here. We read it for you."}
          </span>
        </span>
        <span className="btn p">Choose file</span>
      </button>
      <input
        ref={input}
        type="file"
        multiple
        accept={ACCEPT}
        hidden
        onChange={(event) => {
          start(event.target.files);
          event.target.value = "";
        }}
      />
      {failed && !waiting ? (
        <p className="err" style={{ marginTop: 10 }}>
          {failed.name}: {failed.message}
        </p>
      ) : null}
    </>
  );
}
