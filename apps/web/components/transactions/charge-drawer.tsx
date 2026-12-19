"use client";

import Link from "next/link";
import { ChargeSplit } from "@/components/splits/charge-split";
import { Button, buttonClass } from "@/components/ui/button";
import { Note } from "@/components/ui/note";
import { Drawer } from "@/components/ui/overlay";
import { Loading, Message, Skeleton } from "@/components/ui/states";
import type { ChargeDetail } from "@/lib/api/client";
import { hasCode, messageOf } from "@/lib/api/errors";
import { useCharge } from "@/lib/bank";
import { accountWords, rateWords } from "@/lib/bank-words";
import { RateField } from "./rate-field";
import { formatMoney } from "@/lib/money";
import { useOrganization } from "@/lib/organization";
import { formatDate, formatDay } from "@/lib/words";
import { Status } from "./transactions-screen";

export function ChargeDrawer({ chargeId, onClose }: { chargeId: string; onClose: () => void }) {
  const charge = useCharge(chargeId);
  const gone = hasCode(charge.error, "not_found") || hasCode(charge.error, "invalid");
  const title = charge.data ? (charge.data.vendor_name ?? charge.data.description) : "Charge";
  return (
    <Drawer
      open
      onClose={onClose}
      title={title}
      detail={charge.data && formatMoney(charge.data.booked ?? charge.data.amount)}
    >
      {charge.data ? (
        <Detail charge={charge.data} />
      ) : charge.isError ? (
        <Message
          alert
          title={messageOf(charge.error)}
          action={
            gone ? (
              <Button onClick={onClose}>Back to transactions</Button>
            ) : (
              <Button busy={charge.isFetching} onClick={() => charge.refetch()}>
                Try again
              </Button>
            )
          }
        />
      ) : (
        <Loading label="Loading the charge">
          <Skeleton className="h-72" />
        </Loading>
      )}
    </Drawer>
  );
}

function Detail({ charge }: { charge: ChargeDetail }) {
  const { timezone, base_currency, role } = useOrganization();
  const { rate, fee, booked, amount, posted_on } = charge;
  const facts: [string, string][] = [
    ["Date", formatDay(posted_on)],
    ["Bank text", charge.description],
    ["Account", accountWords(charge.account)],
    ["Bank charge", formatMoney(amount)],
  ];
  if (amount.currency !== base_currency) {
    facts.push(["Booked at", booked ? formatMoney(booked) : "Waiting for a rate"]);
  }
  if (rate) facts.push(["Rate", `${rateWords(rate)}, from ${formatDay(rate.on)}. ${rate.source}`]);
  if (fee) facts.push(["Card fee", formatMoney(fee)]);
  if (charge.imported_at) facts.push(["Imported", formatDate(charge.imported_at, timezone)]);

  return (
    <>
      <Status charge={charge} />
      <dl className="mt-3 divide-y divide-line">
        {facts.map(([label, value]) => (
          <div key={label} className="grid grid-cols-[104px_minmax(0,1fr)] gap-2 py-[7px]">
            <dt className="text-ink-2">{label}</dt>
            <dd className="wrap-anywhere tabular-nums">{value}</dd>
          </div>
        ))}
      </dl>
      {!booked &&
        (role === "owner" ? (
          <RateField
            missing={{
              base: amount.currency,
              quote: base_currency,
              dates: [posted_on],
            }}
            detail="The rate service has no rate for this date. Until there is one, this charge is left out of every total."
          />
        ) : (
          <Note tone="bad">
            The rate service has no rate for this date. Until an owner types one, this charge is left out of
            every total.
          </Note>
        ))}
      <ChargeSplit charge={charge} />
      <h3 className="mt-[22px] mb-2 font-medium">Receipt</h3>
      {charge.receipts.length === 0 ? (
        <Note
          actions={
            <Link href="/inbox" className={buttonClass()}>
              Go to the Inbox
            </Link>
          }
        >
          No receipt fits this charge yet. Add it in the Inbox, and it is compared by itself.
        </Note>
      ) : (
        charge.receipts.map((receipt) => (
          <Note
            key={receipt.document_id}
            tone={receipt.state === "confirmed" ? "good" : "plain"}
            actions={
              <Link
                href={{
                  pathname: "/inbox",
                  query: { receipt: receipt.document_id },
                }}
                className={buttonClass(receipt.state === "confirmed" ? "secondary" : "primary")}
              >
                {receipt.state === "confirmed" ? "Open the receipt" : "Review in the Inbox"}
              </Link>
            }
          >
            {receipt.vendor_name ?? "A receipt"}
            {receipt.total && `, ${formatMoney(receipt.total)}`}
            {receipt.state === "confirmed" ? "." : ". It looks like the one, but nobody has confirmed it."}
          </Note>
        ))
      )}
    </>
  );
}
