"use client";

import Link from "next/link";
import { useRef, useState } from "react";
import { ImportDialog } from "./statement-dialog";
import type { components } from "@/lib/api/schema";
import { messageOf } from "@/lib/api/errors";
import { useProjects } from "@/lib/queries";
import { type PaymentFlag, useBankCheck, useDecideFlag, useNoReceipt, useUseBank } from "@/lib/simple";
import { day, Dialog, Failed, Head, Loading, plural, projectColor, rs, useSay } from "./kit";
import { byProject } from "./order";
import { ACCEPT_FILES, useSendFiles } from "./shell";

type BankRow = components["schemas"]["BankRow"];

export function BankScreen({ start = "miss" }: { start?: "miss" | "has" | "check" }) {
  const check = useBankCheck();
  const [tab, setTab] = useState<"miss" | "has" | "check">(start);
  const [upload, setUpload] = useState(false);
  const [none, setNone] = useState<BankRow | null>(null);
  const useBank = useUseBank();
  const say = useSay();
  const send = useSendFiles();
  const input = useRef<HTMLInputElement>(null);

  const action = (
    <button className="btn" onClick={() => setUpload(true)}>
      Upload statement
    </button>
  );
  const dialog = <ImportDialog open={upload} onClose={() => setUpload(false)} />;

  if (check.isPending)
    return (
      <>
        <Head title="Bank check" action={action} />
        <Loading />
        {dialog}
      </>
    );
  if (check.isError)
    return (
      <>
        <Head title="Bank check" />
        <Failed error={check.error} retry={() => check.refetch()} />
      </>
    );

  const { missing, has, found, has_statement, flags } = check.data;
  const open = flags.filter((flag) => flag.state === "open").length;
  if (!has_statement)
    return (
      <>
        <Head title="Bank check" lead="Compare your bank statement with your receipts." action={action} />
        <div className="nt">
          No bank statement yet. Download it from your bank as a CSV file, then upload it here. We show which
          payments have no receipt.
          <div>
            <button className="btn p" onClick={() => setUpload(true)}>
              Upload statement
            </button>
          </div>
        </div>
        {dialog}
      </>
    );

  const total = has.length + missing.length;
  const moveAll = async () => {
    let moved = 0;
    for (const row of found) {
      if (!row.receipt_id) continue;
      try {
        await useBank.mutateAsync({ receiptId: row.receipt_id, chargeId: row.charge_id });
        moved += 1;
      } catch (error) {
        say(`${row.name}: ${messageOf(error)}`);
        return;
      }
    }
    say(`${plural(moved, "receipt")} now use the bank amount`);
  };

  return (
    <>
      <Head
        title="Bank check"
        lead={`${has.length} of ${total} bank payments have a receipt.`}
        action={action}
      />
      <div className="bar" style={{ ["--c" as string]: "var(--ok)", marginBottom: 26 }}>
        <i style={{ width: `${total ? (has.length / total) * 100 : 100}%` }} />
      </div>

      {found.length ? (
        <div className="nt" style={{ marginBottom: 22 }}>
          {plural(found.length, "receipt")} you saved before the statement {found.length === 1 ? "is" : "are"}{" "}
          now on it: {found.map((row) => `${row.name} ${rs(row.amount)}`).join(", ")}.
          <div>
            <button className="btn p" disabled={useBank.isPending} onClick={() => void moveAll()}>
              {useBank.isPending ? "Saving…" : "Use bank amounts"}
            </button>
          </div>
        </div>
      ) : null}

      <div className="seg" role="tablist">
        <button role="tab" aria-selected={tab === "miss"} className={tab === "miss" ? "on" : ""} onClick={() => setTab("miss")}>
          No receipt ({missing.length})
        </button>
        <button role="tab" aria-selected={tab === "has"} className={tab === "has" ? "on" : ""} onClick={() => setTab("has")}>
          Has a receipt ({has.length})
        </button>
        <button role="tab" aria-selected={tab === "check"} className={tab === "check" ? "on" : ""} onClick={() => setTab("check")}>
          Needs checking ({open})
        </button>
      </div>

      {tab === "check" ? (
        flags.length ? (
          <>
            <p className="g" style={{ margin: "6px 0 12px" }}>
              These payments look different from what your company usually pays. Have a look, then decide.
            </p>
            {flags.map((flag) => (
              <FlagRow key={flag.id} flag={flag} />
            ))}
          </>
        ) : (
          <p className="fine">No payment needs checking.</p>
        )
      ) : tab === "miss" ? (
        missing.length ? (
          <>
            <p className="g" style={{ margin: "6px 0 12px" }}>
              Your bank paid these, but nobody added a receipt. They are not in your total yet.
            </p>
            {missing.map((row) => (
              <div className="row wr" key={row.charge_id}>
                <div className="t">
                  {row.name}
                  <small>
                    {day(row.on)}, {row.kind}
                  </small>
                </div>
                <div className="a n">{rs(row.amount)}</div>
                <div className="bt" style={{ display: "flex", gap: 8 }}>
                  <button className="btn p" disabled={!!send.waiting} onClick={() => input.current?.click()}>
                    {send.waiting ? "Sending…" : "Add receipt"}
                  </button>
                  <button className="btn" onClick={() => setNone(row)}>
                    I don’t have it
                  </button>
                </div>
              </div>
            ))}
          </>
        ) : (
          <p className="fine">Every bank payment has a receipt.</p>
        )
      ) : has.length ? (
        has.map((row) => <HasRow key={row.charge_id} row={row} />)
      ) : (
        <p className="g">No bank payment has a receipt yet.</p>
      )}

      <input
        ref={input}
        type="file"
        accept={ACCEPT_FILES}
        hidden
        onChange={(event) => {
          send.start(event.target.files);
          event.target.value = "";
        }}
      />
      {send.failed && !send.waiting ? (
        <p className="err" style={{ marginTop: 10 }}>
          {send.failed.name}: {send.failed.message}
        </p>
      ) : null}
      {none ? <NoReceipt row={none} onClose={() => setNone(null)} /> : null}
      {dialog}
    </>
  );
}

function FlagRow({ flag }: { flag: PaymentFlag }) {
  const decide = useDecideFlag();
  const say = useSay();
  const choose = (decision: "fine" | "not_ours") =>
    decide.mutate(
      { flagId: flag.id, decision },
      {
        onSuccess: () =>
          say(decision === "fine" ? `${flag.name}: marked as fine` : `${flag.name}: marked as not ours`),
      },
    );
  return (
    <div className="row wr">
      <div className="t">
        {flag.name}
        <small>
          {day(flag.on)}. {flag.words}
        </small>
        {flag.state === "not_ours" ? (
          <small>
            {flag.decided_by ?? "Someone"} said this is not ours. Contact your bank about it. It stays off client
            bills.
          </small>
        ) : null}
      </div>
      {flag.state === "not_ours" ? <span className="tag w">Not ours</span> : null}
      <div className="a n">{rs(flag.amount)}</div>
      {flag.state === "open" ? (
        <div className="bt" style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
          <button className="btn" disabled={decide.isPending} onClick={() => choose("fine")}>
            This is fine
          </button>
          <button className="btn" disabled={decide.isPending} onClick={() => choose("not_ours")}>
            Not ours
          </button>
        </div>
      ) : null}
      {decide.isError ? <p className="err">{messageOf(decide.error)}</p> : null}
    </div>
  );
}

function HasRow({ row }: { row: BankRow }) {
  const body = (
    <>
      <div className="t">
        {row.name}
        <small>
          {day(row.on)}, {row.kind}
        </small>
      </div>
      {row.state === "check" ? <span className="tag w">To check</span> : null}
      <div className="a n">{rs(row.amount)}</div>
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

function NoReceipt({ row, onClose }: { row: BankRow; onClose: () => void }) {
  const projects = useProjects();
  const save = useNoReceipt();
  const say = useSay();
  const active = (projects.data?.items ?? []).filter((project) => !project.archived_at).sort(byProject);
  return (
    <Dialog title={`${row.name}, ${rs(row.amount)}`} onClose={onClose}>
      <p className="g">We’ll count it and mark it “no receipt”. Which project is it for?</p>
      {projects.isPending ? <div className="sk" style={{ height: 44, marginTop: 10 }} /> : null}
      {projects.isError ? <Failed error={projects.error} retry={() => projects.refetch()} /> : null}
      {projects.data && active.length === 0 ? (
        <p className="nt">
          There are no projects yet. <Link className="lk" href="/projects">Add a project</Link>
        </p>
      ) : null}
      <div className="ch">
        {active.map((project) => (
          <button
            key={project.id}
            disabled={save.isPending}
            onClick={() =>
              save.mutate(
                { chargeId: row.charge_id, projectId: project.id },
                {
                  onSuccess: () => {
                    say(`Counted for ${project.name}, with no receipt`);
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
      {save.isError ? <p className="err">{messageOf(save.error)}</p> : null}
      <div className="ft">
        <button className="btn" onClick={onClose}>
          Cancel
        </button>
      </div>
    </Dialog>
  );
}
