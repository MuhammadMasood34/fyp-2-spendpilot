"use client";

import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { api, send } from "@/lib/api/client";
import type { components } from "@/lib/api/schema";
import { bankKey } from "@/lib/inbox";
import { formatRounded, type Currency } from "@/lib/money";
import { useOrganization } from "@/lib/organization";
import { formatMonth, plural } from "@/lib/words";

export type Overview = components["schemas"]["OverviewOut"];
export type Need = components["schemas"]["OverviewNeed"];

/** Under the bank's key, so an import, a match or a split brings it up to date. */
export function useOverview(month: string | null) {
  const { id } = useOrganization();
  return useQuery({
    queryKey: [...bankKey(id), "overview", month],
    queryFn: ({ signal }) =>
      send(
        api.GET("/v1/overview", {
          signal,
          params: { header: { "X-Org-Id": id }, query: month ? { month } : {} },
        }),
      ),
    placeholderData: keepPreviousData,
  });
}

const monthName = (day: string) => formatMonth(day).split(" ")[0] ?? "";

/** "Northstar Labs has spent $8,240 this month." For an earlier month, its name. */
export function headline(name: string, overview: Overview, current: boolean): string {
  const spent = formatRounded(overview.total);
  return current
    ? `${name} has spent ${spent} this month.`
    : `${name} spent ${spent} in ${formatMonth(overview.month)}.`;
}

/** The gray line under it: what is left before the month can close. */
export function needsLine(overview: Overview): string {
  const month = monthName(overview.month);
  const count = overview.needs_count;
  const waiting = overview.waiting_for_rate
    ? ` ${plural(overview.waiting_for_rate, "charge")} ${overview.waiting_for_rate === 1 ? "is" : "are"} not counted yet: ${overview.waiting_for_rate === 1 ? "it needs" : "they need"} an exchange rate.`
    : "";
  if (!count) return `Everything is matched and assigned.${waiting}`;
  return `${plural(count, "thing")} ${count === 1 ? "needs" : "need"} you before ${month} can close.${waiting}`;
}

/** "$120 more than November at this point", or null when there is nothing to compare with. */
export function comparison(overview: Overview, currency: Currency): string | null {
  const today = overview.running.length;
  const last = overview.last_month;
  if (!today || !last.length || last.every((value) => value === 0)) return null;
  const then = last[Math.min(today, last.length) - 1] ?? 0;
  const now = overview.running[today - 1] ?? 0;
  const gap = now - then;
  const lastName = monthName(previousMonth(overview.month));
  if (gap === 0) return `The same as ${lastName} at this point`;
  const amount = formatRounded({ amount_minor: Math.abs(gap), currency });
  return `${amount} ${gap > 0 ? "more" : "less"} than ${lastName} at this point`;
}

export function previousMonth(first: string): string {
  const [year, month] = first.split("-").map(Number) as [number, number];
  const back = month === 1 ? [year - 1, 12] : [year, month - 1];
  return `${back[0]}-${String(back[1]).padStart(2, "0")}-01`;
}

/** Round gridlines for the chart: 0, then even steps up past the highest value. */
export function gridSteps(values: number[], lines = 4): number[] {
  const high = Math.max(0, ...values);
  const low = Math.min(0, ...values);
  if (high === low) return [0];
  const rough = (high - low) / lines;
  const power = 10 ** Math.floor(Math.log10(rough));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * power).find((m) => m >= rough) ?? 10 * power;
  const steps: number[] = [];
  for (let value = Math.floor(low / step) * step; value < high + step; value += step) {
    steps.push(Math.round(value));
    if (value >= high) break;
  }
  return steps;
}

/** Where a need leads: the receipt in the Inbox, or the charge in Transactions. */
export const needHref = (need: Need) =>
  need.kind === "receipt" ? `/inbox?receipt=${need.id}` : `/transactions?charge=${need.id}`;
