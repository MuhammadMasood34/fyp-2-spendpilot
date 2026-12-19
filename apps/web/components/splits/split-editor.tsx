"use client";

import { useMemo, useState } from "react";
import { LinkButton } from "@/components/ui/button";
import { cn } from "@/components/ui/cn";
import { Pill } from "@/components/ui/pill";
import { ProjectDot } from "@/components/ui/project-color";
import { Skeleton } from "@/components/ui/states";
import type { Project } from "@/lib/api/client";
import type { components } from "@/lib/api/schema";
import { messageOf } from "@/lib/api/errors";
import { formatMoney, moneyToInput, parseMoney, type Currency, type Money } from "@/lib/money";
import { useOrganization } from "@/lib/organization";
import { useProjects } from "@/lib/queries";
import { useSplitPreview } from "@/lib/splits";
import {
  formatShare,
  parseShare,
  shareToInput,
  sharesTotal,
  WHOLE,
  type SplitIn,
  type SplitMethod,
} from "@/lib/split-words";

type Schemas = components["schemas"];
type Billing = "billable" | "included";
type SplitLine = Schemas["SplitLineOut"];

/** What a person is choosing. Shares and amounts are kept as typed, until they are sent. */
export type Draft = {
  method: SplitMethod;
  shares: Record<string, string>;
  amounts: Record<string, string>;
  members: string[];
  weights: Record<string, number>;
  billing: Record<string, Billing>;
};

const empty: Draft = { method: "percentage", shares: {}, amounts: {}, members: [], weights: {}, billing: {} };

/** Start from the current split, otherwise from the suggestion, otherwise from nothing. */
export function startingDraft(
  current: Schemas["SplitOut"] | null,
  suggestion: Schemas["SuggestedSplit"] | null,
): Draft {
  const lines = current?.lines ?? suggestion?.lines ?? [];
  const method: SplitMethod = current ? "percentage" : (suggestion?.method ?? "percentage");
  const billing: Record<string, Billing> = {};
  for (const line of lines) {
    if (line.billing !== "internal") billing[line.project_id] = line.billing;
  }
  return {
    ...empty,
    method: method === "amount" ? "percentage" : method,
    shares: Object.fromEntries(lines.map((line) => [line.project_id, shareToInput(line.share_bp)])),
    members: lines.map((line) => line.project_id),
    weights: Object.fromEntries(
      lines.filter((line) => line.weight != null).map((line) => [line.project_id, line.weight!]),
    ),
    billing,
  };
}

/** What to send, or null while something can't be read. */
export function choiceOf(draft: Draft, projects: Project[], currency: Currency): SplitIn | null {
  const billing = (id: string) => (draft.billing[id] ? { billing: draft.billing[id] } : {});
  const order = projects.map((project) => project.id);
  const ordered = (ids: string[]) => order.filter((id) => ids.includes(id));
  switch (draft.method) {
    case "percentage": {
      const parts = [];
      for (const id of order) {
        const bp = parseShare(draft.shares[id] ?? "");
        if (bp === undefined) return null;
        if (bp > 0) parts.push({ project_id: id, share_bp: bp, ...billing(id) });
      }
      return parts.length ? { method: "percentage", parts } : null;
    }
    case "amount": {
      const parts = [];
      for (const id of order) {
        const money = parseMoney(draft.amounts[id] ?? "", currency, { receipt: true });
        if (money === undefined) return null;
        if (money && money.amount_minor !== 0) parts.push({ project_id: id, amount: money, ...billing(id) });
      }
      return parts.length ? { method: "amount", parts } : null;
    }
    case "by_line":
      return {
        method: "by_line",
        parts: ordered(Object.keys(draft.weights)).map((id) => ({
          project_id: id,
          weight: draft.weights[id]!,
          ...billing(id),
        })),
      };
    default: {
      const members = ordered(draft.members);
      return members.length
        ? { method: draft.method, parts: members.map((id) => ({ project_id: id, ...billing(id) })) }
        : null;
    }
  }
}

type Props = {
  chargeId: string;
  booked: Money | null;
  draft: Draft;
  onChange: (draft: Draft) => void;
};

/** Projects down the side, a share and an exact amount for each. The amounts come from the API. */
export function SplitEditor({ chargeId, booked, draft, onChange }: Props) {
  const { base_currency: currency } = useOrganization();
  const projects = useProjects();
  const active = useMemo(() => projects.data?.items ?? [], [projects.data]);
  const choice = choiceOf(draft, active, currency);
  const preview = useSplitPreview(chargeId, booked ? choice : null);
  const lines = preview.data?.lines ?? [];
  const byProject = new Map(lines.map((line) => [line.project_id, line]));
  const typedTotal = draft.method === "percentage" ? sharesTotal(
    active.map((project) => ({ projectId: project.id, share: draft.shares[project.id] ?? "" })),
  ) : WHOLE;

  if (projects.isPending) return <Skeleton className="h-40" />;
  if (active.length === 0) {
    return <p className="text-small text-ink-2">Add a project first. Then this cost can be shared.</p>;
  }

  const clients = active.filter((project) => project.client_id !== null);
  const counted = active.filter((project) => (project.headcount ?? 0) > 0);
  const internal = active.find((project) => project.client_id === null);
  const set = (change: Partial<Draft>) => onChange({ ...draft, ...change });
  // Turning a worked-out split into typed shares keeps what was on screen.
  const editShares = () =>
    set({
      method: "percentage",
      shares: Object.fromEntries(lines.map((line) => [line.project_id, shareToInput(line.share_bp)])),
    });

  return (
    <div>
      <div role="table" aria-label="Project split" className="text-small">
        {active.map((project) => (
          <Row
            key={project.id}
            project={project}
            draft={draft}
            line={byProject.get(project.id)}
            currency={currency}
            onShare={(text) => set({ shares: { ...draft.shares, [project.id]: text } })}
            onAmount={(text) => set({ amounts: { ...draft.amounts, [project.id]: text } })}
            onBilling={(value) => set({ billing: { ...draft.billing, [project.id]: value } })}
          />
        ))}
        <div role="row" className="grid grid-cols-[minmax(0,1fr)_72px_96px] items-center gap-2 py-[5px]">
          <span role="cell" className="text-ink-2">
            Total
          </span>
          <span
            role="cell"
            className={cn("pr-2 text-right tabular-nums", typedTotal !== WHOLE && "text-bad")}
          >
            {typedTotal === undefined ? "?" : formatShare(typedTotal)}
          </span>
          <span role="cell" className="text-right tabular-nums">
            {booked ? formatMoney(booked) : "No value yet"}
          </span>
        </div>
      </div>
      {preview.isError && choice && (
        <p role="alert" className="mt-1 text-small text-bad">
          {messageOf(preview.error)}
        </p>
      )}
      {draft.method === "percentage" && typedTotal !== undefined && typedTotal !== WHOLE && (
        <p className="mt-1 text-small text-bad">
          The shares come to {formatShare(typedTotal)}. They have to make 100%.
        </p>
      )}
      {/* With one project there is nothing to choose, and no headcount to mention. */}
      {active.length > 1 && (
      <div role="group" aria-label="Ways to split" className="mt-1.5 flex flex-wrap gap-1.5">
        {clients.length > 0 && (
          <Pill
            pressed={draft.method === "equal"}
            onClick={() => set({ method: "equal", members: clients.map((p) => p.id) })}
          >
            Equal, clients
          </Pill>
        )}
        {counted.length > 0 && (
          <Pill
            pressed={draft.method === "headcount"}
            onClick={() => set({ method: "headcount", members: counted.map((p) => p.id) })}
          >
            By headcount
          </Pill>
        )}
        {internal && (
          <Pill
            pressed={draft.method === "percentage" && draft.shares[internal.id] === "100"}
            onClick={() => set({ method: "percentage", shares: { [internal.id]: "100" } })}
          >
            All internal
          </Pill>
        )}
        {Object.keys(draft.weights).length > 0 && (
          <Pill pressed={draft.method === "by_line"} onClick={() => set({ method: "by_line" })}>
            By receipt line
          </Pill>
        )}
        <Pill
          pressed={draft.method === "amount"}
          onClick={() =>
            set({
              method: "amount",
              amounts: Object.fromEntries(
                lines.flatMap((line) => (line.amount ? [[line.project_id, moneyToInput(line.amount)]] : [])),
              ),
            })
          }
        >
          Fixed amounts
        </Pill>
      </div>
      )}
      {active.length > 1 && draft.method !== "percentage" && draft.method !== "amount" && lines.length > 0 && (
        <LinkButton className="mt-1.5 text-small" onClick={editShares}>
          Change the shares by hand
        </LinkButton>
      )}
    </div>
  );
}

type RowProps = {
  project: Project;
  draft: Draft;
  line: SplitLine | undefined;
  currency: Currency;
  onShare: (text: string) => void;
  onAmount: (text: string) => void;
  onBilling: (value: Billing) => void;
};

function Row({ project, draft, line, currency, onShare, onAmount, onBilling }: RowProps) {
  const id = `share-${project.id}`;
  const billing: Billing = draft.billing[project.id] ?? project.billing;
  const typing = draft.method === "percentage" || draft.method === "amount";
  const input = cn(
    "w-full rounded-[5px] border border-line-strong bg-sheet px-[7px] py-1 text-right tabular-nums",
    "aria-invalid:border-bad max-[760px]:min-h-10",
  );
  const shareText = draft.shares[project.id] ?? "";
  const amountText = draft.amounts[project.id] ?? "";
  return (
    <div role="row" className="grid grid-cols-[minmax(0,1fr)_72px_96px] items-center gap-2 py-[5px]">
      <div role="cell" className="min-w-0">
        <label htmlFor={id} className="flex items-center gap-2">
          <ProjectDot slot={project.color_slot} />
          <span className="truncate">{project.name}</span>
        </label>
        {project.client_id !== null && (line || shareText) && (
          <LinkButton
            className="ml-4 text-small"
            aria-label={`${project.name}: ${billing === "billable" ? "billable, change to included" : "included in the fee, change to billable"}`}
            onClick={() => onBilling(billing === "billable" ? "included" : "billable")}
          >
            {billing === "billable" ? "Billable" : "Included in the fee"}
          </LinkButton>
        )}
      </div>
      <span role="cell">
        {draft.method === "percentage" ? (
          <input
            id={id}
            inputMode="decimal"
            autoComplete="off"
            aria-label={`${project.name} percent`}
            aria-invalid={parseShare(shareText) === undefined || undefined}
            className={input}
            value={shareText}
            placeholder="0"
            onChange={(event) => onShare(event.target.value)}
          />
        ) : (
          <span id={id} className="block pr-2 text-right text-ink-2 tabular-nums">
            {line ? formatShare(line.share_bp) : typing ? "" : "0%"}
          </span>
        )}
      </span>
      <span role="cell" className="text-right tabular-nums">
        {draft.method === "amount" ? (
          <input
            inputMode="decimal"
            autoComplete="off"
            aria-label={`${project.name} amount`}
            aria-invalid={parseMoney(amountText, currency, { receipt: true }) === undefined || undefined}
            className={input}
            value={amountText}
            placeholder="0"
            onChange={(event) => onAmount(event.target.value)}
          />
        ) : (
          <span className="text-ink-2">{line?.amount ? formatMoney(line.amount) : ""}</span>
        )}
      </span>
    </div>
  );
}

/** Use in a form: the draft, and a way to start again from what the server says. */
/** The draft, a setter, and whether the person has changed it since it was suggested. */
export function useDraft(start: () => Draft) {
  const [draft, setDraft] = useState(start);
  const [changed, setChanged] = useState(false);
  const change = (next: Draft) => {
    setDraft(next);
    setChanged(true);
  };
  return [draft, change, changed] as const;
}

/** A saved split, read only. */
export function SplitLines({ lines }: { lines: SplitLine[] }) {
  return (
    <ul className="text-small">
      {lines.map((line) => (
        <li
          key={line.project_id}
          className="grid grid-cols-[minmax(0,1fr)_72px_96px] items-center gap-2 border-t border-line py-[5px] first:border-t-0"
        >
          <span className="flex min-w-0 items-center gap-2">
            <ProjectDot slot={line.color_slot} />
            <span className="truncate">{line.project_name}</span>
            {line.billing === "included" && <span className="text-ink-3">included</span>}
          </span>
          <span className="pr-2 text-right text-ink-2 tabular-nums">{formatShare(line.share_bp)}</span>
          <span className="text-right tabular-nums">{line.amount ? formatMoney(line.amount) : ""}</span>
        </li>
      ))}
    </ul>
  );
}
