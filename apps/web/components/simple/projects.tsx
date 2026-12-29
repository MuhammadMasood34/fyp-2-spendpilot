"use client";

import Link from "next/link";
import { useState, type FormEvent } from "react";
import type { components } from "@/lib/api/schema";
import { messageOf } from "@/lib/api/errors";
import { parseMoney } from "@/lib/money";
import { useOrganization } from "@/lib/organization";
import { useCreateClient, useCreateProject, useEditProject } from "@/lib/queries";
import {
  type Invoice,
  useBill,
  useCancelInvoice,
  useCreateInvoice,
  useDownloadBill,
  useDownloadInvoice,
  useProjectCost,
  useProjectCosts,
  useProjectMoney,
  useRefresh,
} from "@/lib/simple";
import { copyText, day, Dialog, Failed, Head, Loading, monthName, projectColor, rs, useSay } from "./kit";

type ProjectCost = components["schemas"]["ProjectCost"];
type BillOut = components["schemas"]["BillOut"];

const NOTE: Record<string, string> = {
  no_receipt: ", no receipt",
  waiting: ", not on the statement yet",
  cash: ", paid in cash",
};

function left(project: ProjectCost) {
  if (!project.budget) return null;
  const spent = project.spent.amount_minor;
  const budget = project.budget.amount_minor;
  const over = spent > budget;
  const gap = { amount_minor: Math.abs(budget - spent), currency: project.budget.currency };
  return { over, gap, width: `${Math.min(100, budget ? (spent / budget) * 100 : 0)}%` };
}

export function ProjectsScreen() {
  const costs = useProjectCosts();
  const [adding, setAdding] = useState(false);
  const action = (
    <button className="btn" onClick={() => setAdding(true)}>
      New project
    </button>
  );
  return (
    <>
      <Head
        title="Projects"
        lead={costs.data ? `What each project has cost in ${monthName(costs.data.month)}.` : "What each project has cost this month."}
        action={action}
      />
      {costs.isPending ? (
        <Loading />
      ) : costs.isError ? (
        <Failed error={costs.error} retry={() => costs.refetch()} />
      ) : costs.data.projects.length === 0 ? (
        <div className="nt">
          No projects yet. Add one for each client job, and one for your own office costs.
          <div>
            <button className="btn p" onClick={() => setAdding(true)}>
              New project
            </button>
          </div>
        </div>
      ) : (
        <div className="gl">
          <div className="gl-head" aria-hidden>
            <span>Project</span>
            <span className="r">Spent in {monthName(costs.data.month)}</span>
            <span>Budget</span>
            <span className="r">Share</span>
          </div>
          {costs.data.projects.map((project) => {
            const budget = left(project);
            const all = costs.data.projects.reduce((sum, item) => sum + item.spent.amount_minor, 0);
            const share = all ? Math.round((project.spent.amount_minor / all) * 100) : 0;
            return (
              <Link className="gl-row" key={project.project_id} href={`/projects/${project.project_id}`}>
                <span className="nm">
                  <i className="dot" style={projectColor(project.color_slot)} />
                  <span>{project.name}</span>
                </span>
                <span className="r n strong">{rs(project.spent)}</span>
                <span className="bud">
                  <small className={budget?.over ? "tag b" : project.budget_state === "close" ? "tag w" : "g"}>
                    {budget ? (budget.over ? `Over by ${rs(budget.gap)}` : `${rs(budget.gap)} left`) : "No budget"}
                  </small>
                  {budget ? (
                    <span className="bar" style={projectColor(project.color_slot)}>
                      <i style={{ width: budget.width }} />
                    </span>
                  ) : null}
                </span>
                <span className="r n g">{share}%</span>
              </Link>
            );
          })}
        </div>
      )}
      {adding ? <NewProject onClose={() => setAdding(false)} /> : null}
    </>
  );
}

function NewProject({ onClose }: { onClose: () => void }) {
  const { base_currency: currency } = useOrganization();
  const create = useCreateProject();
  const client = useCreateClient();
  const refresh = useRefresh();
  const say = useSay();
  const [problem, setProblem] = useState("");

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setProblem("");
    const form = new FormData(event.currentTarget);
    const name = String(form.get("name")).trim();
    const clientName = String(form.get("client")).trim();
    const budget = parseMoney(String(form.get("budget")), currency);
    if (budget === undefined) return setProblem("Write the budget as a number, such as 150000.");
    try {
      const client_id = clientName ? (await client.mutateAsync({ name: clientName, default_markup_bp: 0 })).id : null;
      await create.mutateAsync({ name, client_id, budget, billing: "billable" });
      await refresh();
      say(`${name} added`);
      onClose();
    } catch (error) {
      setProblem(messageOf(error));
    }
  }

  return (
    <Dialog title="New project" onClose={onClose}>
      <form onSubmit={(event) => void submit(event)} style={{ display: "grid", gap: 12, marginTop: 12 }}>
        <label className="fld">
          Name
          <input type="text" name="name" required maxLength={120} placeholder="Harbor Clinics" />
        </label>
        <label className="fld">
          Client <span className="g">(leave empty for your own office costs)</span>
          <input type="text" name="client" maxLength={120} placeholder="Harbor Health" />
        </label>
        <label className="fld">
          Monthly budget <span className="g">({currency}, optional)</span>
          <input type="text" name="budget" inputMode="decimal" placeholder="150000" />
        </label>
        {problem ? <p className="err">{problem}</p> : null}
        <div className="ft">
          <button className="btn p" type="submit" disabled={create.isPending || client.isPending}>
            {create.isPending || client.isPending ? "Adding…" : "Add project"}
          </button>
          <button className="btn" type="button" onClick={onClose}>
            Cancel
          </button>
        </div>
      </form>
    </Dialog>
  );
}

export function ProjectScreen({ projectId }: { projectId: string }) {
  const cost = useProjectCost(projectId);
  const [billing, setBilling] = useState(false);
  const [budgeting, setBudgeting] = useState(false);
  const back = (
    <Link className="back" href="/projects">
      <span aria-hidden>←</span> All projects
    </Link>
  );
  if (cost.isPending)
    return (
      <>
        {back}
        <Loading />
      </>
    );
  if (cost.isError)
    return (
      <>
        {back}
        <Failed error={cost.error} retry={() => cost.refetch()} />
      </>
    );
  const { project, lines, month } = cost.data;
  const budget = left(project);
  return (
    <>
      {back}
      <Head
        title={project.name}
        lead={`${rs(project.spent)} spent in ${monthName(month)}.`}
        action={
          project.client_name ? (
            <button className="btn p" onClick={() => setBilling(true)}>
              Make client bill
            </button>
          ) : null
        }
      />
      {budget && project.budget ? (
        <div className="budget">
          <div className="budget-hd">
            <span>
              <b className="n">{rs(project.spent)}</b> <span className="g">of the {rs(project.budget)} budget</span>
            </span>
            {project.budget_state === "over" ? (
              <span className="tag b">Over by {rs(budget.gap)}</span>
            ) : project.budget_state === "close" ? (
              <span className="tag w">Close to budget, {rs(budget.gap)} left</span>
            ) : (
              <span className="tag ok">{rs(budget.gap)} left</span>
            )}
          </div>
          <div className="bar" style={projectColor(project.color_slot)}>
            <i style={{ width: budget.width }} />
          </div>
          <button className="lk" onClick={() => setBudgeting(true)}>
            Change budget
          </button>
        </div>
      ) : (
        <p className="g">
          No purchase budget.{" "}
          <button className="lk" onClick={() => setBudgeting(true)}>
            Set a budget
          </button>
        </p>
      )}
      {project.client_name ? <ProjectMoney projectId={projectId} /> : null}
      <section>
        <h2>Receipts</h2>
        {lines.length === 0 ? (
          <p className="g">No receipts yet.</p>
        ) : (
          lines.map((line, index) => {
            const body = (
              <>
                <div className="t">
                  {line.vendor}
                  <small>
                    {day(line.on)}, {line.kind}
                    {line.note ? NOTE[line.note] ?? "" : ""}
                  </small>
                </div>
                <div className="a n">{rs(line.amount)}</div>
              </>
            );
            return line.document_id ? (
              <Link className="row" key={index} href={`/receipts/${line.document_id}`}>
                {body}
              </Link>
            ) : (
              <div className="row" key={index}>
                {body}
              </div>
            );
          })
        )}
      </section>
      {billing ? <Bill projectId={projectId} onClose={() => setBilling(false)} /> : null}
      {budgeting ? <ChangeBudget project={project} onClose={() => setBudgeting(false)} /> : null}
    </>
  );
}

function ChangeBudget({ project, onClose }: { project: ProjectCost; onClose: () => void }) {
  const edit = useEditProject();
  const refresh = useRefresh();
  const { base_currency: currency } = useOrganization();
  const say = useSay();
  const [problem, setProblem] = useState("");
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const typed = String(new FormData(event.currentTarget).get("budget") ?? "").trim();
    const budget = typed ? parseMoney(typed, currency) : null;
    if (budget === undefined) return setProblem("Write the budget as a number, such as 150000.");
    try {
      await edit.mutateAsync({ projectId: project.project_id, body: { version: project.version, budget } });
      await refresh();
      say(budget ? "Budget saved" : "Budget removed");
      onClose();
    } catch (error) {
      setProblem(messageOf(error));
    }
  }
  return (
    <Dialog title={`Budget for ${project.name}`} onClose={onClose}>
      <form onSubmit={(event) => void submit(event)}>
        <p className="g">
          What you plan to spend on purchases each month. We say “Close to budget” from 80%. Nothing is ever blocked.
        </p>
        <label className="fld" style={{ marginTop: 12 }}>
          Monthly budget <span className="g">({currency}, leave empty for none)</span>
          <input
            type="text"
            name="budget"
            inputMode="decimal"
            defaultValue={project.budget ? String(project.budget.amount_minor / 100) : ""}
            placeholder="150000"
          />
        </label>
        {problem ? <p className="err">{problem}</p> : null}
        <div className="ft">
          <button className="btn p" disabled={edit.isPending}>
            {edit.isPending ? "Saving…" : "Save"}
          </button>
          <button type="button" className="btn" onClick={onClose}>
            Cancel
          </button>
        </div>
      </form>
    </Dialog>
  );
}

const INVOICE_STATE: Record<Invoice["state"], [string, string]> = {
  unpaid: ["w", "Unpaid"],
  part_paid: ["w", "Part paid"],
  paid: ["ok", "Paid"],
  cancelled: ["", "Cancelled"],
};

function reminder(invoice: Invoice) {
  return [
    `Hello${invoice.client_name ? ` ${invoice.client_name}` : ""},`,
    "",
    `A friendly reminder that invoice ${invoice.label} for ${invoice.project} has ${rs(invoice.left)} left to pay.`,
    "If you have already sent it, thank you, and please ignore this message.",
  ].join("\n");
}

function ProjectMoney({ projectId }: { projectId: string }) {
  const money = useProjectMoney(projectId);
  const download = useDownloadInvoice();
  const cancel = useCancelInvoice();
  const [asking, setAsking] = useState<Invoice | null>(null);
  const say = useSay();
  if (money.isPending) return <div className="sk" style={{ height: 120, marginTop: 30 }} />;
  if (money.isError) return <Failed error={money.error} retry={() => money.refetch()} />;
  const { client_paid, spent, left_after_purchases, invoices } = money.data;
  return (
    <>
      <section>
        <h2>Money so far</h2>
        <dl className="facts wide">
          <div>
            <dt>Client paid</dt>
            <dd className="n">{rs(client_paid)}</dd>
          </div>
          <div>
            <dt>Spent</dt>
            <dd className="n">{rs(spent)}</dd>
          </div>
          <div className="tot">
            <dt>Left after purchases</dt>
            <dd>
              <span className="n" style={left_after_purchases.amount_minor < 0 ? { color: "var(--bad)" } : undefined}>
                {rs(left_after_purchases)}
              </span>
            </dd>
          </div>
        </dl>
        <p className="g" style={{ marginTop: 8 }}>
          Client paid counts only payments that arrived in your bank. Salaries are not included.
        </p>
      </section>
      <section>
        <h2>Invoices</h2>
        {invoices.length === 0 ? (
          <p className="g">No invoices yet. Use “Make client bill”, then “Create invoice”.</p>
        ) : (
          invoices.map((invoice) => {
            const [tone, words] = INVOICE_STATE[invoice.state];
            const open = invoice.state === "unpaid" || invoice.state === "part_paid";
            return (
              <div className="row wr" key={invoice.id}>
                <div className="t">
                  {invoice.label}
                  <small>
                    {monthName(invoice.month)}, made {day(invoice.issued_on)}
                    {invoice.state === "part_paid" ? `, ${rs(invoice.left)} left` : ""}
                  </small>
                </div>
                <span className={`tag ${tone}`}>{words}</span>
                <div className="a n">{rs(invoice.total)}</div>
                <div className="bt" style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
                  <button
                    className="btn"
                    onClick={() =>
                      download(invoice.id).then(
                        () => say(`${invoice.label} downloaded`),
                        (error: unknown) => say(messageOf(error), "error"),
                      )
                    }
                  >
                    PDF
                  </button>
                  {open ? (
                    <button className="btn" onClick={() => void copyText(reminder(invoice), say, "Reminder copied")}>
                      Copy reminder
                    </button>
                  ) : null}
                  {invoice.state !== "cancelled" && invoice.state !== "paid" ? (
                    <button className="btn" onClick={() => setAsking(invoice)}>
                      Cancel
                    </button>
                  ) : null}
                </div>
              </div>
            );
          })
        )}
      </section>
      {asking ? (
        <Dialog title={`Cancel ${asking.label}?`} onClose={() => setAsking(null)}>
          <p className="g">
            Its costs can go on a new invoice. It stays in the history as cancelled. Tell your client if you already sent
            it.
          </p>
          {cancel.isError ? <p className="err">{messageOf(cancel.error)}</p> : null}
          <div className="ft">
            <button
              className="btn p"
              disabled={cancel.isPending}
              onClick={() =>
                cancel.mutate(asking, {
                  onSuccess: () => {
                    say(`${asking.label} cancelled`);
                    setAsking(null);
                  },
                })
              }
            >
              Cancel invoice
            </button>
            <button className="btn" onClick={() => setAsking(null)}>
              Keep it
            </button>
          </div>
        </Dialog>
      ) : null}
    </>
  );
}

const FEES = [0, 5, 10, 15, 20];

function billText(bill: BillOut) {
  const lines = bill.lines.map((line) => `${line.vendor}, ${day(line.on)}: ${rs(line.amount)}`);
  return [
    `Bill for ${bill.project}${bill.client_name ? ` (${bill.client_name})` : ""}, ${monthName(bill.month)}`,
    "",
    ...lines,
    "",
    `Costs: ${rs(bill.subtotal)}`,
    `Our fee (${bill.fee_percent}%): ${rs(bill.fee)}`,
    `Total: ${rs(bill.total)}`,
  ].join("\n");
}

function Bill({ projectId, onClose }: { projectId: string; onClose: () => void }) {
  const [fee, setFee] = useState(10);
  const bill = useBill(projectId, fee, true);
  const download = useDownloadBill();
  const create = useCreateInvoice();
  const say = useSay();
  const shown = bill.data;
  return (
    <Dialog title={shown ? `Bill for ${shown.project}` : "Client bill"} onClose={onClose}>
      {bill.isPending && !shown ? <Loading /> : null}
      {bill.isError ? <Failed error={bill.error} retry={() => bill.refetch()} /> : null}
      {shown ? (
        <>
          <p className="g">
            {shown.client_name ? `${shown.client_name}, ` : ""}
            {monthName(shown.month)}
          </p>
          <div style={{ marginTop: 14 }}>
            {shown.lines.length === 0 ? (
              <p className="g">{shown.on_invoice ? "Everything this month is already on an invoice." : "No receipts this month."}</p>
            ) : null}
            {shown.lines.length && shown.on_invoice ? (
              <p className="g">{shown.on_invoice === 1 ? "1 cost is" : `${shown.on_invoice} costs are`} already on an invoice.</p>
            ) : null}
            {shown.lines.map((line, index) => (
              <div className="row" key={index}>
                <div className="t">
                  {line.vendor}
                  <small>{day(line.on)}</small>
                </div>
                <span className="n">{rs(line.amount)}</span>
              </div>
            ))}
          </div>
          <div className="bill-fee">
            Add your fee
            <select
              aria-label="Your fee"
              value={fee}
              onChange={(event) => setFee(Number(event.target.value))}
              style={{ width: 96, marginLeft: "auto" }}
            >
              {FEES.map((value) => (
                <option key={value} value={value}>
                  {value}%
                </option>
              ))}
            </select>
            <span className="n" style={{ minWidth: 90, textAlign: "right" }}>
              {rs(shown.fee)}
            </span>
          </div>
          <div className="bill-total">
            <span>Total</span>
            <span className="n">{rs(shown.total)}</span>
          </div>
          {create.isError ? <p className="err">{messageOf(create.error)}</p> : null}
          <div className="ft">
            <button
              className="btn p"
              disabled={create.isPending || shown.lines.length === 0}
              onClick={() =>
                create.mutate(
                  { projectId, month: shown.month, feePercent: fee },
                  {
                    onSuccess: (made) => {
                      say(`${made.label} created. Download its PDF under Invoices.`);
                      onClose();
                    },
                  },
                )
              }
            >
              {create.isPending ? "Creating…" : "Create invoice"}
            </button>
            <button className="btn" onClick={() => void copyText(billText(shown), say, "Bill copied")}>
              Copy bill
            </button>
            <button
              className="btn"
              onClick={() =>
                download(projectId, fee).then(
                  () => say("Bill downloaded"),
                  (error: unknown) => say(messageOf(error), "error"),
                )
              }
            >
              Download spreadsheet
            </button>
            <button className="btn" onClick={onClose}>
              Close
            </button>
          </div>
        </>
      ) : null}
    </Dialog>
  );
}
