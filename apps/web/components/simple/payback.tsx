"use client";

import Link from "next/link";
import { useState, type FormEvent } from "react";
import { messageOf } from "@/lib/api/errors";
import { useProjects } from "@/lib/queries";
import {
  useAddSampleClaims, useAskPayback, usePaybackAction, usePaybacks,
  type BankRow, type Payback, type ReceiptView,
} from "@/lib/simple";
import { day, Dialog, Failed, Head, Loading, projectColor, rs, useSay } from "./kit";
import { byProject } from "./order";

const STATE: Record<Payback["state"], [string, string]> = {
  asked: ["w", "Waiting for an owner"],
  approved: ["", "Approved, to pay back"],
  declined: ["b", "Declined"],
  paid_back: ["ok", "Paid back"],
};

/** On a receipt: "I paid with my own money", or where that request stands. */
export function PaybackButton({ view }: { view: ReceiptView }) {
  const ask = useAskPayback();
  const say = useSay();
  if (view.payback) {
    const [tone, words] = STATE[view.payback];
    return (
      <p className="g" style={{ marginTop: 10 }}>
        <Link className="lk" href="/reimbursements">Reimbursement</Link>{" "}
        <span className={`tag ${tone}`}>{words}</span>
      </p>
    );
  }
  if (view.state !== "check" && view.state !== "duplicate") return null;
  return (
    <p style={{ marginTop: 10 }}>
      <button
        className="lk"
        disabled={ask.isPending}
        onClick={() =>
          ask.mutate(view.document_id, {
            onSuccess: () => say("Sent. An owner approves it, then it counts."),
          })
        }
      >
        I paid with my own money
      </button>
      {ask.isError ? <span className="err"> {messageOf(ask.error)}</span> : null}
    </p>
  );
}

export function ReimbursementsScreen() {
  const list = usePaybacks();
  const addSampleClaims = useAddSampleClaims();
  const [approving, setApproving] = useState<Payback | null>(null);
  const [declining, setDeclining] = useState<Payback | null>(null);
  const [paying, setPaying] = useState<Payback | null>(null);
  if (list.isPending)
    return (
      <>
        <Head title="Reimbursements" />
        <Loading />
      </>
    );
  if (list.isError)
    return (
      <>
        <Head title="Reimbursements" />
        <Failed error={list.error} retry={() => list.refetch()} />
      </>
    );
  const { paybacks, can_decide, transfers } = list.data;
  return (
    <>
      <Head
        title="Reimbursements"
        lead={can_decide
          ? "Receipts people paid with their own money. They count once, when you approve them."
          : "Your receipts paid with your own money. An owner approves them."}
        action={list.data.can_add_sample_claims ? (
          <button className="btn" disabled={addSampleClaims.isPending} onClick={() => addSampleClaims.mutate()}>
            {addSampleClaims.isPending ? "Adding sample claims…" : "Add sample claims"}
          </button>
        ) : null}
      />
      {addSampleClaims.isError ? <p className="err" role="alert">{messageOf(addSampleClaims.error)}</p> : null}
      {paybacks.length === 0 ? (
        <p className="g">
          No requests yet. Open a <Link className="lk" href="/receipts">receipt</Link> and choose
          {" "}“I paid with my own money” to request a reimbursement.
        </p>
      ) : null}
      {paybacks.map((item) => {
        const [tone, words] = STATE[item.state];
        return (
          <div className="row wr" key={item.id}>
            <div className="t">
              <Link href={`/receipts/${item.document_id}`}>
                {item.vendor ?? "Receipt"}
              </Link>
              <small>
                {can_decide ? `${item.person}, ` : ""}
                {item.on ? day(item.on) : "date not read"}
                {item.state === "declined" && item.reason ? `. Reason: ${item.reason}` : ""}
                {item.transfer ? `. Bank transfer: ${item.transfer}` : ""}
                {item.decided_by && item.state !== "asked" ? `. Decided by ${item.decided_by}` : ""}
              </small>
            </div>
            <span className={`tag ${tone}`}>{words}</span>
            <div className="a n">{item.amount ? rs(item.amount) : ""}</div>
            {can_decide && item.state === "asked" ? (
              <div className="bt" style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
                <button className="btn" onClick={() => setApproving(item)}>
                  Approve
                </button>
                <button className="btn" onClick={() => setDeclining(item)}>
                  Decline
                </button>
              </div>
            ) : null}
            {can_decide && item.state === "approved" ? (
              <div className="bt" style={{ display: "flex", gap: 8 }}>
                <button className="btn" onClick={() => setPaying(item)}>
                  Mark as paid back
                </button>
              </div>
            ) : null}
          </div>
        );
      })}
      {approving ? <Approve item={approving} onClose={() => setApproving(null)} /> : null}
      {declining ? <Decline item={declining} onClose={() => setDeclining(null)} /> : null}
      {paying ? <PaidBack item={paying} transfers={transfers} onClose={() => setPaying(null)} /> : null}
    </>
  );
}

function Approve({ item, onClose }: { item: Payback; onClose: () => void }) {
  const projects = useProjects();
  const act = usePaybackAction();
  const say = useSay();
  const active = (projects.data?.items ?? []).filter((project) => !project.archived_at).sort(byProject);
  return (
    <Dialog title={`Approve ${item.person}’s ${item.vendor ?? "receipt"}`} onClose={onClose}>
      <p className="g">It is saved as paid in cash and counts from now. Which project is it for?</p>
      {projects.isError ? <Failed error={projects.error} retry={() => projects.refetch()} /> : null}
      <div className="ch">
        {active.map((project) => (
          <button
            key={project.id}
            disabled={act.isPending}
            onClick={() =>
              act.mutate(
                { kind: "approve", paybackId: item.id, projectId: project.id },
                {
                  onSuccess: () => {
                    say(`Approved for ${project.name}`);
                    onClose();
                  },
                },
              )
            }
          >
            <i className="dot" style={projectColor(project.color_slot)} />
            {project.name}
          </button>
        ))}
      </div>
      {act.isError ? <p className="err">{messageOf(act.error)}</p> : null}
      <div className="ft">
        <button className="btn" onClick={onClose}>
          Cancel
        </button>
      </div>
    </Dialog>
  );
}

function Decline({ item, onClose }: { item: Payback; onClose: () => void }) {
  const act = usePaybackAction();
  const say = useSay();
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const reason = String(new FormData(event.currentTarget).get("reason") ?? "").trim();
    act.mutate(
      { kind: "decline", paybackId: item.id, reason },
      {
        onSuccess: () => {
          say("Declined");
          onClose();
        },
      },
    );
  }
  return (
    <Dialog title={`Decline ${item.person}’s ${item.vendor ?? "receipt"}`} onClose={onClose}>
      <form onSubmit={submit}>
        <label className="fld">
          Reason <span className="g">({item.person} sees it)</span>
          <input type="text" name="reason" required maxLength={300} placeholder="Not a work expense" />
        </label>
        {act.isError ? <p className="err">{messageOf(act.error)}</p> : null}
        <div className="ft">
          <button className="btn p" disabled={act.isPending}>
            Decline
          </button>
          <button type="button" className="btn" onClick={onClose}>
            Cancel
          </button>
        </div>
      </form>
    </Dialog>
  );
}

function PaidBack({ item, transfers, onClose }: { item: Payback; transfers: BankRow[]; onClose: () => void }) {
  const act = usePaybackAction();
  const say = useSay();
  const done = (chargeId: string | null) =>
    act.mutate(
      { kind: "paid", paybackId: item.id, chargeId },
      {
        onSuccess: () => {
          say(`${item.person} is paid back`);
          onClose();
        },
      },
    );
  const same = transfers.filter((row) => item.amount && row.amount.amount_minor === item.amount.amount_minor);
  const shown = same.length ? same : transfers;
  return (
    <Dialog title={`Pay back ${item.person}, ${item.amount ? rs(item.amount) : ""}`} onClose={onClose}>
      <p className="g">
        Which bank payment paid {item.person} back? It won’t count as a second cost.
        {same.length ? " These have the same amount." : ""}
      </p>
      {shown.map((row) => (
        <div className="row" key={row.charge_id}>
          <div className="t">
            {row.name}
            <small>{day(row.on)}</small>
          </div>
          <div className="a n">{rs(row.amount)}</div>
          <button className="btn" disabled={act.isPending} onClick={() => done(row.charge_id)}>
            This one
          </button>
        </div>
      ))}
      {act.isError ? <p className="err">{messageOf(act.error)}</p> : null}
      <div className="ft">
        <button className="btn" disabled={act.isPending} onClick={() => done(null)}>
          Paid another way
        </button>
        <button className="btn" onClick={onClose}>
          Cancel
        </button>
      </div>
    </Dialog>
  );
}
