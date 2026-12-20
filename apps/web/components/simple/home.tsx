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
  const nothingToDo = !data.to_check && !data.missing && !data.now_on_statement && !data.price_rise;
  return (
    <>
      <p className="g" style={{ marginBottom: 6 }}>
        Spent in {monthName(data.month)}
      </p>
      <div className="big2 n">{rs(data.spent)}</div>
      <p className="lead" style={{ marginBottom: 26 }}>
        From {plural(data.saved, "saved receipt")}. Nothing is counted until you save it.
      </p>
      <AddReceipt />
      <section>
        <h2>To do</h2>
        {data.to_check ? (
          <Link className="todo" href="/receipts">
            <span>{plural(data.to_check, "receipt")} to check</span>
            <span>Check now</span>
          </Link>
        ) : null}
        {data.now_on_statement ? (
          <Link className="todo" href="/bank">
            <span>
              {plural(data.now_on_statement, "saved receipt")} now on the bank statement
            </span>
            <span>Use bank amounts</span>
          </Link>
        ) : null}
        {data.missing ? (
          <Link className="todo" href="/bank">
            <span>{plural(data.missing, "bank payment")} without a receipt</span>
            <span>See them</span>
          </Link>
        ) : null}
        {data.price_rise ? (
          <Link className="todo" href="/subscriptions">
            <span>{data.price_rise.vendor} raised its price</span>
            <span>Look</span>
          </Link>
        ) : null}
        {nothingToDo ? <p className="fine">All done for {monthName(data.month)}.</p> : null}
      </section>
      {data.flags.length ? (
        <section>
          <h2>Needs checking</h2>
          {data.flags.map((flag) => (
            <Link className="todo" href="/bank?tab=check" key={flag.id}>
              <span>
                {flag.name}: {flag.words}
              </span>
              <span>Look</span>
            </Link>
          ))}
        </section>
      ) : null}
      <section>
        <h2>Where the money went</h2>
        <div className="seg">
          <button className={by === "project" ? "on" : ""} aria-pressed={by === "project"} onClick={() => setBy("project")}>
            By project
          </button>
          <button className={by === "type" ? "on" : ""} aria-pressed={by === "type"} onClick={() => setBy("type")}>
            By type
          </button>
        </div>
        {bars.length === 0 ? <p className="g">Nothing saved this month yet.</p> : null}
        {bars.map((bar) => {
          const inner = (
            <>
              <span>{bar.label}</span>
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
      </section>
      <section>
        <h2>Latest receipts</h2>
        {data.latest.length === 0 ? <p className="g">No saved receipts this month yet.</p> : null}
        {data.latest.map((row) => (
          <ReceiptLine key={row.document_id ?? row.charge_id} row={row} />
        ))}
      </section>
    </>
  );
}
