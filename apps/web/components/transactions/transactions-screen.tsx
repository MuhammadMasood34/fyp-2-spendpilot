"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useDeferredValue, useState } from "react";
import { Button } from "@/components/ui/button";
import { Pill } from "@/components/ui/pill";
import { Loading, Message, PageHead, Skeleton } from "@/components/ui/states";
import { StatusDot } from "@/components/ui/status-dot";
import { SplitBar } from "@/components/ui/split-bar";
import { Table, Td, Th } from "@/components/ui/table";
import type { Charge, ChargeStatus } from "@/lib/api/client";
import { messageOf } from "@/lib/api/errors";
import { useCharges } from "@/lib/bank";
import { accountWords, CHARGE_WORDS, missingRateWords } from "@/lib/bank-words";
import { formatMoney, type Money } from "@/lib/money";
import { useOrganization } from "@/lib/organization";
import { formatDay, formatMonth, plural } from "@/lib/words";
import { ChargeDrawer } from "./charge-drawer";
import { AccountsDialog } from "./accounts-dialog";
import { ImportDialog } from "./import-dialog";
import { RateField } from "./rate-field";

export function TransactionsScreen({
  openCharge,
  startImport = false,
}: {
  openCharge: string | null;
  startImport?: boolean;
}) {
  const { role, name } = useOrganization();
  if (role !== "owner") {
    return (
      <>
        <PageHead title="Transactions" />
        <Message
          title="Only owners can see bank charges."
          detail={`You're a member of ${name}. Your own receipts show their bank charge in the Inbox once an owner confirms it.`}
        />
      </>
    );
  }
  return <OwnerTransactions openCharge={openCharge} startImport={startImport} />;
}

/** "14 charges, $1,795.26 in December." A charge without a rate is never counted as zero. */
function heading(data: { charges: number; booked: Money; waiting_for_rate: number }, month: string) {
  const when = month ? ` in ${formatMonth(month)}` : "";
  if (data.waiting_for_rate === data.charges) {
    return `${plural(data.charges, "charge")}${when}, all waiting for an exchange rate.`;
  }
  const valued = data.charges - data.waiting_for_rate;
  return `${plural(valued, "charge")}, ${formatMoney(data.booked)}${when}.`;
}

const FILTERS: [ChargeStatus | null, string][] = [
  [null, "All"],
  ["matched", "Matched"],
  ["to_confirm", "To review"],
  ["no_receipt", "No receipt"],
];

function OwnerTransactions({ openCharge, startImport }: { openCharge: string | null; startImport: boolean }) {
  const router = useRouter();
  const [status, setStatus] = useState<ChargeStatus | null>(null);
  const [month, setMonth] = useState("");
  const [search, setSearch] = useState("");
  const q = useDeferredValue(search.trim());
  const [importing, setImporting] = useState(startImport);
  const [accounts, setAccounts] = useState(false);
  const charges = useCharges({ status, q, month: month || null });
  const data = charges.data;
  const filtered = status !== null || q !== "" || month !== "";
  const nothingYet = data !== undefined && !filtered && data.charges === 0;
  const missing = data?.missing_rates[0];

  const importButton = (
    <Button look="primary" onClick={() => setImporting(true)}>
      Import statement
    </Button>
  );

  return (
    <>
      <PageHead
        title="Transactions"
        detail={
          data && !nothingYet
            ? [
                heading(data, month),
                data.waiting_for_rate > 0 && data.waiting_for_rate < data.charges
                  ? `${plural(data.waiting_for_rate, "more")} ${data.waiting_for_rate === 1 ? "is" : "are"} waiting for an exchange rate, so not in this total.`
                  : null,
              ]
                .filter(Boolean)
                .join(" ")
            : undefined
        }
        actions={
          !nothingYet && (
            <>
              <Button onClick={() => setAccounts(true)}>Accounts</Button>
              {importButton}
            </>
          )
        }
      />

      {missing && (
        <div className="mb-5 -mt-2">
          <RateField
            key={`${missing.base}-${missing.quote}-${missing.dates[0]}`}
            missing={missing}
            detail={`${missingRateWords(missing)} Until there is one, those charges have no value in ${missing.base === "PKR" || missing.quote === "PKR" ? "PKR" : missing.base}.`}
          />
        </div>
      )}

      {!nothingYet && (
        <div className="mb-3.5 flex flex-wrap items-center gap-1.5">
          <input
            type="search"
            value={search}
            onChange={(event) => setSearch(event.target.value)}
            placeholder="Search vendor or amount"
            aria-label="Search charges"
            maxLength={100}
            className="min-h-[34px] w-[220px] rounded-full border border-line-strong bg-sheet px-3.5 max-[760px]:min-h-10 max-[760px]:w-full"
          />
          <div role="group" aria-label="Which charges" className="flex flex-wrap gap-1.5">
            {FILTERS.map(([value, label]) => (
              <Pill key={label} pressed={status === value} onClick={() => setStatus(value)}>
                {label}
              </Pill>
            ))}
          </div>
          {(data?.months.length ?? 0) > 1 && (
            <select
              aria-label="Month"
              value={month}
              onChange={(event) => setMonth(event.target.value)}
              className="min-h-[34px] rounded-card border border-line-strong bg-sheet px-2 max-[760px]:min-h-10"
            >
              <option value="">All months</option>
              {data!.months.map((first) => (
                <option key={first} value={first}>
                  {formatMonth(first)}
                </option>
              ))}
            </select>
          )}
        </div>
      )}

      {charges.isPending ? (
        <Loading label="Loading charges">
          {[0, 1, 2, 3, 4, 5].map((row) => (
            <Skeleton key={row} className="mb-2.5 h-11" />
          ))}
        </Loading>
      ) : !data ? (
        <Message
          alert
          title={messageOf(charges.error)}
          action={
            <Button busy={charges.isFetching} onClick={() => charges.refetch()}>
              Try again
            </Button>
          }
        />
      ) : nothingYet ? (
        <Message
          title="No bank charges yet."
          detail="Import a statement as CSV. SpendPilot looks for the receipt behind each charge, and you confirm the matches."
          action={importButton}
        />
      ) : data.items.length === 0 ? (
        <Message title="No charges match these filters." />
      ) : (
        <ChargeTable charges={data.items} />
      )}

      {charges.hasNextPage && (
        <Button className="mt-4" busy={charges.isFetchingNextPage} onClick={() => charges.fetchNextPage()}>
          Show more
        </Button>
      )}

      <ImportDialog open={importing} onClose={() => setImporting(false)} />
      <AccountsDialog open={accounts} onClose={() => setAccounts(false)} />
      {openCharge && (
        <ChargeDrawer
          key={openCharge}
          chargeId={openCharge}
          onClose={() => router.replace("/transactions", { scroll: false })}
        />
      )}
    </>
  );
}

function ChargeTable({ charges }: { charges: Charge[] }) {
  return (
    <Table>
      <thead>
        <tr>
          <Th>Vendor</Th>
          <Th>Date</Th>
          <Th className="max-[1100px]:hidden">Projects</Th>
          <Th className="max-[760px]:hidden">Receipt</Th>
          <Th className="text-right">Amount</Th>
        </tr>
      </thead>
      <tbody>
        {charges.map((charge) => (
          <tr key={charge.id} className="relative hover:bg-hover">
            <Td>
              {/* The link covers its whole row, so the row can be pressed anywhere. */}
              <Link
                href={{
                  pathname: "/transactions",
                  query: { charge: charge.id },
                }}
                scroll={false}
                className="after:absolute after:inset-0"
              >
                {charge.vendor_name ?? charge.description}
              </Link>
              <span className="block text-small text-ink-2">
                {charge.vendor_name ? charge.description : accountWords(charge.account)}
              </span>
              <span className="min-[761px]:hidden">
                <Status charge={charge} />
              </span>
            </Td>
            <Td className="whitespace-nowrap">{formatDay(charge.posted_on)}</Td>
            <Td className="max-[1100px]:hidden">
              {charge.split.length > 0 ? (
                <span className="flex items-center gap-2 whitespace-nowrap">
                  <SplitBar
                    className="w-[72px] flex-none"
                    parts={charge.split.map((part) => ({
                      name: part.project_name,
                      colorSlot: part.color_slot,
                      shareBp: part.share_bp,
                    }))}
                  />
                  <span className="text-small text-ink-2">
                    {charge.split.length > 2
                      ? plural(charge.split.length, "project")
                      : charge.split.map((part) => part.project_name).join(", ")}
                  </span>
                </span>
              ) : (
                <span className="text-small text-ink-3">No project yet</span>
              )}
            </Td>
            <Td className="max-[760px]:hidden">
              <Status charge={charge} />
            </Td>
            <Td className="text-right whitespace-nowrap tabular-nums">
              {charge.booked ? formatMoney(charge.booked) : "No rate"}
              {charge.booked?.currency !== charge.amount.currency && (
                <span className="block text-small text-ink-2">{formatMoney(charge.amount)}</span>
              )}
            </Td>
          </tr>
        ))}
      </tbody>
    </Table>
  );
}

export function Status({ charge }: { charge: Pick<Charge, "status"> }) {
  const { text, tone } = CHARGE_WORDS[charge.status];
  return <StatusDot tone={tone}>{text}</StatusDot>;
}
