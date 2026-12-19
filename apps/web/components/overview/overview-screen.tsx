"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { cn } from "@/components/ui/cn";
import { SelectField } from "@/components/ui/field";
import { projectColor } from "@/components/ui/project-color";
import { Loading, Message, PageHead, Skeleton } from "@/components/ui/states";
import { messageOf } from "@/lib/api/errors";
import { formatMoney, formatRounded } from "@/lib/money";
import { useMoneyFinder } from "@/lib/money-finder";
import { useOrganization } from "@/lib/organization";
import {
  comparison,
  headline,
  needHref,
  needsLine,
  previousMonth,
  useOverview,
  type Overview,
} from "@/lib/overview";
import { accepted } from "@/lib/photo";
import { useUploads } from "@/lib/uploads";
import { formatMonth, plural } from "@/lib/words";
import { RunningChart } from "./running-chart";

export function OverviewScreen({ month }: { month: string | null }) {
  const { role, name } = useOrganization();
  if (role !== "owner") {
    return (
      <>
        <PageHead title={name} />
        <Message
          title="Only owners can see the Overview."
          detail="You can still add receipts and follow them in your Inbox."
          action={
            <Link href="/inbox" className="text-accent hover:underline">
              Go to the Inbox
            </Link>
          }
        />
      </>
    );
  }
  return <OwnerOverview month={month} />;
}

function OwnerOverview({ month }: { month: string | null }) {
  const overview = useOverview(month);
  const { name } = useOrganization();
  const data = overview.data;

  if (overview.isPending) {
    return (
      <Loading label="Loading the Overview">
        <Skeleton className="mb-7 h-[70px] max-w-[560px]" />
        <Skeleton className="mb-2.5 h-[96px]" />
        <Skeleton className="mb-2.5 h-[300px]" />
        <div className="grid gap-2.5 min-[761px]:grid-cols-2">
          <Skeleton className="h-[220px]" />
          <Skeleton className="h-[220px]" />
        </div>
      </Loading>
    );
  }
  if (!data) {
    return (
      <Message
        alert
        title={messageOf(overview.error)}
        action={
          <Button busy={overview.isFetching} onClick={() => overview.refetch()}>
            Try again
          </Button>
        }
      />
    );
  }
  const current = data.month === data.months[0] && data.running.length < daysIn(data.month);
  return (
    <>
      <PageHead
        title={headline(name, data, current)}
        detail={needsLine(data)}
        actions={<MonthSwitcher overview={data} />}
      />
      <DropArea />
      <SoFar overview={data} current={current} />
      <Recover />
      <div className="mt-2.5 grid gap-2.5 min-[761px]:grid-cols-2">
        <NeedsYou overview={data} />
        <Projects overview={data} />
      </div>
    </>
  );
}

const daysIn = (first: string) => {
  const [year, month] = first.split("-").map(Number) as [number, number];
  return new Date(Date.UTC(year, month, 0)).getUTCDate();
};

function MonthSwitcher({ overview }: { overview: Overview }) {
  const router = useRouter();
  if (overview.months.length < 2) return null;
  return (
    <SelectField
      label="Month"
      className="w-48"
      value={overview.month}
      onChange={(event) => router.push(`/?month=${event.target.value}`)}
    >
      {overview.months.map((first) => (
        <option key={first} value={first}>
          {formatMonth(first)}
        </option>
      ))}
    </SelectField>
  );
}

/** Drop receipts anywhere on it. They upload in the background and show up in the Inbox. */
function DropArea() {
  const { uploads, add } = useUploads();
  const [over, setOver] = useState(false);
  const picker = useRef<HTMLInputElement>(null);
  const sending = uploads.filter((upload) =>
    ["waiting", "sending", "checking"].includes(upload.state),
  ).length;
  const failed = uploads.filter((upload) => upload.state === "failed").length;
  const take = (files: FileList | null) => {
    if (files?.length) add(files, null);
  };

  return (
    <div
      onDragOver={(event) => {
        event.preventDefault();
        setOver(true);
      }}
      onDragLeave={() => setOver(false)}
      onDrop={(event) => {
        event.preventDefault();
        setOver(false);
        take(event.dataTransfer.files);
      }}
      className={cn(
        "mb-2.5 flex flex-wrap items-center gap-3 rounded-box border bg-sheet p-3 shadow-box transition-colors",
        over ? "border-mark" : "border-line-strong",
      )}
    >
      <p className="min-w-[200px] flex-1 px-1 text-ink-3">
        {over ? "Let go to add them." : "Drop receipts here, or add them from your computer."}
      </p>
      <span aria-live="polite" className="text-small text-ink-2">
        {sending > 0 && `Sending ${plural(sending, "file")}…`}
        {sending === 0 && failed > 0 && (
          <Link href="/inbox" className="text-accent hover:underline">
            {plural(failed, "file")} didn&rsquo;t upload. See the Inbox.
          </Link>
        )}
        {sending === 0 && failed === 0 && uploads.some((upload) => upload.state === "added") && (
          <Link href="/inbox" className="text-accent hover:underline">
            Added. Open the Inbox
          </Link>
        )}
      </span>
      <Button onClick={() => picker.current?.click()}>Add receipt</Button>
      <input
        ref={picker}
        type="file"
        multiple
        accept={accepted(false)}
        aria-label="Receipt files"
        className="sr-only"
        tabIndex={-1}
        onChange={(event) => {
          take(event.target.files);
          event.target.value = "";
        }}
      />
    </div>
  );
}

function SoFar({ overview, current }: { overview: Overview; current: boolean }) {
  const { base_currency: currency } = useOrganization();
  const thisName = formatMonth(overview.month).split(" ")[0] ?? "";
  const lastName = formatMonth(previousMonth(overview.month)).split(" ")[0] ?? "";
  const compared = comparison(overview, currency);
  const empty =
    overview.running.every((value) => value === 0) && overview.last_month.every((value) => value === 0);
  return (
    <Card>
      <div className="mb-3 flex flex-wrap items-baseline justify-between gap-3">
        <h2 className="text-heading">
          {thisName} {current ? "so far" : "day by day"}{" "}
          {compared && <span className="font-normal text-ink-2">{compared}</span>}
        </h2>
        {!empty && (
          <div className="flex gap-4 text-small whitespace-nowrap text-ink-2">
            <span className="flex items-center gap-1.5">
              <i aria-hidden className="inline-block h-0.5 w-3.5 bg-mark" />
              {thisName}
            </span>
            <span className="flex items-center gap-1.5">
              <i aria-hidden className="inline-block h-0 w-3.5 border-t-[1.5px] border-dashed border-ink-3" />
              {lastName}
            </span>
          </div>
        )}
      </div>
      {empty ? (
        <p className="py-6 text-ink-2">
          No bank charges in {formatMonth(overview.month)} yet.{" "}
          <Link href="/transactions?import=1" className="text-accent hover:underline">
            Import a statement
          </Link>{" "}
          to see spending day by day.
        </p>
      ) : (
        <RunningChart
          running={overview.running}
          lastMonth={overview.last_month}
          days={daysIn(overview.month)}
          currency={currency}
          thisName={thisName}
          lastName={lastName}
        />
      )}
    </Card>
  );
}

/** Money Finder in one line. Quiet when there is nothing to recover, gone if it fails. */
function Recover() {
  const finder = useMoneyFinder();
  const data = finder.data;
  if (finder.isPending) return <Skeleton className="mt-2.5 h-[76px]" />;
  if (!data) return null;
  const certain = data.certain_total.amount_minor;
  const checking = data.checking_total.amount_minor;
  const total = certain + checking;
  return (
    <Card className="mt-2.5">
      <Link href="/money-finder" className="group flex flex-wrap items-baseline justify-between gap-3">
        <span>
          <span className="block text-heading decoration-line-strong underline-offset-3 group-hover:underline">
            {total > 0
              ? `You could recover ${formatRounded({ ...data.certain_total, amount_minor: total })}`
              : "Money Finder found nothing to recover"}
          </span>
          <span className="block text-small text-ink-2">
            {total > 0
              ? [
                  certain > 0 && `${formatRounded(data.certain_total)} for certain`,
                  checking > 0 && `${formatRounded(data.checking_total)} worth checking`,
                ]
                  .filter(Boolean)
                  .join(" · ")
              : "It looks again whenever charges or statements change."}
          </span>
        </span>
        <span className="text-accent">Open Money Finder</span>
      </Link>
    </Card>
  );
}

function NeedsYou({ overview }: { overview: Overview }) {
  const more = overview.needs_count - overview.needs.length;
  return (
    <Card>
      <h2 className="mb-3 text-heading">Needs you</h2>
      {overview.needs.length === 0 ? (
        <p className="text-ink-2">Nothing left to review.</p>
      ) : (
        <ul>
          {overview.needs.map((need) => (
            <li key={need.id} className="border-t border-line first:border-t-0">
              <Link href={needHref(need)} className="group flex items-center gap-3 py-2.5">
                <span className="min-w-0 flex-1">
                  <span className="block truncate decoration-line-strong underline-offset-3 group-hover:underline">
                    {need.title}
                  </span>
                  <span className="block truncate text-small text-ink-2">{need.detail}</span>
                </span>
                {need.amount && <span className="tabular-nums">{formatMoney(need.amount)}</span>}
              </Link>
            </li>
          ))}
        </ul>
      )}
      {more > 0 && (
        <p className="mt-2 text-small text-ink-2">
          And {more.toLocaleString("en-US")} more.{" "}
          <Link href="/inbox" className="text-accent hover:underline">
            Inbox
          </Link>{" "}
          ·{" "}
          <Link href="/transactions" className="text-accent hover:underline">
            Transactions
          </Link>
        </p>
      )}
    </Card>
  );
}

function Projects({ overview }: { overview: Overview }) {
  return (
    <Card>
      <div className="mb-3 flex items-baseline justify-between gap-3">
        <h2 className="text-heading">Projects</h2>
        <Link href="/projects" className="text-accent hover:underline">
          All projects
        </Link>
      </div>
      {overview.projects.length === 0 ? (
        <p className="text-ink-2">
          No projects yet.{" "}
          <Link href="/projects?new=1" className="text-accent hover:underline">
            Add one
          </Link>{" "}
          for each client job, so costs can be split.
        </p>
      ) : (
        <ul>
          {overview.projects.map((project) => {
            const budget = project.budget?.amount_minor ?? 0;
            const share =
              budget > 0 ? Math.min(100, (Math.max(0, project.spent.amount_minor) * 100) / budget) : 0;
            const over = budget > 0 && project.spent.amount_minor > budget;
            return (
              <li key={project.id} className="border-t border-line first:border-t-0">
                <Link href={`/projects/${project.id}`} className="group block py-2.5">
                  <span className="mb-[7px] flex justify-between gap-3">
                    <span className="truncate decoration-line-strong underline-offset-3 group-hover:underline">
                      {project.name}
                    </span>
                    <span className="tabular-nums whitespace-nowrap">
                      {formatRounded(project.spent)}{" "}
                      <span className="text-ink-2">
                        {project.budget ? `of ${formatRounded(project.budget)}` : "no budget"}
                      </span>
                    </span>
                  </span>
                  {budget > 0 && (
                    <span
                      role="meter"
                      aria-valuemin={0}
                      aria-valuemax={100}
                      aria-valuenow={Math.round(share)}
                      aria-label={`${project.name}: ${Math.round((project.spent.amount_minor * 100) / budget)}% of the budget`}
                      className="block h-1.5 overflow-hidden rounded-[3px] bg-hover"
                    >
                      <span
                        className={cn(
                          "block h-full rounded-[2px]",
                          over ? "bg-bad" : projectColor(project.color_slot),
                        )}
                        style={{ width: `${share}%` }}
                      />
                    </span>
                  )}
                  {over && <span className="mt-1 block text-small text-bad">Over budget</span>}
                </Link>
              </li>
            );
          })}
        </ul>
      )}
      {overview.unassigned.amount_minor !== 0 && (
        <Link href="/transactions" className="group flex items-center border-t border-line py-2.5">
          <span className="flex-1 text-small text-ink-2 group-hover:underline">Not assigned yet</span>
          <span className="tabular-nums text-ink-2">{formatRounded(overview.unassigned)}</span>
        </Link>
      )}
    </Card>
  );
}
