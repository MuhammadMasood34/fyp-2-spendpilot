"use client";

import Link from "next/link";
import { Button, LinkButton } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Loading, Message, PageHead, Skeleton } from "@/components/ui/states";
import { messageOf } from "@/lib/api/errors";
import { formatMoney, formatRounded } from "@/lib/money";
import {
  KIND_TITLES,
  reason,
  useFindingAction,
  useMoneyFinder,
  type Finding,
  type MoneyFinder,
} from "@/lib/money-finder";
import { useOrganization } from "@/lib/organization";
import { formatDay } from "@/lib/words";

export function FinderScreen() {
  const { role } = useOrganization();
  if (role !== "owner") {
    return (
      <>
        <PageHead title="Money Finder" />
        <Message
          title="Only owners can see the Money Finder."
          detail="It looks at every charge and client statement in the company."
          action={
            <Link href="/inbox" className="text-accent hover:underline">
              Go to the Inbox
            </Link>
          }
        />
      </>
    );
  }
  return <OwnerFinder />;
}

function OwnerFinder() {
  const finder = useMoneyFinder();
  const data = finder.data;
  if (finder.isPending) {
    return (
      <Loading label="Looking for money to recover">
        <Skeleton className="mb-7 h-[70px] max-w-[560px]" />
        <Skeleton className="mb-2.5 h-[140px]" />
        <Skeleton className="mb-2.5 h-[140px]" />
      </Loading>
    );
  }
  if (!data) {
    return (
      <Message
        alert
        title={messageOf(finder.error)}
        action={
          <Button busy={finder.isFetching} onClick={() => finder.refetch()}>
            Try again
          </Button>
        }
      />
    );
  }
  const open = data.findings.filter((finding) => !finding.dismissed);
  const certain = open.filter((finding) => finding.certain);
  const checking = open.filter((finding) => !finding.certain);
  const dismissed = data.findings.filter((finding) => finding.dismissed);
  return (
    <>
      <PageHead title={headline(data)} detail={detail(data)} />
      {open.length === 0 && (
        <Message
          title="Nothing to recover right now."
          detail="Money Finder looks again each time charges are imported, matched or split, and each time a statement is issued."
          action={
            <Link href="/transactions" className="text-accent hover:underline">
              See transactions
            </Link>
          }
        />
      )}
      {certain.length > 0 && (
        <Section title="Certain" total={data.certain_total} note="The client owes these. Issue a statement to ask for them.">
          {certain.map((finding) => (
            <FindingCard key={finding.key} finding={finding} />
          ))}
        </Section>
      )}
      {checking.length > 0 && (
        <Section
          title="Worth checking"
          total={data.checking_total}
          note="Leads, not conclusions. Each charge is counted once, never in two findings."
        >
          {checking.map((finding) => (
            <FindingCard key={finding.key} finding={finding} />
          ))}
        </Section>
      )}
      {dismissed.length > 0 && (
        <Section title="Dismissed" note="Not counted in the totals above.">
          {dismissed.map((finding) => (
            <FindingCard key={finding.key} finding={finding} />
          ))}
        </Section>
      )}
    </>
  );
}

function headline(data: MoneyFinder): string {
  const total = data.certain_total.amount_minor + data.checking_total.amount_minor;
  if (total <= 0) return "No money slipping away that we can see.";
  return `You could recover ${formatRounded({ ...data.certain_total, amount_minor: total })}.`;
}

function detail(data: MoneyFinder): string {
  const certain = data.certain_total.amount_minor;
  const checking = data.checking_total.amount_minor;
  if (certain <= 0 && checking <= 0) return "Found with plain rules from your charges and splits.";
  const parts = [];
  if (certain > 0) parts.push(`${formatRounded(data.certain_total)} for certain`);
  if (checking > 0) parts.push(`${formatRounded(data.checking_total)} worth checking`);
  return `${parts.join(", and ")}. Open each one to act on it.`;
}

function Section({
  title,
  total,
  note,
  children,
}: {
  title: string;
  total?: MoneyFinder["certain_total"];
  note: string;
  children: React.ReactNode;
}) {
  return (
    <section className="mb-7">
      <div className="mb-2 flex items-baseline justify-between gap-3">
        <h2 className="text-heading font-medium">{title}</h2>
        {total && <span className="tabular-nums text-heading">{formatMoney(total)}</span>}
      </div>
      <p className="mb-3 text-small text-ink-2">{note}</p>
      <div className="grid gap-2.5">{children}</div>
    </section>
  );
}

function FindingCard({ finding }: { finding: Finding }) {
  const action = useFindingAction();
  const next = nextStep(finding);
  return (
    <Card>
      <div className="flex flex-wrap items-baseline justify-between gap-3">
        <h3 className="text-heading">{KIND_TITLES[finding.kind]}</h3>
        <span className={finding.dismissed ? "tabular-nums text-ink-3 line-through" : "tabular-nums text-figure"}>
          {formatMoney(finding.amount)}
        </span>
      </div>
      <p className="mt-1 max-w-[70ch]">{reason(finding)}</p>
      <ul className="mt-3 border-t border-line">
        {finding.charges.map((charge) => (
          <li key={charge.id} className="border-b border-line last:border-b-0">
            <Link href={`/transactions?charge=${charge.id}`} className="group flex items-center gap-3 py-2 text-small">
              <span className="w-24 flex-none text-ink-2">{formatDay(charge.posted_on)}</span>
              <span className="min-w-0 flex-1 truncate decoration-line-strong underline-offset-3 group-hover:underline">
                {charge.vendor_name ?? charge.description}
              </span>
              <span className="tabular-nums">{formatMoney(charge.amount)}</span>
            </Link>
          </li>
        ))}
      </ul>
      <div className="mt-3 flex flex-wrap items-center gap-4">
        {!finding.dismissed && next && (
          <Link href={next.href} className="text-accent hover:underline">
            {next.label}
          </Link>
        )}
        <LinkButton
          disabled={action.isPending}
          onClick={() => action.mutate({ key: finding.key, dismiss: !finding.dismissed })}
          className="text-small"
        >
          {finding.dismissed ? "Bring back" : "Dismiss"}
        </LinkButton>
        {action.isError && (
          <span role="alert" className="text-small text-bad">
            {messageOf(action.error)}
          </span>
        )}
      </div>
    </Card>
  );
}

function nextStep(finding: Finding): { href: string; label: string } | null {
  const charge = (index: number) => finding.charges[index] ?? finding.charges[0];
  switch (finding.kind) {
    case "unbilled":
      return finding.project_id
        ? { href: `/projects/${finding.project_id}`, label: "Open the project and issue its statement" }
        : null;
    case "double": {
      const second = charge(1);
      return second ? { href: `/transactions?charge=${second.id}`, label: "Open the second charge" } : null;
    }
    case "price": {
      const latest = charge(0);
      return latest ? { href: `/transactions?charge=${latest.id}`, label: "Open the latest charge" } : null;
    }
    case "overlap": {
      const cheaper = charge(1);
      return cheaper
        ? { href: `/transactions?charge=${cheaper.id}`, label: `Review ${finding.vendor_names[1] ?? "the other tool"}` }
        : null;
    }
  }
}
