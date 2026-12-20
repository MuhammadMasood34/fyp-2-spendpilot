"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { messageOf } from "@/lib/api/errors";
import { useProjects } from "@/lib/queries";
import {
  useChoosePayment,
  useLinkInvoice,
  usePayment,
  usePayments,
  useReceiptFile,
  useRefresh,
  useRemovePayment,
  type BankLine,
  type PaymentRow,
} from "@/lib/simple";
import { useUploads } from "@/lib/uploads";
import { Dialog, Failed, Head, Loading, day, longDay, projectColor, rs, useSay } from "./kit";
import { CheckBox } from "./check";
import { byProject } from "./order";
import { ACCEPT_FILES } from "./shell";

/** What each result says, in plain words. The class colors the tag. */
export const RESULT: Record<PaymentRow["state"], [string, string]> = {
  arrived: ["ok", "Money arrived"],
  waiting: ["", "Waiting for bank statement"],
  not_in_bank: ["b", "Not in your bank"],
  already_used: ["b", "Already used"],
  choose: ["w", "Choose the payment"],
  reading: ["", "Reading"],
  failed: ["b", "Couldn’t read"],
  unread: ["w", "Couldn’t read the amount"],
};

const who = (row: PaymentRow) => row.sender ?? row.file_name;

export function PaymentsScreen() {
  const payments = usePayments();
  return (
    <>
      <Head
        title="Client payments"
        lead="When a client sends a payment screenshot, check that the money really arrived in your bank."
        action={<AddProof />}
      />
      {payments.isPending ? <Loading label="Loading client payments" /> : null}
      {payments.isError ? <Failed error={payments.error} retry={() => payments.refetch()} /> : null}
      {payments.data ? (
        <>
          {!payments.data.has_statement ? (
            <p className="nt">
              Upload a bank statement in <Link className="lk" href="/bank">Bank check</Link> first. Only your bank
              can show that money arrived.
            </p>
          ) : null}
          {payments.data.rows.length === 0 ? (
            <p className="fine" style={{ background: "var(--soft)", color: "var(--ink2)" }}>
              No payment proofs yet. Add the screenshot or PDF a client sent you.
            </p>
          ) : (
            <section>
              {payments.data.rows.map((row) => (
                <PaymentLine key={row.document_id} row={row} />
              ))}
            </section>
          )}
        </>
      ) : null}
    </>
  );
}

export function PaymentLine({ row }: { row: PaymentRow }) {
  const [tone, words] = RESULT[row.state];
  return (
    <Link className="row" href={`/payments/${row.document_id}`}>
      {row.state === "reading" ? <span className="spin" /> : null}
      <div className="t">
        {who(row)}
        <small>{[day(row.paid_on), row.project].filter(Boolean).join(", ")}</small>
      </div>
      <span className={`tag ${tone}`}>{words}</span>
      <div className="a n">{rs(row.amount)}</div>
    </Link>
  );
}

/** "Add payment proof": choose the file, then the project. */
function AddProof() {
  const input = useRef<HTMLInputElement>(null);
  const [file, setFile] = useState<File | null>(null);
  return (
    <>
      <button className="btn p" onClick={() => input.current?.click()}>
        Add payment proof
      </button>
      <input
        ref={input}
        type="file"
        accept={ACCEPT_FILES}
        hidden
        onChange={(event) => {
          setFile(event.target.files?.[0] ?? null);
          event.target.value = "";
        }}
      />
      {file ? <ChooseProject file={file} onClose={() => setFile(null)} /> : null}
    </>
  );
}

function ChooseProject({ file, onClose }: { file: File; onClose: () => void }) {
  const projects = useProjects();
  const { uploads, add } = useUploads();
  const router = useRouter();
  const refresh = useRefresh();
  const [from, setFrom] = useState<number | null>(null);
  const active = (projects.data?.items ?? []).filter((project) => !project.archived_at).sort(byProject);
  const mine = from === null ? undefined : uploads.find((item) => item.id > from);

  useEffect(() => {
    if (!mine || !["added", "already", "failed"].includes(mine.state)) return;
    if (mine.state === "failed") return;
    void refresh();
    if (mine.document) router.push(`/payments/${mine.document.id}${mine.state === "already" ? "?again=1" : ""}`);
  }, [mine, refresh, router]);

  return (
    <Dialog title="Which project is this payment for?" onClose={onClose}>
      <p className="g">{file.name}</p>
      {projects.isPending ? <div className="sk" style={{ height: 44, marginTop: 10 }} /> : null}
      {projects.isError ? <Failed error={projects.error} retry={() => projects.refetch()} /> : null}
      <div className="ch">
        {active.map((project) => (
          <button
            key={project.id}
            disabled={from !== null}
            onClick={() => {
              setFrom(uploads.reduce((last, item) => Math.max(last, item.id), 0));
              add([file], project.id, "payment");
            }}
          >
            <i className="dot" style={projectColor(project.color_slot)} />
            {project.name}
          </button>
        ))}
      </div>
      {mine && mine.state !== "failed" ? (
        <p style={{ display: "flex", gap: 10, alignItems: "center", marginTop: 12 }}>
          <span className="spin" /> Sending…
        </p>
      ) : null}
      {mine?.state === "failed" ? <p className="err">{mine.message}</p> : null}
      <div className="ft">
        <button className="btn" onClick={onClose}>
          Cancel
        </button>
      </div>
    </Dialog>
  );
}

const back = (
  <Link className="lk" href="/payments" style={{ display: "inline-block", marginBottom: 14 }}>
    All client payments
  </Link>
);

export function PaymentScreen({ documentId, again }: { documentId: string; again: boolean }) {
  const payment = usePayment(documentId);
  if (payment.isPending) return <Loading label="Loading the payment" />;
  if (payment.isError) {
    return (
      <>
        {back}
        <Failed error={payment.error} retry={() => payment.refetch()} />
      </>
    );
  }
  return <Payment row={payment.data} again={again} />;
}

function Proof({ row }: { row: PaymentRow }) {
  const file = useReceiptFile(row.document_id, row.state !== "reading");
  const pages = file.data?.pages ?? [];
  if (!pages.length) return <div className="paper" style={{ minHeight: 260 }} aria-hidden />;
  return (
    <div style={{ display: "grid", gap: 14 }}>
      {pages.map((src, index) => (
        <div className="shot" key={index}>
          {/* eslint-disable-next-line @next/next/no-img-element -- a private link that expires */}
          <img src={src} alt={`Payment proof ${row.file_name}`} />
        </div>
      ))}
    </div>
  );
}

function explain(row: PaymentRow, again: boolean): string {
  const amount = rs(row.amount);
  switch (row.state) {
    case "arrived":
      return `Your bank shows this money arriving. Only the bank row counts, not the picture.`;
    case "waiting":
      return `Your bank statement doesn’t reach ${longDay(row.paid_on)} plus 3 days yet. Upload a newer statement in Bank check, and we’ll look again.`;
    case "not_in_bank":
      return `Your statement covers these days, and no money-in row is ${amount} within 3 days of ${longDay(row.paid_on)}. Don’t count it yet. Ask the client for their bank’s confirmation, or check the amount on the proof.`;
    case "already_used":
      if (again) return "This same file was added before. It can count only once.";
      return row.used === "reference"
        ? `Transaction ID ${row.reference ?? ""} was already used for another payment. Ask the client which payment this is.`
        : "The bank row that fits was already used for another payment. Ask the client which payment this is.";
    case "choose":
      return row.choices.some((choice) => choice.expected)
        ? `This proof is in ${row.amount?.currency ?? "another currency"}. These money-in rows are within 5% of that day’s rate. Pick the right one, or none.`
        : "More than one bank row could be this payment. Pick the right one.";
    case "unread":
      return "We couldn’t read the amount, date or currency on this proof. Add a clearer copy.";
    case "failed":
      return row.failure ?? "We couldn’t read this file.";
    default:
      return "Reading the proof…";
  }
}

function BankBox({ line, label }: { line: BankLine; label: string }) {
  return (
    <div className="nt o">
      <p className="g" style={{ fontSize: 14 }}>
        {label}
      </p>
      <div className="f">
        <span className="g">Date</span>
        <b>{longDay(line.on)}</b>
      </div>
      <div className="f">
        <span className="g">Bank text</span>
        <b>{line.description}</b>
      </div>
      <div className="f">
        <span className="g">Amount</span>
        <b className="n">{rs(line.amount)}</b>
      </div>
    </div>
  );
}

function Payment({ row, again }: { row: PaymentRow; again: boolean }) {
  const choose = useChoosePayment();
  const remove = useRemovePayment();
  const router = useRouter();
  const say = useSay();
  const state = again ? "already_used" : row.state;
  const [tone, words] = RESULT[state];
  return (
    <>
      {back}
      <div className="rev">
        <Proof row={row} />
        <div>
          <h1 style={{ fontSize: 28 }}>
            <span className={`tag ${tone}`} style={{ fontSize: 28 }}>
              {words}
            </span>
          </h1>
          <p className="lead">{explain({ ...row, state }, again)}</p>
          {!again ? <CheckBox check={row.check} documentId={row.document_id} /> : null}
          {row.state === "reading" ? (
            <p style={{ display: "flex", gap: 12, alignItems: "center", marginTop: 18 }}>
              <span className="spin" /> Finding the amount, date and transaction ID.
            </p>
          ) : (
            <div style={{ marginTop: 14 }}>
              <div className="f">
                <span className="g">From</span>
                <b>{row.sender ?? "Not shown"}</b>
              </div>
              <div className="f">
                <span className="g">To</span>
                <b>{row.receiver ?? "Not shown"}</b>
              </div>
              <div className="f">
                <span className="g">Date</span>
                <b>{longDay(row.paid_on) || "Not shown"}</b>
              </div>
              <div className="f">
                <span className="g">Amount</span>
                <b className="n">{rs(row.amount) || "Not shown"}</b>
              </div>
              <div className="f">
                <span className="g">ID</span>
                <b>{row.reference ?? "Not shown"}</b>
              </div>
              <div className="f">
                <span className="g">Project</span>
                <b>{row.project}</b>
              </div>
            </div>
          )}
          {row.bank && state === "arrived" ? <BankBox line={row.bank} label="On your bank statement" /> : null}
          {state === "choose" ? (
            <div style={{ marginTop: 16 }}>
              {row.choices.map((choice) => (
                <div className="row" key={choice.charge_id}>
                  <div className="t">
                    {choice.description}
                    <small>
                      {day(choice.on)}
                      {choice.expected ? `, expected about ${rs(choice.expected)}` : ""}
                    </small>
                  </div>
                  <div className="a n">{rs(choice.amount)}</div>
                  <button
                    className="btn"
                    disabled={choose.isPending}
                    onClick={() =>
                      choose.mutate(
                        { documentId: row.document_id, chargeId: choice.charge_id },
                        { onSuccess: () => say("Saved. This payment counts as arrived.") },
                      )
                    }
                  >
                    This one
                  </button>
                </div>
              ))}
              {choose.isError ? <p className="err">{messageOf(choose.error)}</p> : null}
            </div>
          ) : null}
          {!again && state !== "reading" && state !== "failed" ? <ForInvoice row={row} /> : null}
          {!again && state !== "arrived" && state !== "reading" ? (
            <div className="ft">
              <button
                className="btn"
                disabled={remove.isPending}
                onClick={() =>
                  remove.mutate(row.document_id, {
                    onSuccess: () => {
                      say("Set aside. It won’t count.");
                      router.push("/payments");
                    },
                  })
                }
              >
                Set this proof aside
              </button>
            </div>
          ) : null}
          {remove.isError ? <p className="err">{messageOf(remove.error)}</p> : null}
        </div>
      </div>
    </>
  );
}

function ForInvoice({ row }: { row: PaymentRow }) {
  const link = useLinkInvoice();
  const say = useSay();
  const suggested = row.invoices.find((item) => item.suggested && item.id !== row.invoice_id);
  if (!row.invoice_id && row.invoices.length === 0) return null;
  const save = (invoiceId: string | null) =>
    link.mutate(
      { documentId: row.document_id, invoiceId },
      { onSuccess: (saved) => say(saved.invoice_label ? `Linked to ${saved.invoice_label}` : "No invoice linked") },
    );
  return (
    <div style={{ marginTop: 18 }}>
      <div className="f">
        <span className="g">Invoice</span>
        <select
          aria-label="Invoice this payment is for"
          value={row.invoice_id ?? ""}
          disabled={link.isPending}
          onChange={(event) => save(event.target.value || null)}
        >
          <option value="">None</option>
          {row.invoices.map((item) => (
            <option key={item.id} value={item.id}>
              {item.label}, {rs(item.left)} left
            </option>
          ))}
        </select>
      </div>
      {suggested ? (
        <p className="nt" style={{ marginTop: 10 }}>
          This payment is exactly what is left on {suggested.label}.{" "}
          <button className="lk" disabled={link.isPending} onClick={() => save(suggested.id)}>
            Link it
          </button>
        </p>
      ) : null}
      <p className="g" style={{ marginTop: 8 }}>
        An invoice counts as paid only when the money is in your bank statement.
      </p>
      {link.isError ? <p className="err">{messageOf(link.error)}</p> : null}
    </div>
  );
}
