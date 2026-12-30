"use client";

import Link from "next/link";
import { useMemo, useState, type FormEvent } from "react";
import { ApiError, messageOf } from "@/lib/api/errors";
import {
  useAct,
  useApproval,
  useApprovalFile,
  useApprovals,
  useDepartments,
  useLinkChoices,
  useSendRequest,
  type Departments,
  type RequestIn,
  type RequestRow,
  type RequestView,
  type Target,
} from "@/lib/approvals";
import { CURRENCIES, parseMoney, type Currency } from "@/lib/money";
import { useMe } from "@/lib/queries";
import { useOrganization } from "@/lib/organization";
import { day, Dialog, Failed, Head, Loading, rs, useSay } from "./kit";

const KIND: Record<RequestRow["kind"], string> = { payment: "Payment", document: "Document", other: "Other" };
const TONE: Record<RequestRow["state"], string> = { waiting: "w", approved: "ok", rejected: "b" };

/** "27 Dec, 14:05", in this browser's time. */
const when = (iso: string) => {
  const moment = new Date(iso);
  const time = moment.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  return `${day(iso.slice(0, 10))}, ${time}`;
};

// The list

export function ApprovalsScreen() {
  const list = useApprovals(true);
  const [tab, setTab] = useState<"waiting" | "sent">("waiting");
  const [writing, setWriting] = useState(false);
  const head = (
    <Head
      title="Approvals"
      lead="Requests that need a yes or no, passed between people and departments."
      action={
        <button className="btn p" onClick={() => setWriting(true)}>
          New request
        </button>
      }
    />
  );
  const body = list.isPending ? (
    <Loading />
  ) : list.isError ? (
    <Failed error={list.error} retry={() => list.refetch()} />
  ) : (
    <>
      <div className="seg" role="tablist">
        <button role="tab" aria-selected={tab === "waiting"} className={tab === "waiting" ? "on" : ""} onClick={() => setTab("waiting")}>
          Waiting for me{list.data.waiting.length ? ` (${list.data.waiting.length})` : ""}
        </button>
        <button role="tab" aria-selected={tab === "sent"} className={tab === "sent" ? "on" : ""} onClick={() => setTab("sent")}>
          Sent by me
        </button>
      </div>
      <Rows rows={tab === "waiting" ? list.data.waiting : list.data.sent} tab={tab} />
    </>
  );
  return (
    <>
      {head}
      {body}
      {writing ? <NewRequest onClose={() => setWriting(false)} onSent={() => setTab("sent")} /> : null}
    </>
  );
}

function Rows({ rows, tab }: { rows: RequestRow[]; tab: "waiting" | "sent" }) {
  if (rows.length === 0)
    return (
      <p className="g" style={{ padding: "18px 4px" }}>
        {tab === "waiting"
          ? "Nothing is waiting for you or your department."
          : "You haven’t sent a request yet. Use New request to ask for an approval."}
      </p>
    );
  return (
    <div>
      {rows.map((row) => (
        <Link className="row" key={row.id} href={`/approvals/${row.id}`} style={{ color: "inherit", textDecoration: "none" }}>
          <div className="t">
            {row.title}
            <small>
              {KIND[row.kind]}
              {tab === "waiting" ? `, from ${row.sent_by}` : ""}, {day(row.sent_at.slice(0, 10))}
            </small>
          </div>
          <span className={`tag ${TONE[row.state]}`}>{row.where}</span>
          <div className="a n">{row.amount ? rs(row.amount) : ""}</div>
        </Link>
      ))}
    </div>
  );
}

// Choosing a person or a department

type Choice = { key: string; label: string; target: Target; hint: string };

function choicesOf(departments: Departments, myId: string | undefined, skip: string[]): Choice[] {
  const units: Choice[] = departments.departments.map((item) => ({
    key: `d:${item.id}`,
    label: item.name,
    target: { to_department_id: item.id },
    hint: item.people.length ? `Department: ${item.people.join(", ")}` : "Department, nobody in it yet",
  }));
  const people: Choice[] = departments.people
    .filter((person) => person.user_id !== myId && !skip.includes(person.user_id))
    .map((person) => {
      const isHead = departments.departments.some((unit) => unit.head_user_id === person.user_id);
      return {
        key: `p:${person.user_id}`,
        label: isHead
          ? `${person.name} (Head of ${person.department})`
          : person.department ? `${person.name} (${person.department})` : person.name,
        target: { to_user_id: person.user_id },
        hint: "Person",
      };
    });
  return [...units, ...people];
}

/** One searchable list with teammates and departments. */
function SendTo({
  label,
  chosen,
  onChoose,
  skip = [],
  optional = false,
}: {
  label: string;
  chosen: Choice | null;
  onChoose: (choice: Choice | null) => void;
  skip?: string[];
  optional?: boolean;
}) {
  const departments = useDepartments();
  const me = useMe();
  const [search, setSearch] = useState("");
  const all = useMemo(
    () => (departments.data ? choicesOf(departments.data, me.data?.id, skip) : []),
    [departments.data, me.data?.id, skip],
  );
  const words = search.toLowerCase().split(/\s+/).filter(Boolean);
  const shown = all.filter((item) => {
    const text = `${item.label} ${item.hint}`.toLowerCase();
    return words.every((word) => text.includes(word));
  });
  return (
    <fieldset style={{ border: 0, padding: 0, margin: "12px 0 0" }}>
      <legend style={{ marginBottom: 6 }}>
        {label} {optional ? <span className="g">(optional)</span> : null}
      </legend>
      {departments.isPending ? <Loading /> : null}
      {departments.isError ? <Failed error={departments.error} retry={() => departments.refetch()} /> : null}
      {departments.data ? (
        <>
          <input
            type="text"
            aria-label={`${label}: search a person or department`}
            placeholder="Search a person or department"
            value={search}
            onChange={(event) => setSearch(event.target.value)}
          />
          <div className="ch" role="listbox" aria-label={label} style={{ maxHeight: 190, overflowY: "auto" }}>
            {shown.map((item) => (
              <button
                type="button"
                role="option"
                aria-selected={chosen?.key === item.key}
                key={item.key}
                className={chosen?.key === item.key ? "on" : ""}
                title={item.hint}
                onClick={() => onChoose(chosen?.key === item.key && optional ? null : item)}
              >
                {item.label}
                {item.key.startsWith("d:") ? <span className="g"> · department</span> : null}
              </button>
            ))}
            {shown.length === 0 ? <span className="g">Nobody matches. Try another name.</span> : null}
          </div>
        </>
      ) : null}
    </fieldset>
  );
}

// New request

function NewRequest({ onClose, onSent }: { onClose: () => void; onSent: () => void }) {
  const organization = useOrganization();
  const sendRequest = useSendRequest();
  const say = useSay();
  const [kind, setKind] = useState<RequestIn["kind"]>("payment");
  const [currency, setCurrency] = useState<Currency>(organization.base_currency as Currency);
  const [to, setTo] = useState<Choice | null>(null);
  const [linking, setLinking] = useState(false);
  const [link, setLink] = useState("");
  const [problem, setProblem] = useState<string | null>(null);
  const links = useLinkChoices(linking);

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setProblem(null);
    const form = new FormData(event.currentTarget);
    const title = String(form.get("title") ?? "").trim();
    const note = String(form.get("note") ?? "").trim();
    const file = form.get("file");
    if (!to) return setProblem("Choose who to send it to.");
    let amount: RequestIn["amount"] = null;
    if (kind === "payment") {
      const parsed = parseMoney(String(form.get("amount") ?? ""), currency);
      if (!parsed || parsed.amount_minor <= 0) return setProblem("Enter the amount, for example 18,500.");
      amount = parsed;
    }
    const [linkKind, linkId] = link.split(":");
    const body: RequestIn = {
      title,
      kind,
      amount,
      note: note || null,
      document_id: linkKind === "receipt" ? linkId : null,
      statement_id: linkKind === "invoice" ? linkId : null,
      ...to.target,
    };
    sendRequest.mutate(
      { body, file: file instanceof File && file.size > 0 ? file : null },
      {
        onSuccess: (made) => {
          say(`Sent. ${made.where}.`);
          onSent();
          onClose();
        },
      },
    );
  }

  return (
    <Dialog title="New request" onClose={() => !sendRequest.isPending && onClose()}>
      <form onSubmit={submit} style={{ display: "grid", gap: 12 }}>
        <label style={{ display: "grid", gap: 6 }}>
          Title
          <input type="text" name="title" required maxLength={200} placeholder="Diesel for delivery van" />
        </label>
        <div>
          <span id="kind">Type</span>
          <div className="ch" role="radiogroup" aria-labelledby="kind">
            {(Object.keys(KIND) as RequestIn["kind"][]).map((item) => (
              <button
                type="button"
                role="radio"
                aria-checked={kind === item}
                key={item}
                className={kind === item ? "on" : ""}
                onClick={() => setKind(item)}
              >
                {KIND[item]}
              </button>
            ))}
          </div>
        </div>
        {kind === "payment" ? (
          <div style={{ display: "grid", gridTemplateColumns: "minmax(0, 1fr) 140px", gap: 8 }}>
            <label style={{ display: "grid", gap: 6 }}>
              Amount
              <input type="text" name="amount" inputMode="decimal" required placeholder="18,500" />
            </label>
            <label style={{ display: "grid", gap: 6 }}>
              Currency
              <select value={currency} onChange={(event) => setCurrency(event.target.value as Currency)}>
                {(Object.keys(CURRENCIES) as Currency[]).map((code) => (
                  <option key={code} value={code}>
                    {code}
                  </option>
                ))}
              </select>
            </label>
          </div>
        ) : null}
        <SendTo label="Send to" chosen={to} onChoose={setTo} />
        <label style={{ display: "grid", gap: 6 }}>
          <span>
            Note <span className="g">(optional)</span>
          </span>
          <textarea name="note" rows={3} maxLength={2000} placeholder="What it is for" />
        </label>
        <label style={{ display: "grid", gap: 6 }}>
          <span>
            File <span className="g">(optional, a PDF or photo)</span>
          </span>
          <input type="file" name="file" accept=".pdf,image/jpeg,image/png,image/webp" />
        </label>
        {linking ? (
          <label style={{ display: "grid", gap: 6 }}>
            Receipt or invoice it is about
            {links.isPending ? <Loading /> : null}
            {links.isError ? <Failed error={links.error} retry={() => links.refetch()} /> : null}
            {links.data ? (
              <select value={link} onChange={(event) => setLink(event.target.value)}>
                <option value="">None</option>
                {[...links.data.receipts, ...links.data.invoices].map((item) => (
                  <option key={item.id} value={`${item.kind}:${item.id}`}>
                    {item.label}
                  </option>
                ))}
              </select>
            ) : null}
            <small className="g">
              {link.startsWith("invoice:")
                ? "The request shows the invoice reference."
                : "Reviewers can open the linked receipt file from the request."}
            </small>
          </label>
        ) : (
          <button type="button" className="lk" style={{ justifySelf: "start" }} onClick={() => setLinking(true)}>
            Link a receipt or invoice
          </button>
        )}
        {problem ? <p className="err">{problem}</p> : null}
        {sendRequest.isError ? <p className="err">{messageOf(sendRequest.error)}</p> : null}
        <div className="ft">
          <button className="btn p" disabled={sendRequest.isPending}>
            {sendRequest.isPending ? "Sending…" : "Send"}
          </button>
          <button type="button" className="btn" disabled={sendRequest.isPending} onClick={onClose}>
            Cancel
          </button>
        </div>
      </form>
    </Dialog>
  );
}

// One request

export function ApprovalScreen({ requestId }: { requestId: string }) {
  const found = useApproval(requestId);
  const back = (
    <p style={{ marginBottom: 8 }}>
      <Link className="lk" href="/approvals">
        ← Approvals
      </Link>
    </p>
  );
  if (found.isPending)
    return (
      <>
        {back}
        <Loading />
      </>
    );
  if (found.isError) {
    const hidden = found.error instanceof ApiError && found.error.status === 404;
    return (
      <>
        {back}
        {hidden ? (
          <>
            <Head title="You can’t see this request" />
            <p className="g">
              Only the person who sent it, the people and departments it was sent to, and the owner can see a request.
            </p>
          </>
        ) : (
          <Failed error={found.error} retry={() => found.refetch()} />
        )}
      </>
    );
  }
  return (
    <>
      {back}
      <Request view={found.data} />
    </>
  );
}

function Request({ view }: { view: RequestView }) {
  const openFile = useApprovalFile();
  const [fileProblem, setFileProblem] = useState<string | null>(null);
  const [doing, setDoing] = useState<"approve" | "forward" | "reject" | null>(null);
  function showFile(receipt = false) {
    setFileProblem(null);
    const tab = window.open("", "_blank");
    if (tab) tab.opener = null;
    openFile(view.id, receipt).then(
      (file) => {
        if (tab) tab.location.href = file.url;
        else window.location.href = file.url;
      },
      (error: unknown) => {
        tab?.close();
        setFileProblem(messageOf(error));
      },
    );
  }
  return (
    <>
      <Head title={view.title} lead={<span className={`tag ${TONE[view.state]}`}>{view.where}</span>} />
      <div className="card" style={{ padding: "6px 18px" }}>
        <div className="f">
          <span className="g">Type</span>
          <span>{KIND[view.kind]}</span>
        </div>
        {view.amount ? (
          <div className="f">
            <span className="g">Amount</span>
            <b className="n">{rs(view.amount)}</b>
          </div>
        ) : null}
        <div className="f">
          <span className="g">From</span>
          <span>
            {view.sent_by}, {when(view.sent_at)}
          </span>
        </div>
        {view.note ? (
          <div className="f">
            <span className="g">Note</span>
            <span style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>{view.note}</span>
          </div>
        ) : null}
        {view.file_name ? (
          <div className="f">
            <span className="g">File</span>
            <span>
              <button className="lk" onClick={() => showFile()}>
                {view.file_name}
              </button>
            </span>
          </div>
        ) : null}
        {view.link ? (
          <div className="f">
            <span className="g">About</span>
            <span>
              {view.link.receipt_access === "review" ? (
                <Link className="lk" href={`/receipts/${view.link.id}`}>
                  {view.link.label}
                </Link>
              ) : view.link.receipt_access === "file" ? (
                <button className="lk" onClick={() => showFile(true)}>
                  {view.link.label}
                </button>
              ) : (
                view.link.label
              )}
            </span>
          </div>
        ) : null}
        {fileProblem ? <p className="err" role="alert">{fileProblem}</p> : null}
        {view.state === "rejected" && view.reason ? (
          <div className="f">
            <span className="g">Reason</span>
            <span style={{ whiteSpace: "pre-wrap" }}>{view.reason}</span>
          </div>
        ) : null}
      </div>

      {view.can_act ? (
        <div style={{ display: "flex", gap: 8, flexWrap: "wrap", marginTop: 18 }}>
          {view.can_approve ? (
            <button className="btn p" onClick={() => setDoing("approve")}>
              Approve
            </button>
          ) : null}
          <button className="btn" onClick={() => setDoing("forward")}>
            Send to someone else
          </button>
          <button className="btn" onClick={() => setDoing("reject")}>
            Reject
          </button>
        </div>
      ) : view.state === "waiting" ? (
        <p className="g" style={{ marginTop: 18 }}>
          {view.where}. You’ll see here when it moves.
        </p>
      ) : (
        <p className="g" style={{ marginTop: 18 }}>
          This request is finished and can’t be changed.
        </p>
      )}

      <section>
        <h2>Timeline</h2>
        {view.steps.map((step, index) => (
          <div className="row" key={index}>
            <div className="t">
              {step.words}
              {step.note ? <small style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>“{step.note}”</small> : null}
            </div>
            <span className="g">{when(step.at)}</span>
          </div>
        ))}
      </section>

      {doing === "approve" ? <Approve view={view} onClose={() => setDoing(null)} /> : null}
      {doing === "forward" ? <Forward view={view} onClose={() => setDoing(null)} /> : null}
      {doing === "reject" ? <Reject view={view} onClose={() => setDoing(null)} /> : null}
    </>
  );
}

function Approve({ view, onClose }: { view: RequestView; onClose: () => void }) {
  const act = useAct(view.id);
  const say = useSay();
  const [next, setNext] = useState<Choice | null>(null);
  // The sender can't be chosen for another layer: nobody approves their own request.
  const skip = useMemo(() => [view.sent_by_id], [view.sent_by_id]);
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const note = String(new FormData(event.currentTarget).get("note") ?? "").trim();
    act.mutate(
      { kind: "approve", version: view.version, note, next: next?.target ?? null },
      {
        onSuccess: () => {
          say(next ? `Approved and sent to ${next.label}` : "Approved. The request is finished.");
          onClose();
        },
      },
    );
  }
  return (
    <Dialog title={`Approve “${view.title}”`} onClose={() => !act.isPending && onClose()}>
      <form onSubmit={submit}>
        <p className="g">
          Choose someone for another approval, or no one to finish it as approved.
        </p>
        <SendTo label="Then send to" chosen={next} onChoose={setNext} skip={skip} optional />
        <label style={{ display: "grid", gap: 6, marginTop: 12 }}>
          <span>
            Note <span className="g">(optional)</span>
          </span>
          <textarea name="note" rows={2} maxLength={2000} />
        </label>
        {act.isError ? <p className="err">{messageOf(act.error)}</p> : null}
        <div className="ft">
          <button className="btn p" disabled={act.isPending}>
            {next ? `Approve and send to ${next.label}` : "Approve and finish"}
          </button>
          <button type="button" className="btn" onClick={onClose}>
            Cancel
          </button>
        </div>
      </form>
    </Dialog>
  );
}

function Forward({ view, onClose }: { view: RequestView; onClose: () => void }) {
  const act = useAct(view.id);
  const say = useSay();
  const [to, setTo] = useState<Choice | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const skip = useMemo(() => [view.sent_by_id], [view.sent_by_id]);
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const note = String(new FormData(event.currentTarget).get("note") ?? "").trim();
    if (!to) return setProblem("Choose who to send it to.");
    act.mutate(
      { kind: "forward", version: view.version, note, to: to.target },
      {
        onSuccess: () => {
          say(`Sent to ${to.label}`);
          onClose();
        },
      },
    );
  }
  return (
    <Dialog title={`Send “${view.title}” to someone else`} onClose={() => !act.isPending && onClose()}>
      <form onSubmit={submit}>
        <SendTo label="Send to" chosen={to} onChoose={setTo} skip={skip} />
        <label style={{ display: "grid", gap: 6, marginTop: 12 }}>
          Note <span className="g">(why it goes to them)</span>
          <textarea name="note" rows={2} required maxLength={2000} />
        </label>
        {problem ? <p className="err">{problem}</p> : null}
        {act.isError ? <p className="err">{messageOf(act.error)}</p> : null}
        <div className="ft">
          <button className="btn p" disabled={act.isPending}>
            Send
          </button>
          <button type="button" className="btn" onClick={onClose}>
            Cancel
          </button>
        </div>
      </form>
    </Dialog>
  );
}

function Reject({ view, onClose }: { view: RequestView; onClose: () => void }) {
  const act = useAct(view.id);
  const say = useSay();
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const reason = String(new FormData(event.currentTarget).get("reason") ?? "").trim();
    act.mutate(
      { kind: "reject", version: view.version, reason },
      {
        onSuccess: () => {
          say("Rejected. The request is finished.");
          onClose();
        },
      },
    );
  }
  return (
    <Dialog title={`Reject “${view.title}”`} onClose={() => !act.isPending && onClose()}>
      <form onSubmit={submit}>
        <label style={{ display: "grid", gap: 6 }}>
          Reason <span className="g">(the sender sees it)</span>
          <textarea name="reason" rows={3} required maxLength={2000} placeholder="Over the monthly limit" />
        </label>
        {act.isError ? <p className="err">{messageOf(act.error)}</p> : null}
        <div className="ft">
          <button className="btn p" disabled={act.isPending}>
            Reject
          </button>
          <button type="button" className="btn" onClick={onClose}>
            Cancel
          </button>
        </div>
      </form>
    </Dialog>
  );
}
