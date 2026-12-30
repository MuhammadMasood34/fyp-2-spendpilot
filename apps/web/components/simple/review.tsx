"use client";

import { useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState, type CSSProperties } from "react";
import { messageOf } from "@/lib/api/errors";
import { useOrganization } from "@/lib/organization";
import { useProjects } from "@/lib/queries";
import {
  simpleKey,
  useDocumentAction,
  useFixReceipt,
  useReceiptFile,
  useReopenReceipt,
  useReceiptView,
  useSaveReceipt,
  useUseBank,
  type Money,
  type ReceiptRow,
  type ReceiptView,
} from "@/lib/simple";
import { PaperLight } from "@/components/paper-light";
import { whySaveIsOff } from "@/lib/review";
import { ReadFields } from "./fields";
import { Dialog, Failed, Icon, Loading, longDay, projectColor, rs, useSay, whereTo } from "./kit";
import { CheckBox } from "./check";
import { PaybackButton } from "./payback";
import { byProject } from "./order";

const WHOLE = 10_000;

const back = (
  <Link className="back" href="/receipts">
    <span aria-hidden>←</span> All receipts
  </Link>
);

/** Rows that appear one after another when reading finishes. */
const nth = (index: number) => ({ "--i": index }) as CSSProperties;

export function ReviewScreen({ documentId }: { documentId: string }) {
  const view = useReceiptView(documentId);
  const phase = view.data ? (view.data.state === "reading" ? "reading" : "read") : null;
  // The reveal plays once: only when this screen watched the reading finish.
  const [last, setLast] = useState(phase);
  const [reveal, setReveal] = useState(false);
  if (phase !== last) {
    setLast(phase);
    if (last === "reading" && phase === "read") setReveal(true);
  }
  if (view.isPending) return <Loading label="Loading the receipt" />;
  if (view.isError) {
    return (
      <>
        {back}
        <Failed error={view.error} retry={() => view.refetch()} />
      </>
    );
  }
  // Start again only when reading ends, so a save never resets the screen under the person.
  return <Review key={`${view.data.document_id}:${phase}`} view={view.data} reveal={reveal} />;
}

/** The receipt itself, raised like a sheet of paper: its pages when we have them, otherwise what was read. */
function Paper({ view }: { view: ReceiptView }) {
  const file = useReceiptFile(view.document_id, view.state !== "reading");
  const pages = file.data?.pages ?? [];
  if (pages.length) {
    return (
      <div className="stage">
        {pages.map((src, index) => (
          <a className="shot" key={index} href={src} target="_blank" rel="noreferrer" title="Open full size">
            {/* eslint-disable-next-line @next/next/no-img-element -- a private link that expires */}
            <img src={src} alt={pages.length > 1 ? `${view.file_name}, page ${index + 1}` : view.file_name} />
          </a>
        ))}
        <p className="file">
          <span>{view.file_name}</span>
          <span>{pages.length > 1 ? `${pages.length} pages` : "Click to open full size"}</span>
        </p>
      </div>
    );
  }
  return (
    <div className="stage">
      <div className="paper">
        <h3>{view.vendor ?? view.file_name}</h3>
        <p style={{ margin: "2px 0 12px" }}>{longDay(view.on)}</p>
        {view.lines.map((line, index) => (
          <div className="l" key={index}>
            <span>{line.text}</span>
            <span className="n">{rs(line.amount)}</span>
          </div>
        ))}
        {view.total ? (
          <div className="tt">
            <span>Total</span>
            <span className="n">{rs(view.total)}</span>
          </div>
        ) : null}
      </div>
      <p className="file">
        <span>{view.file_name}</span>
      </p>
    </div>
  );
}

/** A share of a total for display only, rounded down to whole minor units. */
function shareOf(total: Money | null | undefined, bp: number): Money | null {
  if (!total || bp <= 0) return null;
  return { amount_minor: Number((BigInt(total.amount_minor) * BigInt(bp)) / BigInt(WHOLE)), currency: total.currency };
}

/** Equal parts of a total by the largest remainder, in whole minor units. Never floats. */
function parts(total: Money | null | undefined, shares: number[]): (Money | null)[] {
  if (!total) return shares.map(() => null);
  const amount = BigInt(total.amount_minor);
  const raw = shares.map((share) => amount * BigInt(share));
  const floor = raw.map((value) => value / BigInt(WHOLE));
  let left = amount - floor.reduce((sum, value) => sum + value, BigInt(0));
  const order = raw
    .map((value, index) => [value % BigInt(WHOLE), index] as const)
    .sort((a, b) => (b[0] > a[0] ? 1 : b[0] < a[0] ? -1 : a[1] - b[1]));
  for (const [, index] of order) {
    if (left <= BigInt(0)) break;
    floor[index] = (floor[index] ?? BigInt(0)) + BigInt(1);
    left -= BigInt(1);
  }
  return floor.map((value) => ({ amount_minor: Number(value), currency: total.currency }));
}

const equalShares = (count: number) =>
  Array.from({ length: count }, (_, index) => Math.floor(WHOLE / count) + (index < WHOLE % count ? 1 : 0));

/** 3350 basis points as "33.5", from the digits, so no rounding creeps in. */
function percentText(bp: number): string {
  const digits = String(bp).padStart(3, "0");
  const fraction = digits.slice(-2).replace(/0+$/, "");
  return fraction ? `${digits.slice(0, -2)}.${fraction}` : digits.slice(0, -2);
}

/** "33.5" as 3350 basis points, read as text so no rounding creeps in. */
function toBp(text: string): number | null {
  const match = /^\s*(\d{1,3})(?:[.,](\d{0,2}))?\s*$/.exec(text);
  if (!match) return null;
  const value = Number(match[1]) * 100 + Number((match[2] ?? "").padEnd(2, "0") || 0);
  return value <= WHOLE ? value : null;
}

function Review({ view, reveal }: { view: ReceiptView; reveal: boolean }) {
  const say = useSay();
  const router = useRouter();
  const queries = useQueryClient();
  const { id: orgId } = useOrganization();
  const projects = useProjects();
  const save = useSaveReceipt();
  const fix = useFixReceipt();
  const action = useDocumentAction();
  const useBank = useUseBank();
  const reopen = useReopenReceipt();
  const [asking, setAsking] = useState<"not-a-receipt" | "reopen" | null>(null);

  const [chosen, setChosen] = useState<string[]>(view.shares.map((share) => share.project_id));
  const [equal, setEqual] = useState(view.equal || view.shares.length <= 1);
  const [typed, setTyped] = useState<Record<string, string>>(
    Object.fromEntries(view.shares.map((share) => [share.project_id, percentText(share.share_bp)])),
  );
  const [own, setOwn] = useState(false);
  const [payment, setPayment] = useState<string | null>(view.payment === "choose" ? null : view.charge_id);
  const [cash, setCash] = useState(view.payment === "cash");
  const [nextTime, setNextTime] = useState(true);

  if (view.state === "reading" && view.reading_delayed) {
    return (
      <>
        {back}
        <div className="fields" role="status" style={{ maxWidth: 560 }}>
          <div className="rh">
            <h1>Reading is taking longer</h1>
            <span className="tag w">Delayed</span>
          </div>
          <p className="lead">{view.file_name}</p>
          <p className="g">
            {view.can_retry_reading
              ? "Your file was uploaded. Try reading it again."
              : "Your file was uploaded. You can leave this page and come back to check it."}
          </p>
          {action.isError ? <p className="err">{messageOf(action.error)}</p> : null}
          {view.can_retry_reading ? (
            <div className="ft">
              <button
                className="btn p"
                disabled={action.isPending}
                onClick={() => action.mutate({ documentId: view.document_id, action: "retry" })}
              >
                {action.isPending ? "Trying again…" : "Try again"}
              </button>
            </div>
          ) : null}
        </div>
      </>
    );
  }

  if (view.state === "reading") {
    return (
      <>
        {back}
        <div className="rev">
          <div className="stage">
            <div className="paper reading" aria-hidden>
              <PaperLight look="reading" />
              <span className="sk" style={{ width: "55%", height: 14 }} />
              <span className="sk" style={{ width: "35%", height: 10, marginTop: 8 }} />
              {[78, 64, 70, 52].map((width, index) => (
                <span className="sk line" key={index} style={{ width: `${width}%` }} />
              ))}
              <span className="sk" style={{ width: "100%", height: 1, marginTop: 18 }} />
              <span className="sk" style={{ width: "40%", height: 14, marginTop: 12, marginLeft: "auto" }} />
            </div>
          </div>
          <div className="fields">
            <div className="rh">
              <h1>Reading receipt</h1>
              <span className="tag">Reading</span>
            </div>
            <p className="step">
              <span className="spin" />
              Finding the vendor and total, and checking for duplicates.
            </p>
            <dl className="facts" aria-hidden>
              {["Paid to", "Date", "Total", "Type"].map((label) => (
                <div key={label}>
                  <dt>{label}</dt>
                  <dd>
                    <span className="sk" style={{ display: "block", width: label === "Total" ? 120 : 160, height: 14 }} />
                  </dd>
                </div>
              ))}
            </dl>
          </div>
        </div>
      </>
    );
  }

  if (view.state === "failed") {
    return (
      <>
        {back}
        <div className="fields" style={{ maxWidth: 560 }}>
          <div className="rh">
            <h1>We couldn’t read this receipt</h1>
            <span className="tag b">Couldn’t read</span>
          </div>
          <p className="lead">{view.failure ?? "Something went wrong while reading it."}</p>
          <p className="g" style={{ marginTop: 4 }}>A clearer photo or a PDF usually works.</p>
          {action.isError ? <p className="err" style={{ marginTop: 12 }}>{messageOf(action.error)}</p> : null}
          <div className="ft">
            <button
              className="btn p"
              disabled={action.isPending}
              onClick={() => action.mutate({ documentId: view.document_id, action: "retry" })}
            >
              {action.isPending ? "Trying again…" : "Try again"}
            </button>
          </div>
        </div>
      </>
    );
  }

  if (view.state === "duplicate") {
    const original = view.duplicate_of;
    return (
      <>
        {back}
        <div className="rev">
          <Paper view={view} />
          <div className="fields">
            <div className="rh">
              <h1>This looks like the same receipt twice</h1>
              <span className="tag b">Added twice?</span>
            </div>
            <p className="lead">
              {original?.added_by ?? "Someone"} already added {original?.vendor ?? "this receipt"}
              {original?.total ? `, ${rs(original.total)}` : ""}
              {original?.on ? `, on ${longDay(original.on)}` : ""}.
            </p>
            {action.isError ? <p className="err" style={{ marginTop: 12 }}>{messageOf(action.error)}</p> : null}
            {view.is_owner ? (
              <div className="ft">
                <button
                  className="btn p"
                  disabled={action.isPending}
                  onClick={() =>
                    action.mutate(
                      { documentId: view.document_id, action: "remove" },
                      {
                        onSuccess: () => {
                          say("Duplicate removed");
                          router.push("/receipts");
                        },
                      },
                    )
                  }
                >
                  Remove this one
                </button>
                <button
                  className="btn"
                  disabled={action.isPending}
                  onClick={() => action.mutate({ documentId: view.document_id, action: "keep" })}
                >
                  It’s a different one
                </button>
              </div>
            ) : (
              <p className="g" style={{ marginTop: 16 }}>An owner will decide.</p>
            )}
          </div>
        </div>
      </>
    );
  }

  const done = view.state === "done";
  const active = (projects.data?.items ?? []).filter((project) => !project.archived_at).sort(byProject);
  const ordered = active.filter((project) => chosen.includes(project.id)).map((project) => project.id);
  const shares = equal ? equalShares(ordered.length) : ordered.map((id) => toBp(typed[id] ?? "") ?? 0);
  const sum = shares.reduce((total, value) => total + value, 0);
  const amounts = parts(view.booked, shares);
  const doubt = view.doubt;
  const waitingForChoice = view.payment === "choose" && payment === null && !cash;

  const toggle = (projectId: string) => {
    setChosen((now) => (now.includes(projectId) ? now.filter((id) => id !== projectId) : [...now, projectId]));
    setEqual(true);
    setOwn(false);
  };

  const startOwn = () => {
    const now = equalShares(ordered.length);
    setTyped(Object.fromEntries(ordered.map((id, index) => [id, percentText(now[index] ?? 0)])));
    setEqual(false);
    setOwn(true);
  };

  const nextReceipt = () => {
    const list = queries.getQueryData<{ to_check: ReceiptRow[] }>([...simpleKey(orgId), "receipts"]);
    return list?.to_check.find(
      (row) => row.document_id && row.document_id !== view.document_id && (row.state === "check" || row.state === "duplicate"),
    );
  };

  const onSave = () => {
    if (!view.receipt_id || view.version === null) return;
    save.mutate(
      {
        receiptId: view.receipt_id,
        body: {
          version: view.version,
          shares: ordered.map((project_id, index) => ({ project_id, share_bp: shares[index] ?? 0 })),
          equal,
          charge_id: cash ? null : payment || null,
          cash,
          next_time: done ? false : nextTime,
        },
      },
      {
        onSuccess: async (saved) => {
          say(`${saved.vendor ?? "Receipt"} saved to ${whereTo(saved.shares)}`);
          if (done) return;
          await queries.refetchQueries({ queryKey: [...simpleKey(orgId), "receipts"] });
          const next = nextReceipt();
          router.push(next ? `/receipts/${next.document_id}` : "/receipts");
        },
      },
    );
  };

  const fixTotal = (total: Money | null | undefined) => {
    if (!view.receipt_id || view.version === null || !total) return;
    fix.mutate({ receiptId: view.receipt_id, body: { version: view.version, total } });
  };

  let paymentNote: React.ReactNode;
  if (cash && !done) {
    paymentNote = (
      <div className="nt o">
        Paid in cash, so it won’t be on the bank statement.{" "}
        {view.payment !== "cash" ? (
          <button className="lk" onClick={() => setCash(false)}>
            Not cash
          </button>
        ) : null}
      </div>
    );
  } else if (view.payment === "choose" && !done) {
    paymentNote = (
      <div className="nt">
        <b className="nt-title">Which payment is this?</b>
        <p className="g">More than one bank payment could fit. Choose the right one.</p>
        <div className="choices">
          {view.choices.map((choice) => (
            <label key={choice.charge_id} className="ck">
              <input
                type="radio"
                name="payment"
                checked={payment === choice.charge_id}
                onChange={() => setPayment(choice.charge_id)}
              />
              <span>
                {choice.description}, <span className="n">{rs(choice.amount)}</span> on {longDay(choice.on)}
              </span>
            </label>
          ))}
          <label className="ck">
            <input type="radio" name="payment" checked={payment === ""} onChange={() => setPayment("")} />
            <span>None of these</span>
          </label>
        </div>
      </div>
    );
  } else if (view.payment === "found") {
    paymentNote = (
      <div className="nt">
        {view.sentence}
        <br />
        <button
          className="btn"
          disabled={useBank.isPending}
          onClick={() =>
            view.receipt_id &&
            view.charge_id &&
            useBank.mutate(
              { receiptId: view.receipt_id, chargeId: view.charge_id },
              { onSuccess: () => say("Now using the bank amount") },
            )
          }
        >
          Use the bank amount
        </button>
        {useBank.isError ? <p className="err" style={{ marginTop: 10 }}>{messageOf(useBank.error)}</p> : null}
      </div>
    );
  } else {
    const notYet = view.payment === "none" || view.payment === "waiting";
    paymentNote = (
      <div className="nt o">
        {view.sentence}
        {notYet && view.booked && view.total && view.booked.currency !== view.total.currency ? (
          <> We count {rs(view.booked)} for now, at that day’s exchange rate.</>
        ) : null}
        {view.payment === "none" && !done ? (
          <>
            {" "}
            <button className="lk" onClick={() => setCash(true)}>
              Paid in cash
            </button>
          </>
        ) : null}
      </div>
    );
  }

  const blocked = whySaveIsOff({
    unsure: done ? [] : (view.unsure ?? []),
    canSave: view.can_save,
    waitingForChoice,
    projects: ordered.length,
    sharesAddUp: equal || sum === WHOLE,
  });

  const leftBp = WHOLE - sum;
  const flagged = view.check?.state !== undefined && view.check.state !== "fine";
  const status = done ? (
    <span className="tag ok">Saved</span>
  ) : flagged || doubt ? (
    <span className="tag w">Needs review</span>
  ) : (
    <span className="tag w">Needs a check</span>
  );

  return (
    <>
      {back}
      <div className={`rev ${reveal ? "reveal" : ""}`}>
        <Paper view={view} />
        <div className="fields">
          <div className="rh" style={nth(0)}>
            <h1>{view.vendor ?? (done ? "Receipt" : "Is this right?")}</h1>
            {status}
          </div>
          {!done ? (
            <p className="lead" style={nth(0)}>
              Check what we read, choose a project, then save.
            </p>
          ) : null}
          <ReadFields view={view} />
          <div style={nth(5)}>
            <CheckBox check={view.check} documentId={view.document_id} />
          </div>

          {done && view.is_owner ? (
            view.locked ? (
              <p className="nt o">{view.locked}</p>
            ) : (
              <button className="lk" style={{ marginTop: 10 }} onClick={() => setAsking("reopen")}>
                Change details
              </button>
            )
          ) : null}
          {asking === "reopen" ? (
            <Dialog title="Change this receipt?" onClose={() => setAsking(null)}>
              <p>It leaves your totals until you save it again. Every change is kept in the history.</p>
              {reopen.isError ? <p className="err">{messageOf(reopen.error)}</p> : null}
              <div className="ft">
                <button
                  className="btn p"
                  disabled={reopen.isPending}
                  onClick={() =>
                    view.receipt_id &&
                    view.version !== null &&
                    reopen.mutate(
                      { receiptId: view.receipt_id, version: view.version },
                      { onSuccess: () => setAsking(null) },
                    )
                  }
                >
                  Change it
                </button>
                <button className="btn" onClick={() => setAsking(null)}>
                  Cancel
                </button>
              </div>
            </Dialog>
          ) : null}
          {asking === "not-a-receipt" ? (
            <Dialog title="Not a receipt?" onClose={() => setAsking(null)}>
              <p>This file is set aside and not counted. Nothing is deleted, and its bank payment is free again.</p>
              {action.isError ? <p className="err">{messageOf(action.error)}</p> : null}
              <div className="ft">
                <button
                  className="btn p"
                  disabled={action.isPending}
                  onClick={() =>
                    action.mutate(
                      { documentId: view.document_id, action: "reject" },
                      {
                        onSuccess: () => {
                          say("Set aside");
                          router.push("/receipts");
                        },
                      },
                    )
                  }
                >
                  Set it aside
                </button>
                <button className="btn" onClick={() => setAsking(null)}>
                  Cancel
                </button>
              </div>
            </Dialog>
          ) : null}
          {view.failure && !done ? (
            <p className="nt">Reading it again didn’t work: {view.failure} The first reading is kept.</p>
          ) : null}
          {!view.is_owner ? (
            <p className="nt o" style={nth(5)}>
              {done ? "Saved." : "An owner will check and save it."}
            </p>
          ) : (
            <>
              <div style={nth(5)}>
                {doubt ? (
                  <div className="nt warn" role="note">
                    <b className="nt-title">
                      <Icon name="alert" size={16} />
                      Check the {doubt.fields.includes("total") ? "total" : "highlighted fields"}
                    </b>
                    <p>
                      {doubt.fields.includes("total") ? (
                        <>
                          We aren’t sure of the total. We read {rs(doubt.read)}
                          {doubt.suggested && doubt.suggested.amount_minor !== doubt.read?.amount_minor
                            ? `, but the items add up to ${rs(doubt.suggested)}`
                            : ""}
                          .{doubt.bank ? ` Your bank paid ${rs(doubt.bank)}.` : ""}
                        </>
                      ) : null}
                      {doubt.fields.includes("issued_on") ? <> We aren’t sure of the date: {longDay(doubt.on)}.</> : null}
                      {doubt.fields.includes("currency") ? <> We aren’t sure of the currency: {doubt.currency}.</> : null}
                    </p>
                    {doubt.suggested && doubt.suggested.amount_minor !== doubt.read?.amount_minor ? (
                      <button className="btn p" disabled={fix.isPending} onClick={() => fixTotal(doubt.suggested)}>
                        Use {rs(doubt.suggested)}
                      </button>
                    ) : null}
                    {doubt.bank &&
                    doubt.bank.currency === doubt.read?.currency &&
                    doubt.bank.amount_minor !== doubt.read?.amount_minor &&
                    doubt.bank.amount_minor !== doubt.suggested?.amount_minor ? (
                      <button className="btn" disabled={fix.isPending} onClick={() => fixTotal(doubt.bank)}>
                        Use {rs(doubt.bank)}
                      </button>
                    ) : null}
                    {fix.isError ? <p className="err" style={{ marginTop: 10 }}>{messageOf(fix.error)}</p> : null}
                  </div>
                ) : (
                  paymentNote
                )}
              </div>

              <section className="assign" style={nth(5)}>
                <h2>Which project is it for?</h2>
                <p className="g">
                  {view.shares_reason && !done ? `${view.shares_reason} ` : ""}Choose more than one to share the cost.
                </p>
                {projects.isPending ? <div className="sk" style={{ height: 36, marginTop: 12 }} /> : null}
                {projects.isError ? <Failed error={projects.error} retry={() => projects.refetch()} /> : null}
                {projects.data && active.length === 0 ? (
                  <p className="nt">
                    There are no projects yet. <Link className="lk" href="/projects">Add a project</Link>
                  </p>
                ) : null}
                <div className="ch">
                  {active.map((project) => {
                    const on = chosen.includes(project.id);
                    return (
                      <button
                        key={project.id}
                        aria-pressed={on}
                        className={on ? "on" : ""}
                        onClick={() => toggle(project.id)}
                      >
                        <i className="dot" style={projectColor(project.color_slot)} />
                        {project.name}
                        {on ? <Icon name="check" size={16} /> : null}
                      </button>
                    );
                  })}
                </div>
                {ordered.length === 1 && view.booked ? (
                  <p className="g">
                    All <span className="n">{rs(view.booked)}</span> goes to{" "}
                    {active.find((item) => item.id === ordered[0])?.name}.
                  </p>
                ) : null}
                {ordered.length > 1 ? (
                  <div className="split">
                    {ordered.map((id, index) => {
                      const project = active.find((item) => item.id === id)!;
                      return (
                        <div className="sh" key={id}>
                          <i className="dot" style={projectColor(project.color_slot)} />
                          <span className="name">{project.name}</span>
                          {own ? (
                            <>
                              <input
                                type="text"
                                inputMode="decimal"
                                aria-label={`${project.name} percent`}
                                value={typed[id] ?? ""}
                                onChange={(event) => setTyped({ ...typed, [id]: event.target.value })}
                              />
                              <span className="g">%</span>
                            </>
                          ) : (
                            <span className="n amt">
                              {amounts[index] ? rs(amounts[index]) : `${percentText(shares[index] ?? 0)}%`}
                              <small className="g">{percentText(shares[index] ?? 0)}%</small>
                            </span>
                          )}
                        </div>
                      );
                    })}
                    <div className={`left ${!own || sum === WHOLE ? "ok" : "w"}`}>
                      {!own ? (
                        <>
                          <span>Split equally</span>
                          <button className="lk" onClick={startOwn}>
                            Change shares
                          </button>
                        </>
                      ) : sum === WHOLE ? (
                        <span>Adds up to 100%</span>
                      ) : leftBp > 0 ? (
                        <span>
                          {percentText(leftBp)}% left to assign
                          {shareOf(view.booked, leftBp) ? <span className="n">, {rs(shareOf(view.booked, leftBp))}</span> : null}
                        </span>
                      ) : (
                        <span>{percentText(-leftBp)}% too much. The shares must add up to 100%.</span>
                      )}
                    </div>
                  </div>
                ) : null}
              </section>

              <div className="save" style={nth(6)}>
                {!done ? (
                  <label className="ck">
                    <input type="checkbox" checked={nextTime} onChange={(event) => setNextTime(event.target.checked)} />
                    Next time, use the same project for {view.vendor ?? "this vendor"}
                  </label>
                ) : null}
                <div className="go">
                  <button className="btn p" disabled={Boolean(blocked) || save.isPending} onClick={onSave}>
                    {save.isPending ? "Saving…" : done ? "Save changes" : "Save receipt"}
                  </button>
                  {blocked ? <p className="g">{blocked}</p> : null}
                </div>
                {save.isError ? <p className="err" style={{ marginTop: 10 }}>{messageOf(save.error)}</p> : null}
              </div>
              {!done ? (
                <div className="ft" style={{ marginTop: 22 }}>
                  {view.can_read_again ? (
                    <button
                      className="btn"
                      disabled={action.isPending}
                      onClick={() => action.mutate({ documentId: view.document_id, action: "read-again" })}
                    >
                      Read again
                    </button>
                  ) : null}
                  <button className="btn" disabled={action.isPending} onClick={() => setAsking("not-a-receipt")}>
                    Not a receipt
                  </button>
                </div>
              ) : null}
              {view.can_read_again ? (
                <p className="g" style={{ fontSize: 14 }}>
                  Read again asks the stronger AI model once more. You can do it once, before changing anything.
                </p>
              ) : null}
              {action.isError ? <p className="err" style={{ marginTop: 10 }}>{messageOf(action.error)}</p> : null}
            </>
          )}
          <div className="payback" style={nth(6)}>
            <PaybackButton view={view} />
          </div>
        </div>
      </div>
    </>
  );
}
