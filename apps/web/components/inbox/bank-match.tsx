"use client";

import Link from "next/link";
import { useDeferredValue, useState } from "react";
import { RatesDialog } from "@/components/transactions/rates-dialog";
import { Button, buttonClass, LinkButton } from "@/components/ui/button";
import { Note } from "@/components/ui/note";
import { Loading, Skeleton } from "@/components/ui/states";
import { useToast } from "@/components/ui/toast";
import type { InboxDocument, Match, Receipt, ReceiptMatch } from "@/lib/api/client";
import { messageOf } from "@/lib/api/errors";
import { useCandidates, useDecideMatch } from "@/lib/bank";
import { matchText, missingRateWords } from "@/lib/bank-words";
import { formatMoney } from "@/lib/money";
import { useOrganization } from "@/lib/organization";
import { formatDay } from "@/lib/words";

type Props = { receipt: Receipt; bank: ReceiptMatch; unsure: InboxDocument["unsure"]; suspected: boolean };

/** The bank charge behind a receipt, and why. A person confirms it; nothing here does it alone. */
export function BankMatch({ receipt, bank, unsure, suspected }: Props) {
  const { role } = useOrganization();
  return (
    <section>
      <h2 className="mt-[22px] font-medium">Bank match</h2>
      {role === "owner" && bank.paid_in_cash ? null : role === "owner" ? (
        // Paid in cash: the note under this heading says so, and how to undo it.
        <OwnerMatch receipt={receipt} bank={bank} unsure={unsure} suspected={suspected} />
      ) : (
        <MemberMatch receipt={receipt} bank={bank} />
      )}
    </section>
  );
}

function MemberMatch({ receipt, bank }: Pick<Props, "receipt" | "bank">) {
  if (bank.match && receipt.total) {
    return <Note tone="good">{matchText(receipt.total, bank.match)}</Note>;
  }
  return (
    <Note>
      {bank.waiting
        ? "There may be a bank charge for this. An owner still has to confirm it."
        : "No bank charge yet."}
    </Note>
  );
}

const BLOCKS = { total: "total", currency: "currency", issued_on: "date" } as const;

function OwnerMatch({ receipt, bank, unsure, suspected }: Props) {
  const decide = useDecideMatch();
  const say = useToast();
  const [choosing, setChoosing] = useState(false);
  const [addingRate, setAddingRate] = useState(false);
  const { match, missing_rate: missing } = bank;
  const blocking = unsure.flatMap((name) => (name in BLOCKS ? [BLOCKS[name as keyof typeof BLOCKS]] : []));
  const blocked = blocking.length > 0;
  const own = { receipt_id: receipt.id, version: receipt.version };

  const run = (decision: Parameters<typeof decide.mutate>[0], done: string, undo?: () => void) =>
    decide.mutate(decision, {
      onSuccess: () => {
        say(done, undo);
        setChoosing(false);
      },
      onError: (error) => say(messageOf(error)),
    });
  const undo = (matchId: string, done: string) => run({ action: "undo", matchId }, done);
  const confirm = (chargeId: string) =>
    decide.mutate(
      { action: "confirm", body: { ...own, charge_id: chargeId } },
      {
        onSuccess: (document) => {
          const made = document.bank?.match;
          say("Confirmed the match", made ? () => undo(made.id, "Undid the match") : undefined);
          setChoosing(false);
        },
        onError: (error) => say(messageOf(error)),
      },
    );
  const reject = (chargeId: string) =>
    run({ action: "reject", body: { ...own, charge_ids: [chargeId] } }, "Turned it down");

  if (suspected) {
    return <Note>Settle the possible duplicate first. Then this is compared with the bank.</Note>;
  }
  if (!receipt.total || !receipt.issued_on) {
    return <Note>A date and a total are needed before this can be compared with the bank.</Note>;
  }
  const total = receipt.total;

  return (
    <>
      {match ? (
        <Found
          match={match}
          text={matchText(total, match)}
          busy={decide.isPending}
          blocked={blocked}
          confirm={() => confirm(match.charge.id)}
          reject={() => reject(match.charge.id)}
          undo={() => undo(match.id, "Undid the match")}
        />
      ) : missing ? (
        <Note
          tone="bad"
          actions={
            <Button look="primary" onClick={() => setAddingRate(true)}>
              Add the rate
            </Button>
          }
        >
          {missingRateWords(missing)} So {missing.base} and {missing.quote} can&apos;t be compared, and
          nothing is guessed.
        </Note>
      ) : bank.bank_has_charges ? (
        <Note>No bank charge fits this receipt.</Note>
      ) : (
        <Note
          actions={
            <Link href="/transactions" className={buttonClass()}>
              Go to Transactions
            </Link>
          }
        >
          No bank charges yet. Import a statement, and this receipt is compared with it.
        </Note>
      )}
      {match?.state === "proposed" && blocked && (
        <p className="mt-1.5 text-small text-ink-2">
          Check the {new Intl.ListFormat("en-GB").format(blocking)} above before you confirm.
        </p>
      )}
      {match?.state !== "confirmed" && bank.bank_has_charges && (
        <div className="mt-2">
          <LinkButton
            className="text-small"
            aria-expanded={choosing}
            onClick={() => setChoosing((last) => !last)}
          >
            {choosing ? "Hide other charges" : "Choose another charge"}
            {!choosing && bank.turned_down > 0 && `, ${bank.turned_down} turned down`}
          </LinkButton>
          {choosing && (
            <Others
              receipt={receipt}
              proposed={match?.charge.id}
              busy={decide.isPending}
              blocked={blocked}
              confirm={confirm}
              bringBack={(id) => undo(id, "Brought it back")}
            />
          )}
        </div>
      )}
      {addingRate && missing && <RatesDialog missing={missing} onClose={() => setAddingRate(false)} />}
    </>
  );
}

type FoundProps = {
  match: Match;
  text: string;
  busy: boolean;
  blocked: boolean;
  confirm: () => void;
  reject: () => void;
  undo: () => void;
};

function Found({ match, text, busy, blocked, confirm, reject, undo }: FoundProps) {
  const confirmed = match.state === "confirmed";
  return (
    <Note
      tone={confirmed ? "good" : "plain"}
      actions={
        confirmed ? (
          <Button busy={busy} onClick={undo}>
            Undo the match
          </Button>
        ) : (
          <>
            <Button look="primary" busy={busy} disabled={blocked} onClick={confirm}>
              Confirm match
            </Button>
            <Button busy={busy} onClick={reject}>
              Not this charge
            </Button>
          </>
        )
      }
    >
      <Link
        href={{ pathname: "/transactions", query: { charge: match.charge.id } }}
        className="block truncate underline-offset-3 hover:underline"
      >
        {match.charge.description}
      </Link>
      <span className="text-ink-2">{text}</span>
      {!confirmed && !match.reasons.confident && (
        <span className="block text-ink-2">Look closely: it is likely, but not certain.</span>
      )}
    </Note>
  );
}

type OthersProps = {
  receipt: Receipt;
  proposed?: string;
  busy: boolean;
  blocked: boolean;
  confirm: (chargeId: string) => void;
  bringBack: (matchId: string) => void;
};

/** Charges near the receipt's date, or any unmatched one that is searched for. */
function Others({ receipt, proposed, busy, blocked, confirm, bringBack }: OthersProps) {
  const [search, setSearch] = useState("");
  const q = useDeferredValue(search.trim());
  const found = useCandidates(receipt.id, q);
  const items = found.data?.items.filter(({ charge }) => charge.id !== proposed) ?? [];
  const total = receipt.total!;
  return (
    <div className="mt-2 rounded-card border border-line p-3">
      <input
        type="search"
        value={search}
        onChange={(event) => setSearch(event.target.value)}
        aria-label="Search unmatched charges"
        placeholder="Search by bank text or amount"
        maxLength={100}
        className="min-h-[34px] w-full rounded-card border border-line-strong bg-sheet px-2.5 max-[760px]:min-h-10"
      />
      {found.isPending ? (
        <Loading label="Loading charges">
          <Skeleton className="mt-2 h-20" />
        </Loading>
      ) : found.isError ? (
        <p role="alert" className="mt-2 text-small text-bad">
          {messageOf(found.error)}
        </p>
      ) : (
        <ul className="divide-y divide-line">
          {items.map(({ charge, reasons }) => (
            <li key={charge.id} className="py-2.5 text-small">
              <div className="flex items-baseline justify-between gap-2">
                <span className="min-w-0 truncate">{charge.description}</span>
                <span className="whitespace-nowrap tabular-nums">{formatMoney(charge.amount)}</span>
              </div>
              <p className="text-ink-2">{matchText(total, { charge, reasons })}</p>
              {reasons.amount !== "no_rate" && (
                <LinkButton disabled={busy || blocked} onClick={() => confirm(charge.id)}>
                  Use this charge
                </LinkButton>
              )}
            </li>
          ))}
          {items.length === 0 && (
            <li className="py-2.5 text-small text-ink-2">
              {q ? "No unmatched charge has that." : "No other charge is near this date."}
            </li>
          )}
        </ul>
      )}
      {(found.data?.turned_down.length ?? 0) > 0 && (
        <>
          <h3 className="mt-2 text-small text-ink-3">Turned down</h3>
          <ul className="divide-y divide-line">
            {found.data!.turned_down.map(({ id, charge }) => (
              <li key={id} className="flex items-baseline justify-between gap-2 py-2 text-small">
                <span className="min-w-0 truncate">
                  {charge.description}, {formatDay(charge.posted_on)}
                </span>
                <LinkButton disabled={busy} onClick={() => bringBack(id)}>
                  Bring back
                </LinkButton>
              </li>
            ))}
          </ul>
        </>
      )}
    </div>
  );
}
