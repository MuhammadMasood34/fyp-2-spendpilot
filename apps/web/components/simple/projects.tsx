"use client";

import Link from "next/link";
import { useState, type FormEvent } from "react";
import type { components } from "@/lib/api/schema";
import { messageOf } from "@/lib/api/errors";
import { parseMoney } from "@/lib/money";
import { useOrganization } from "@/lib/organization";
import { useCreateClient, useCreateProject } from "@/lib/queries";
import { useBill, useDownloadBill, useProjectCost, useProjectCosts, useRefresh } from "@/lib/simple";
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
        <div className="cards">
          {costs.data.projects.map((project) => {
            const budget = left(project);
            return (
              <Link className="card" key={project.project_id} href={`/projects/${project.project_id}`}>
                <span style={{ display: "flex", gap: 10, alignItems: "center" }}>
                  <i className="dot" style={projectColor(project.color_slot)} />
                  {project.name}
                </span>
                <div className="big n">{rs(project.spent)}</div>
                <small className="g" style={budget?.over ? { color: "var(--bad)" } : undefined}>
                  {budget ? (budget.over ? `${rs(budget.gap)} over budget` : `${rs(budget.gap)} left`) : "No budget"}
                </small>
                {budget ? (
                  <div className="bar" style={{ ...projectColor(project.color_slot), marginTop: 14 }}>
                    <i style={{ width: budget.width }} />
                  </div>
                ) : null}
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
        <label style={{ display: "grid", gap: 6 }}>
          Name
          <input type="text" name="name" required maxLength={120} placeholder="Harbor Clinics" />
        </label>
        <label style={{ display: "grid", gap: 6 }}>
          Client <span className="g">(leave empty for your own office costs)</span>
          <input type="text" name="client" maxLength={120} placeholder="Harbor Health" />
        </label>
        <label style={{ display: "grid", gap: 6 }}>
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
  const back = (
    <Link className="lk" href="/projects">
      All projects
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
        <>
          <div className="bar" style={projectColor(project.color_slot)}>
            <i style={{ width: budget.width }} />
          </div>
          <p className="g" style={{ marginTop: 8 }}>
            {budget.over ? (
              <>
                <span style={{ color: "var(--bad)" }}>{rs(budget.gap)} over</span> the {rs(project.budget)} budget
              </>
            ) : (
              `${rs(budget.gap)} left of the ${rs(project.budget)} budget`
            )}
          </p>
        </>
      ) : null}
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
            {shown.lines.length === 0 ? <p className="g">No receipts this month.</p> : null}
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
          <div style={{ display: "flex", alignItems: "center", gap: 10, margin: "14px 4px" }}>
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
          <div style={{ display: "flex", justifyContent: "space-between", fontWeight: 600, fontSize: 19, padding: "0 4px" }}>
            <span>Total</span>
            <span className="n">{rs(shown.total)}</span>
          </div>
          <div className="ft">
            <button className="btn p" onClick={() => void copyText(billText(shown), say, "Bill copied")}>
              Copy bill
            </button>
            <button
              className="btn"
              onClick={() =>
                download(projectId, fee).then(
                  () => say("Bill downloaded"),
                  (error: unknown) => say(messageOf(error)),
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
