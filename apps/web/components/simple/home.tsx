"use client";

import Link from "next/link";
import { useState } from "react";
import { useOrganization } from "@/lib/organization";
import { useHome } from "@/lib/simple";
import { Failed, Loading, ReceiptLine, monthName, plural, projectColor, rs } from "./kit";
import { AddReceipt } from "./shell";

export function HomeScreen() {
  const { role } = useOrganization();
  const home = useHome(role === "owner");
  const [by, setBy] = useState<"project" | "type">("project");
  if (role !== "owner") {
    return (
      <>
        <AddReceipt />
        <p className="g" style={{ marginTop: 20 }}>
          Add your receipts here. An owner checks and saves them. <Link className="lk" href="/receipts">See your receipts</Link>
        </p>
      </>
    );
  }
  if (home.isPending) return <Loading />;
  if (home.isError) return <Failed error={home.error} retry={() => home.refetch()} />;
  const data = home.data;
  const bars = by === "project" ? data.by_project : data.by_type;
  const most = Math.max(1, ...bars.map((bar) => bar.amount.amount_minor));
  // One short list: over budget first, then close to budget, then payments to check. At most 3.
  const budgetWords = (project: (typeof data.budgets)[number]) =>
    project.budget_state === "over"
      ? `${project.name}: Over budget. ${rs(project.spent)} spent of ${rs(project.budget)}.`
      : `${project.name}: Close to budget. ${rs(project.spent)} spent of ${rs(project.budget)}.`;
  const needs = [
    ...data.budgets
      .filter((project) => project.budget_state === "over")
      .map((project) => ({ key: project.project_id, href: `/projects/${project.project_id}`, words: budgetWords(project) })),
    ...data.budgets
      .filter((project) => project.budget_state === "close")
      .map((project) => ({ key: project.project_id, href: `/projects/${project.project_id}`, words: budgetWords(project) })),
    ...data.flags.map((flag) => ({ key: flag.id, href: "/bank?tab=check", words: `${flag.name}: ${flag.words}` })),
  ].slice(0, 3);
  const nothingToDo = !data.to_check && !data.missing && !data.now_on_statement && !data.price_rise;
  const todos = [
    data.to_check
      ? { key: "check", href: "/receipts", words: `${plural(data.to_check, "receipt")} to check`, go: "Check now" }
      : null,
    data.now_on_statement
      ? {
          key: "statement",
          href: "/bank",
          words: `${plural(data.now_on_statement, "saved receipt")} now on the bank statement`,
          go: "Use bank amounts",
        }
      : null,
    data.missing
      ? { key: "missing", href: "/bank", words: `${plural(data.missing, "bank payment")} without a receipt`, go: "See them" }
      : null,
    data.price_rise
      ? { key: "price", href: "/subscriptions", words: `${data.price_rise.vendor} raised its price`, go: "Look" }
      : null,
  ].filter((item) => item !== null);
  return (
    <>
      <div className="sum">
        <div className="total">
          <p className="g">Spent in {monthName(data.month)}</p>
          <div className="big2 n">{rs(data.spent)}</div>
          <p className="lead">
            From {plural(data.saved, "saved receipt")}. Nothing is counted until you save it.
          </p>
        </div>
        <div className="where">
          <div className="where-hd">
            <h2>Where the money went</h2>
            <div className="seg">
              <button className={by === "project" ? "on" : ""} aria-pressed={by === "project"} onClick={() => setBy("project")}>
                By project
              </button>
              <button className={by === "type" ? "on" : ""} aria-pressed={by === "type"} onClick={() => setBy("type")}>
                By type
              </button>
            </div>
          </div>
          {bars.length === 0 ? <p className="g empty">Nothing saved this month yet.</p> : null}
          <div className="brs">
            {bars.map((bar) => {
              const inner = (
                <>
                  <span className="lb">{bar.label}</span>
                  <span className="bar">
                    <i
                      style={{
                        ...(bar.project_id ? projectColor(bar.color_slot) : { "--c": "var(--ink2)" }),
                        width: `${(bar.amount.amount_minor / most) * 100}%`,
                      } as React.CSSProperties}
                    />
                  </span>
                  <span className="n">{rs(bar.amount)}</span>
                </>
              );
              return bar.project_id ? (
                <Link key={bar.label} className="br" href={`/projects/${bar.project_id}`}>
                  {inner}
                </Link>
              ) : (
                <div key={bar.label} className="br">
                  {inner}
                </div>
              );
            })}
          </div>
        </div>
      </div>
      <AddReceipt />
      <section>
        <h2>Needs attention</h2>
        {todos.map((item) => (
          <Link className="todo" href={item.href} key={item.key}>
            <span>{item.words}</span>
            <span>{item.go}</span>
          </Link>
        ))}
        {needs.map((item) => (
          <Link className="todo w" href={item.href} key={item.key}>
            <span>{item.words}</span>
            <span>Look</span>
          </Link>
        ))}
        {nothingToDo && needs.length === 0 ? <p className="fine">All done for {monthName(data.month)}.</p> : null}
      </section>
      <section>
        <div className="sec-hd">
          <h2>Latest receipts</h2>
          <Link className="lk" href="/receipts">
            All receipts
          </Link>
        </div>
        {data.latest.length === 0 ? <p className="g">No saved receipts this month yet.</p> : null}
        {data.latest.map((row) => (
          <ReceiptLine key={row.document_id ?? row.charge_id} row={row} />
        ))}
      </section>
    </>
  );
}
