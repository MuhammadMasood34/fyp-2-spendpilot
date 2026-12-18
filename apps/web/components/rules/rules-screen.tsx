"use client";

import { useState, type FormEvent } from "react";
import { Button, LinkButton } from "@/components/ui/button";
import { cardClass } from "@/components/ui/card";
import { cn } from "@/components/ui/cn";
import { Loading, Message, PageHead, Skeleton } from "@/components/ui/states";
import { SplitBar } from "@/components/ui/split-bar";
import { useToast } from "@/components/ui/toast";
import { Toggle } from "@/components/ui/toggle";
import type { components } from "@/lib/api/schema";
import { messageOf } from "@/lib/api/errors";
import { formatMoney } from "@/lib/money";
import { useOrganization } from "@/lib/organization";
import { useProjects } from "@/lib/queries";
import { useChangeRule, useRulePreview, useRules, useRuleVendors } from "@/lib/splits";
import { formatShare } from "@/lib/split-words";
import { formatDay } from "@/lib/words";

type Rule = components["schemas"]["RuleOut"];

const METHOD: Record<Rule["method"], string> = {
  percentage: "Fixed shares",
  equal: "Equal shares, worked out for each charge",
  headcount: "By headcount, worked out for each charge",
  by_line: "By the projects the receipt's lines name, otherwise these shares",
};

export function RulesScreen() {
  const { role, name } = useOrganization();
  if (role !== "owner") {
    return (
      <>
        <PageHead title="Rules" />
        <Message
          title="Only owners can see rules."
          detail={`You're a member of ${name}. Rules decide how costs are shared between projects.`}
        />
      </>
    );
  }
  return <OwnerRules />;
}

function OwnerRules() {
  const rules = useRules();
  return (
    <>
      <PageHead
        title="Rules"
        detail="Set a split once. The next charge from that vendor is filled in, and a person still approves it."
      />
      {rules.isPending ? (
        <Loading label="Loading rules">
          <Skeleton className="h-32" />
        </Loading>
      ) : rules.isError ? (
        <Message
          alert
          title={messageOf(rules.error)}
          action={
            <Button busy={rules.isFetching} onClick={() => rules.refetch()}>
              Try again
            </Button>
          }
        />
      ) : rules.data.length === 0 ? (
        <Message
          title="No rules yet."
          detail="Add one below, or tick “Always split this vendor this way” when you approve a receipt."
        />
      ) : (
        <ul>
          {rules.data.map((rule) => (
            <RuleRow key={rule.id} rule={rule} />
          ))}
        </ul>
      )}
      {!rules.isError && <AddRule taken={new Set(rules.data?.map((rule) => rule.vendor.id))} />}
      <MonthlyVendors />
    </>
  );
}

function RuleRow({ rule }: { rule: Rule }) {
  const change = useChangeRule();
  const say = useToast();
  const [looking, setLooking] = useState(false);
  const shares = rule.parts.map((part) => `${part.project_name} ${formatShare(part.share_bp)}`);
  return (
    <li className="border-t border-line py-3 first:border-t-0">
      <div className="grid grid-cols-[minmax(0,1fr)_160px_auto] items-center gap-4 max-[760px]:grid-cols-[minmax(0,1fr)_auto]">
        <div className="min-w-0">
          <div>When the vendor is {rule.vendor.name}</div>
          <div className="text-small text-ink-2">
            {shares.join(", ")}. {METHOD[rule.method]}.
          </div>
          {!rule.usable && (
            <div className="text-small text-bad">
              A project in it is archived, so it fills in nothing. Change it or turn it off.
            </div>
          )}
          <LinkButton className="text-small" aria-expanded={looking} onClick={() => setLooking((last) => !last)}>
            {looking ? "Hide what it would touch" : "What it would touch"}
          </LinkButton>
        </div>
        <SplitBar
          className="max-[760px]:hidden"
          parts={rule.parts.map((part) => ({
            name: part.project_name,
            colorSlot: part.color_slot,
            shareBp: part.share_bp,
          }))}
        />
        <div className="w-[52px]">
          <Toggle
            label={<span className="sr-only">Rule for {rule.vendor.name}</span>}
            checked={rule.enabled}
            onChange={(enabled) =>
              change.mutate(
                { action: "edit", ruleId: rule.id, body: { version: rule.version, enabled } },
                {
                  onSuccess: () => say(enabled ? "Turned the rule on" : "Turned the rule off"),
                  onError: (error) => say(messageOf(error)),
                },
              )
            }
          />
        </div>
      </div>
      {looking && <Preview ruleId={rule.id} />}
    </li>
  );
}

function Preview({ ruleId }: { ruleId: string }) {
  const preview = useRulePreview(ruleId);
  if (preview.isPending) {
    return (
      <Loading label="Loading the charges it would touch">
        <Skeleton className="mt-2 h-12" />
      </Loading>
    );
  }
  if (preview.isError) {
    return (
      <p role="alert" className="mt-2 text-small text-bad">
        {messageOf(preview.error)}
      </p>
    );
  }
  const { charges } = preview.data;
  return (
    <div className="mt-2 rounded-card border border-line p-3 text-small">
      {charges.length === 0 ? (
        <p className="text-ink-2">No charge from this vendor is waiting for a split.</p>
      ) : (
        <>
          <p className="mb-1 text-ink-2">
            It would fill in the split of these, and a person still approves each:
          </p>
          <ul>
            {charges.map((charge) => (
              <li key={charge.id} className="flex justify-between gap-2 py-1">
                <span className="truncate">
                  {charge.description}, {formatDay(charge.posted_on)}
                </span>
                <span className="tabular-nums">{formatMoney(charge.amount)}</span>
              </li>
            ))}
          </ul>
        </>
      )}
    </div>
  );
}

function AddRule({ taken }: { taken: Set<string> }) {
  const vendors = useRuleVendors();
  const projects = useProjects();
  const change = useChangeRule();
  const say = useToast();
  const [vendorId, setVendorId] = useState("");
  const [how, setHow] = useState("headcount");
  const free = (vendors.data ?? []).filter((vendor) => !taken.has(vendor.id));
  const active = projects.data?.items ?? [];
  if (vendors.isPending || projects.isPending) return null;
  if (free.length === 0 || active.length === 0) return null;
  const chosen = vendorId || free[0]!.id;
  const select = "min-h-[34px] rounded-card border border-line-strong bg-sheet px-2 max-[760px]:min-h-10";

  const submit = (event: FormEvent) => {
    event.preventDefault();
    const split: components["schemas"]["RuleSplitIn"] =
      how === "headcount"
        ? {
            method: "headcount",
            parts: active.filter((p) => (p.headcount ?? 0) > 0).map((p) => ({ project_id: p.id })),
          }
        : how === "equal"
          ? {
              method: "equal",
              parts: active.filter((p) => p.client_id !== null).map((p) => ({ project_id: p.id })),
            }
          : { method: "percentage", parts: [{ project_id: how, share_bp: 10_000 }] };
    change.mutate(
      { action: "create", body: { vendor_id: chosen, split } },
      { onSuccess: () => say("Added the rule"), onError: (error) => say(messageOf(error)) },
    );
  };

  return (
    <form
      onSubmit={submit}
      className={cn(cardClass, "mt-5 flex flex-wrap items-center gap-2")}
      aria-label="New rule"
    >
      <span>When the vendor is</span>
      <select aria-label="Vendor" className={select} value={chosen} onChange={(e) => setVendorId(e.target.value)}>
        {free.map((vendor) => (
          <option key={vendor.id} value={vendor.id}>
            {vendor.name}
          </option>
        ))}
      </select>
      <span>split by</span>
      <select aria-label="How" className={select} value={how} onChange={(e) => setHow(e.target.value)}>
        <option value="headcount">headcount</option>
        <option value="equal">equal client shares</option>
        {active.map((project) => (
          <option key={project.id} value={project.id}>
            all to {project.name}
          </option>
        ))}
      </select>
      <Button type="submit" look="primary" busy={change.isPending}>
        Add rule
      </Button>
    </form>
  );
}

/** For the forecast: vendors charged every month, even before two months show it. */
function MonthlyVendors() {
  const vendors = useRuleVendors();
  const change = useChangeRule();
  const say = useToast();
  if (!vendors.data?.length) return null;
  return (
    <section className="mt-10 max-w-[560px]">
      <h2 className="font-medium">Monthly subscriptions</h2>
      <p className="mb-2 text-small text-ink-2">
        A vendor charged once in each of the last two months, within 30%, counts by itself. Mark
        others here, so the forecast counts them once a month.
      </p>
      <ul>
        {vendors.data.map((vendor) => (
          <li key={vendor.id} className="border-t border-line first:border-t-0">
            <Toggle
              label={vendor.name}
              checked={vendor.monthly}
              onChange={(monthly) =>
                change.mutate(
                  { action: "monthly", vendorId: vendor.id, body: { version: vendor.version, monthly } },
                  { onError: (error) => say(messageOf(error)) },
                )
              }
            />
          </li>
        ))}
      </ul>
    </section>
  );
}
