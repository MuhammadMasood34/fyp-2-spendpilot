"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { Button, LinkButton } from "@/components/ui/button";
import { cn } from "@/components/ui/cn";
import { Note } from "@/components/ui/note";
import { Loading, Message, PageHead, Skeleton } from "@/components/ui/states";
import { Table, Td, Th } from "@/components/ui/table";
import type { components } from "@/lib/api/schema";
import { hasCode, messageOf } from "@/lib/api/errors";
import { formatMoney, type Money } from "@/lib/money";
import { useOrganization } from "@/lib/organization";
import { useProjectSummary, useStatements } from "@/lib/splits";
import { formatShare } from "@/lib/split-words";
import { formatDay, formatMonth } from "@/lib/words";
import { ProjectDrawer } from "./project-drawer";
import { StatementDialog } from "./statement-dialog";

type Summary = components["schemas"]["ProjectSummary"];

export function ProjectPage({ projectId, month }: { projectId: string; month: string | null }) {
  const { role, name } = useOrganization();
  if (role !== "owner") {
    return (
      <>
        <PageHead title="Project" />
        <Message
          title="Only owners can see projects."
          detail={`You're a member of ${name}. If you need to see project budgets, ask an owner.`}
        />
      </>
    );
  }
  return <OwnerProject projectId={projectId} month={month} />;
}

function OwnerProject({ projectId, month }: { projectId: string; month: string | null }) {
  const summary = useProjectSummary(projectId, month);
  const back = (
    <Link href="/projects" className="mb-3.5 inline-flex min-h-8 items-center text-small text-accent">
      All projects
    </Link>
  );
  if (summary.isPending) {
    return (
      <>
        {back}
        <Loading label="Loading the project">
          <Skeleton className="mb-6 h-16 w-80" />
          <Skeleton className="h-32" />
        </Loading>
      </>
    );
  }
  if (summary.isError) {
    const gone = hasCode(summary.error, "not_found") || hasCode(summary.error, "invalid");
    return (
      <>
        {back}
        <Message
          alert
          title={gone ? "This project doesn't exist, or it isn't yours to see." : messageOf(summary.error)}
          action={
            !gone && (
              <Button busy={summary.isFetching} onClick={() => summary.refetch()}>
                Try again
              </Button>
            )
          }
        />
      </>
    );
  }
  return (
    <>
      {back}
      <Loaded summary={summary.data} />
    </>
  );
}

const money = (amount: Money) => formatMoney(amount, { trim: true });

function Loaded({ summary }: { summary: Summary }) {
  const router = useRouter();
  const [editing, setEditing] = useState(false);
  const [statement, setStatement] = useState<string | null>(null);
  const { project, spent, month } = summary;
  const fee = project.monthly_fee;
  const isClient = project.client_id !== null;
  const monthName = formatMonth(month);

  return (
    <>
      <PageHead
        title={project.name}
        detail={
          fee
            ? `${formatMoney(spent)} of costs in ${monthName}, against a ${money(fee)} monthly fee.`
            : isClient
              ? `${formatMoney(spent)} of costs in ${monthName}.`
              : `Shared costs that no client pays for: ${formatMoney(spent)} in ${monthName}.`
        }
        actions={
          <>
            {isClient && (
              <Button look="primary" onClick={() => setStatement("new")}>
                Client statement
              </Button>
            )}
            <Button onClick={() => setEditing(true)}>Edit project</Button>
          </>
        }
      />
      {summary.months.length > 1 && (
        <label className="mb-4 flex items-center gap-2 text-small">
          Month
          <select
            className="min-h-[34px] rounded-card border border-line-strong bg-sheet px-2 max-[760px]:min-h-10"
            value={month}
            onChange={(event) =>
              router.replace(`/projects/${project.id}?month=${event.target.value}`, { scroll: false })
            }
          >
            {[...new Set([month, ...summary.months])].sort().reverse().map((day) => (
              <option key={day} value={day}>
                {formatMonth(day)}
              </option>
            ))}
          </select>
        </label>
      )}
      <Facts summary={summary} />
      <h2 className="mt-8 mb-2 font-medium">Charges in {monthName}</h2>
      {summary.charges.length === 0 ? (
        <Message
          title="Nothing is split to this project this month."
          detail="Approve receipts in the Inbox, or split charges in Transactions."
        />
      ) : (
        <Table>
          <thead>
            <tr>
              <Th>Item</Th>
              <Th className="max-[760px]:hidden">Date</Th>
              <Th className="text-right">This project</Th>
              <Th className="text-right">Amount</Th>
            </tr>
          </thead>
          <tbody>
            {summary.charges.map((charge) => (
              <tr key={charge.charge_id} className="relative hover:bg-hover">
                <Td>
                  <Link
                    href={{ pathname: "/transactions", query: { charge: charge.charge_id } }}
                    className="after:absolute after:inset-0"
                  >
                    {charge.vendor_name ?? charge.description}
                  </Link>
                  <span className="block text-small text-ink-2">
                    {charge.paid_in_cash
                      ? "Paid in cash"
                      : charge.vendor_name
                        ? charge.description
                        : "No receipt"}
                    {charge.billing === "included" && ", included in the fee"}
                    {charge.billing === "internal" && ", internal"}
                    <span className="min-[761px]:hidden">, {formatDay(charge.posted_on)}</span>
                  </span>
                </Td>
                <Td className="whitespace-nowrap max-[760px]:hidden">{formatDay(charge.posted_on)}</Td>
                <Td className="text-right tabular-nums">{formatShare(charge.share_bp)}</Td>
                <Td className="text-right whitespace-nowrap tabular-nums">{formatMoney(charge.amount)}</Td>
              </tr>
            ))}
          </tbody>
        </Table>
      )}
      {isClient && <Statements projectId={project.id} open={setStatement} />}
      <ProjectDrawer projectId={editing ? project.id : null} onClose={() => setEditing(false)} />
      {statement && (
        <StatementDialog
          projectId={project.id}
          statementId={statement === "new" ? null : statement}
          period={month}
          onClose={() => setStatement(null)}
        />
      )}
    </>
  );
}

function Fact({ label, figure, detail, bad }: { label: string; figure: string; detail: string; bad?: boolean }) {
  return (
    <div>
      <div className="text-small text-ink-2">{label}</div>
      <div className="text-figure tabular-nums">{figure}</div>
      <div className={cn("text-small", bad ? "text-bad" : "text-ink-2")}>{detail}</div>
    </div>
  );
}

function Facts({ summary }: { summary: Summary }) {
  const { project, spent, forecast, month } = summary;
  const [working, setWorking] = useState(false);
  const budget = project.budget;
  const over = budget && spent.amount_minor > budget.amount_minor;
  const left = budget && { ...budget, amount_minor: Math.abs(budget.amount_minor - spent.amount_minor) };
  const forecastOver = budget && forecast && forecast.total.amount_minor > budget.amount_minor;
  const fee = project.monthly_fee;
  return (
    <>
      <div className="grid gap-6 min-[761px]:grid-cols-3">
        {budget && left ? (
          <Fact
            label="Budget used"
            figure={
              budget.amount_minor > 0
                ? `${Math.round((spent.amount_minor * 100) / budget.amount_minor)}%`
                : "No budget"
            }
            detail={over ? `${money(left)} over` : `${money(left)} left`}
            bad={!!over}
          />
        ) : (
          <Fact label="Spent" figure={money(spent)} detail="No budget set" />
        )}
        {forecast ? (
          <Fact
            label={`Forecast for ${formatMonth(month).split(" ")[0]}`}
            figure={money(forecast.total)}
            detail={
              budget
                ? forecastOver
                  ? `Over the ${money(budget)} budget`
                  : `Inside the ${money(budget)} budget`
                : "No budget to compare with"
            }
            bad={!!forecastOver}
          />
        ) : (
          <Fact
            label={`Forecast for ${formatMonth(month).split(" ")[0]}`}
            figure="Not enough data yet"
            detail="A forecast starts on the 6th of the month."
          />
        )}
        {fee && summary.profit ? (
          <Fact
            label={`Profit in ${formatMonth(month).split(" ")[0]}, before salaries`}
            figure={money(summary.profit)}
            detail={
              summary.forecast_profit
                ? `${money(fee)} fee less costs. About ${money(summary.forecast_profit)} by month end. Salaries are not included.`
                : `${money(fee)} fee less costs. Salaries are not included.`
            }
            bad={summary.profit.amount_minor < 0}
          />
        ) : (
          <Fact
            label="People"
            figure={String(project.headcount ?? "Not set")}
            detail="Used for headcount splits"
          />
        )}
      </div>
      {summary.budget_passes_on && budget && (
        <Note tone="bad">
          At this pace {project.name} will pass its {money(budget)} budget around{" "}
          {formatDay(summary.budget_passes_on)}. The forecast for {formatMonth(month).split(" ")[0]} is{" "}
          {forecast ? money(forecast.total) : "over it"}.
        </Note>
      )}
      {forecast && (
        <div className="mt-3">
          <LinkButton className="text-small" aria-expanded={working} onClick={() => setWorking((last) => !last)}>
            {working ? "Hide how the forecast was worked out" : "How the forecast was worked out"}
          </LinkButton>
          {working && (
            <Note>
              <ul className="grid gap-1">
                {forecast.subscriptions.map((item) => (
                  <li key={item.vendor_name} className="flex justify-between gap-3">
                    <span>
                      {item.vendor_name}, {item.charged ? "charged this month" : "expected, as last month"}
                    </span>
                    <span className="tabular-nums">{formatMoney(item.amount)}</span>
                  </li>
                ))}
                <li className="flex justify-between gap-3">
                  <span>
                    Everything else so far, {forecast.days_passed} {forecast.days_passed === 1 ? "day" : "days"}
                  </span>
                  <span className="tabular-nums">{formatMoney(forecast.rest_so_far)}</span>
                </li>
                <li className="flex justify-between gap-3">
                  <span>
                    The same per day for the {forecast.days_left} {forecast.days_left === 1 ? "day" : "days"} left
                  </span>
                  <span className="tabular-nums">{formatMoney(forecast.rest_later)}</span>
                </li>
                <li className="flex justify-between gap-3 font-medium">
                  <span>Forecast</span>
                  <span className="tabular-nums">{formatMoney(forecast.total)}</span>
                </li>
              </ul>
              <p className="mt-2 text-ink-2">
                A subscription counts once: what was charged, or what it cost last month if it
                hasn&apos;t come yet.
              </p>
            </Note>
          )}
        </div>
      )}
    </>
  );
}

const STATE_WORDS = { draft: "Draft", issued: "Issued", voided: "Voided" } as const;

function Statements({ projectId, open }: { projectId: string; open: (id: string) => void }) {
  const statements = useStatements(projectId);
  return (
    <section className="mt-8">
      <h2 className="mb-2 font-medium">Client statements</h2>
      {statements.isPending ? (
        <Skeleton className="h-12" />
      ) : statements.isError ? (
        <p role="alert" className="text-small text-bad">
          {messageOf(statements.error)}
        </p>
      ) : statements.data.length === 0 ? (
        <p className="text-small text-ink-2">
          None yet. A statement starts as a draft; issuing it locks its lines.
        </p>
      ) : (
        <ul>
          {statements.data.map((item) => (
            <li key={item.id} className="flex items-center justify-between gap-3 border-t border-line py-2 first:border-t-0">
              <span>
                {formatMonth(item.period)}
                <span className="text-small text-ink-2">
                  , {STATE_WORDS[item.state]}
                  {item.total && `, ${formatMoney(item.total)}`}
                </span>
              </span>
              <LinkButton onClick={() => open(item.id)}>Open</LinkButton>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
