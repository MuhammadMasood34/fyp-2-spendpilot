"use client";

import { useId, useRef, useState } from "react";
import { LinkButton } from "@/components/ui/button";
import { CURRENCIES, formatMoney, type Currency } from "@/lib/money";
import { gridSteps } from "@/lib/overview";

type Props = {
  running: number[];
  lastMonth: number[];
  /** Days in the month shown, so the line stops at today and the axis still runs to the end. */
  days: number;
  currency: Currency;
  thisName: string;
  lastName: string;
};

const compact = new Intl.NumberFormat("en-US", {
  notation: "compact",
  maximumFractionDigits: 1,
});
const HEIGHT = 230;
const LEFT = 52;
const RIGHT = 10;
const TOP = 8;
const BOTTOM = 24;

/** Spending so far, day by day: this month in the mark color, last month dashed and gray. */
export function RunningChart({ running, lastMonth, days, currency, thisName, lastName }: Props) {
  const box = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(720);
  const [day, setDay] = useState<number | null>(null);
  const [table, setTable] = useState(false);
  const tableId = useId();

  const measure = (element: HTMLDivElement | null) => {
    box.current = element;
    if (!element) return;
    const watcher = new ResizeObserver(([entry]) => entry && setWidth(entry.contentRect.width));
    watcher.observe(element);
    return () => watcher.disconnect();
  };

  const span = Math.max(days, lastMonth.length, 2);
  const steps = gridSteps([...running, ...lastMonth]);
  const low = steps[0] ?? 0;
  const high = steps.at(-1) || 1;
  const x = (d: number) => LEFT + ((d - 1) / (span - 1)) * (width - LEFT - RIGHT);
  const y = (value: number) => TOP + (1 - (value - low) / (high - low || 1)) * (HEIGHT - TOP - BOTTOM);
  const path = (values: number[]) =>
    values.map((value, i) => `${i ? "L" : "M"}${Math.round(x(i + 1))} ${Math.round(y(value))}`).join("");
  const money = (amount_minor: number, trim = true) => formatMoney({ amount_minor, currency }, { trim });
  /** "$2.5k" on the axis: whole units only, so no fraction of a cent is ever shown. */
  const short = (amount_minor: number) => {
    const style = CURRENCIES[currency];
    const whole = Math.trunc(amount_minor / 10 ** style.digits);
    return `${whole < 0 ? "-" : ""}${style.symbol}${compact.format(Math.abs(whole)).toLowerCase()}`;
  };
  const ticks = [1, 8, 15, 22, span];
  const last = running.length;
  const shown = day === null ? null : { day, now: running[day - 1], then: lastMonth[day - 1] };

  const hover = (clientX: number) => {
    const rect = box.current?.getBoundingClientRect();
    if (!rect) return;
    const fraction = (clientX - rect.left - LEFT) / (width - LEFT - RIGHT);
    setDay(Math.min(span, Math.max(1, Math.round(fraction * (span - 1)) + 1)));
  };

  return (
    <div>
      <div
        ref={measure}
        className="relative"
        style={{ height: HEIGHT }}
        onPointerMove={(event) => hover(event.clientX)}
        onPointerLeave={() => setDay(null)}
      >
        <svg
          width="100%"
          height={HEIGHT}
          className="block overflow-visible"
          role="img"
          aria-label={`Running total of spending by day, ${thisName} against ${lastName}. The table view has every day.`}
        >
          {steps.map((value) => (
            <g key={value}>
              <line x1={LEFT} x2={width - RIGHT} y1={y(value)} y2={y(value)} stroke="var(--sp-line)" />
              <text x={LEFT - 10} y={y(value) + 4} textAnchor="end" fontSize="13" fill="var(--sp-ink-3)">
                {short(value)}
              </text>
            </g>
          ))}
          {ticks.map((d) => (
            <text key={d} x={x(d)} y={HEIGHT - 4} textAnchor="middle" fontSize="13" fill="var(--sp-ink-3)">
              {d}
            </text>
          ))}
          {lastMonth.length > 0 && (
            <path
              d={path(lastMonth)}
              fill="none"
              stroke="var(--sp-ink-3)"
              strokeWidth="1.5"
              strokeDasharray="3 4"
            />
          )}
          {last > 0 && (
            <>
              <path
                d={path(running)}
                fill="none"
                stroke="var(--sp-mark)"
                strokeWidth="2"
                strokeLinejoin="round"
              />
              <circle
                cx={x(last)}
                cy={y(running[last - 1] ?? 0)}
                r="4"
                fill="var(--sp-mark)"
                stroke="var(--sp-panel)"
                strokeWidth="2"
              />
            </>
          )}
          {shown && (
            <line
              x1={x(shown.day)}
              x2={x(shown.day)}
              y1={TOP}
              y2={HEIGHT - BOTTOM}
              stroke="var(--sp-line-strong)"
            />
          )}
        </svg>
        {shown && (shown.now !== undefined || shown.then !== undefined) && (
          <div
            aria-hidden
            className="pointer-events-none absolute top-0 rounded-[6px] bg-ink px-2.5 py-1.5 text-small whitespace-nowrap text-page"
            style={{
              left: Math.min(Math.max(x(shown.day), 90), width - 90),
              transform: "translate(-50%, -105%)",
            }}
          >
            <div className="text-ink-3">Day {shown.day}</div>
            {shown.now !== undefined && (
              <div>
                {thisName} {money(shown.now, false)}
              </div>
            )}
            {shown.then !== undefined && (
              <div>
                {lastName} {money(shown.then, false)}
              </div>
            )}
          </div>
        )}
      </div>
      <LinkButton
        aria-expanded={table}
        aria-controls={tableId}
        onClick={() => setTable(!table)}
        className="mt-2 text-small"
      >
        {table ? "Hide the table" : "Show as a table"}
      </LinkButton>
      {table && (
        <div id={tableId} className="mt-2 max-h-64 overflow-y-auto">
          <table className="w-full text-small tabular-nums">
            <thead>
              <tr className="text-left text-ink-2">
                <th className="py-1 font-normal">Day</th>
                <th className="py-1 text-right font-normal">{thisName}</th>
                <th className="py-1 text-right font-normal">{lastName}</th>
              </tr>
            </thead>
            <tbody>
              {Array.from({ length: span }, (_, i) => (
                <tr key={i} className="border-t border-line">
                  <td className="py-1">{i + 1}</td>
                  <td className="py-1 text-right">
                    {running[i] === undefined ? "" : money(running[i], false)}
                  </td>
                  <td className="py-1 text-right">
                    {lastMonth[i] === undefined ? "" : money(lastMonth[i], false)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
