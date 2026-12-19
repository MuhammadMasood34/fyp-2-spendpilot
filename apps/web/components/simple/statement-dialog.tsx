"use client";

import { useId, useState, type FormEvent } from "react";
import { Button, LinkButton } from "@/components/ui/button";
import { cn } from "@/components/ui/cn";
import { FormError, SelectField, TextField } from "@/components/ui/field";
import { Note } from "@/components/ui/note";
import { Dialog } from "@/components/ui/overlay";
import { Loading, Skeleton } from "@/components/ui/states";
import { useToast } from "@/components/ui/toast";
import type { Account, StatementMapping, StatementPreview } from "@/lib/api/client";
import { messageOf } from "@/lib/api/errors";
import { useAccounts, useCreateAccount, useImportStatement, usePreviewStatement } from "@/lib/bank";
import { accountWords, PROBLEM_WORDS } from "@/lib/bank-words";
import { CURRENCIES, formatMoney, type Currency } from "@/lib/money";
import { formatDay, plural } from "@/lib/words";

/** Account, file, a look at what would happen, then the import. Nothing is saved before that. */
export function ImportDialog({ open, onClose }: { open: boolean; onClose: () => void }) {
  return (
    <Dialog
      open={open}
      onClose={onClose}
      wide
      title="Upload your bank statement"
      detail="Download it from your bank as a CSV file. We compare it with your receipts and show what’s missing."
    >
      <Steps onClose={onClose} />
    </Dialog>
  );
}

function Steps({ onClose }: { onClose: () => void }) {
  const accounts = useAccounts();
  const [chosen, setChosen] = useState<string | null>(null);
  const banks = (accounts.data ?? []).filter((account) => account.kind === "bank");
  const accountId = chosen ?? banks[0]?.id ?? "";
  const [creating, setCreating] = useState(false);
  const [file, setFile] = useState<File | null>(null);
  const look = usePreviewStatement();
  const bringIn = useImportStatement();
  const say = useToast();

  if (accounts.isPending) {
    return (
      <Loading label="Loading accounts">
        <Skeleton className="h-32" />
      </Loading>
    );
  }
  if (!accounts.data) {
    return (
      <div className="grid justify-items-start gap-3">
        <FormError>{messageOf(accounts.error)}</FormError>
        <Button busy={accounts.isFetching} onClick={() => accounts.refetch()}>
          Try again
        </Button>
      </div>
    );
  }
  if (creating || banks.length === 0) {
    return (
      <NewAccount
        first={banks.length === 0}
        onCancel={() => setCreating(false)}
        onMade={(account) => {
          setChosen(account.id);
          setCreating(false);
        }}
      />
    );
  }

  const preview = (next: File, mapping: StatementMapping | null, account = accountId) =>
    look.mutate({ accountId: account, file: next, mapping });

  async function save(seen: StatementPreview) {
    try {
      const result = await bringIn.mutateAsync({
        accountId,
        file: file!,
        mapping: seen.mapping,
      });
      say(result.new ? `Added ${plural(result.new, "bank payment")}` : "This statement is already here. Nothing new to add.");
      onClose();
    } catch {
      // The message is shown next to the button.
    }
  }

  return (
    <div className="grid gap-4">
      <div className="flex flex-wrap items-end gap-2">
        <div className="min-w-0 flex-1">
          <SelectField
            label="Account"
            value={accountId}
            onChange={(event) => {
              setChosen(event.target.value);
              if (file) preview(file, null, event.target.value);
            }}
          >
            {banks.map((account) => (
              <option key={account.id} value={account.id}>
                {accountWords(account)}, {account.currency}
              </option>
            ))}
          </SelectField>
        </div>
        <Button onClick={() => setCreating(true)}>New account</Button>
      </div>
      <TextField
        label="Statement"
        type="file"
        accept=".csv,text/csv,text/plain"
        className="py-1.5"
        onChange={(event) => {
          const next = event.target.files?.[0] ?? null;
          setFile(next);
          bringIn.reset();
          if (next) preview(next, null);
          else look.reset();
        }}
      />
      {look.isPending && !look.data && (
        <Loading label="Reading the file">
          <Skeleton className="h-44" />
        </Loading>
      )}
      {look.isError && <FormError>{messageOf(look.error)}</FormError>}
      {look.data && file && (
        <Preview
          seen={look.data}
          busy={look.isPending || bringIn.isPending}
          error={bringIn.isError ? messageOf(bringIn.error) : ""}
          change={(mapping) => preview(file, mapping)}
          save={() => void save(look.data)}
        />
      )}
    </div>
  );
}

function NewAccount({
  first,
  onCancel,
  onMade,
}: {
  first: boolean;
  onCancel: () => void;
  onMade: (account: Account) => void;
}) {
  const create = useCreateAccount();
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const last4 = String(form.get("last4")).trim();
    try {
      onMade(
        await create.mutateAsync({
          name: String(form.get("name")),
          currency: form.get("currency") as Currency,
          last4: last4 || null,
        }),
      );
    } catch {
      // The message is shown below.
    }
  }
  return (
    <form onSubmit={submit} className="grid gap-4">
      {first && <p className="text-ink-2">First, which account or card is the statement from?</p>}
      <TextField label="Name" name="name" required maxLength={120} placeholder="Company card" />
      <SelectField label="Currency of the account" name="currency" defaultValue="PKR">
        {Object.entries(CURRENCIES).map(([code, { name }]) => (
          <option key={code} value={code}>
            {code}, {name}
          </option>
        ))}
      </SelectField>
      <TextField
        label="Last four digits"
        name="last4"
        inputMode="numeric"
        pattern="\d{4}"
        maxLength={4}
        hint="Optional. Never enter the full number."
      />
      {create.isError && <FormError>{messageOf(create.error)}</FormError>}
      <div className="flex gap-2">
        <Button type="submit" look="primary" busy={create.isPending}>
          Add account
        </Button>
        {!first && <Button onClick={onCancel}>Cancel</Button>}
      </div>
    </form>
  );
}

type PreviewProps = {
  seen: StatementPreview;
  busy: boolean;
  error: string;
  change: (mapping: StatementMapping) => void;
  save: () => void;
};

function Preview({ seen, busy, error, change, save }: PreviewProps) {
  const { mapping, questions } = seen;
  const asked = questions.length > 0;
  const [open, setOpen] = useState(false);
  return (
    <div className={cn("grid gap-4", busy && "opacity-60")} aria-busy={busy}>
      {questions.includes("date_order") && seen.date_choice && (
        <Note
          tone="bad"
          actions={
            <>
              <Button busy={busy} onClick={() => change({ ...mapping, date_order: "day_first" })}>
                {formatDay(seen.date_choice.day_first)}
              </Button>
              <Button busy={busy} onClick={() => change({ ...mapping, date_order: "month_first" })}>
                {formatDay(seen.date_choice.month_first)}
              </Button>
            </>
          }
        >
          The dates in this file could be read two ways. Which day is {seen.date_choice.text}?
        </Note>
      )}
      {questions.includes("money_out") && (
        <Note
          tone="bad"
          actions={
            <>
              <Button busy={busy} onClick={() => change({ ...mapping, money_out: "minus" })}>
                With a minus, such as -500
              </Button>
              <Button busy={busy} onClick={() => change({ ...mapping, money_out: "plus" })}>
                Without one, such as 500
              </Button>
            </>
          }
        >
          This file has one amount column. How does it write money that you spent?
        </Note>
      )}
      {questions.includes("columns") && (
        <Note tone="bad">We couldn&apos;t tell which column is which. Choose them below.</Note>
      )}

      {!asked && <Counts seen={seen} />}

      {open || questions.includes("columns") ? (
        <Columns seen={seen} change={change} busy={busy} />
      ) : (
        <div className="text-small text-ink-2">
          {seen.remembered ? "Read like last time. " : ""}
          {!asked && dateWords(seen)}
          <LinkButton onClick={() => setOpen(true)}>Change how the columns are read</LinkButton>
        </div>
      )}

      {!asked && <Lines seen={seen} />}
      {error && <FormError>{error}</FormError>}
      {!asked && (
        <div className="sticky -bottom-6 -mx-6 -mb-6 flex items-center gap-3 border-t border-line bg-page px-6 py-3">
          <Button look="primary" busy={busy} disabled={seen.new === 0} onClick={save}>
            {seen.new === 0 ? "Nothing new to add" : `Add ${plural(seen.new, "bank payment")}`}
          </Button>
          {seen.unreadable > 0 && seen.new > 0 && (
            <span className="text-small text-ink-2">
              {plural(seen.unreadable, "row")} can&apos;t be read and will be left out.
            </span>
          )}
        </div>
      )}
    </div>
  );
}

function dateWords({ mapping, dates_disagree }: StatementPreview): string {
  const order = mapping.date_order === "month_first" ? "the month first" : "the day first";
  if (dates_disagree) return `Most dates have ${order}, but not all of them. `;
  return `Dates have ${order}. `;
}

const Counts = ({ seen }: { seen: StatementPreview }) => (
  <dl className="grid grid-cols-3 rounded-card border border-line">
    {[
      ["New", seen.new],
      ["Already imported", seen.already_imported],
      ["Can't be read", seen.unreadable],
    ].map(([label, count], place) => (
      <div key={label} className={cn("px-3.5 py-2.5", place > 0 && "border-l border-line")}>
        <dt className="text-small text-ink-2">{label}</dt>
        <dd className="text-figure tabular-nums">{count}</dd>
      </div>
    ))}
  </dl>
);

const FIRST = 6;

function Lines({ seen }: { seen: StatementPreview }) {
  const [all, setAll] = useState(false);
  const bad = seen.lines.filter((line) => line.problem);
  const good = seen.lines.filter((line) => !line.problem);
  const shown = all ? good : good.slice(0, FIRST);
  return (
    <>
      {bad.length > 0 && (
        <section>
          <h3 className="mb-1 font-medium">Can&apos;t be read</h3>
          <ul className="max-h-44 divide-y divide-line overflow-y-auto">
            {bad.map((line) => (
              <li key={line.line} className="py-1.5 text-small">
                <span className="text-bad">
                  Row {line.line}. {PROBLEM_WORDS[line.problem!]}
                </span>
                <span className="block truncate text-ink-2">{line.description}</span>
              </li>
            ))}
          </ul>
        </section>
      )}
      {good.length > 0 && (
        <section>
          <h3 className="mb-1 font-medium">What the rows say</h3>
          <ul className="max-h-72 divide-y divide-line overflow-y-auto">
            {shown.map((line) => (
              <li
                key={line.line}
                className={cn(
                  "grid grid-cols-[92px_minmax(0,1fr)_auto] gap-2 py-1.5 text-small",
                  line.already_imported && "text-ink-3",
                )}
              >
                <span className="whitespace-nowrap">{formatDay(line.posted_on!)}</span>
                <span className="truncate" title={line.description}>
                  {line.description}
                  {line.already_imported && ", already imported"}
                </span>
                <span className="tabular-nums">
                  {line.amount!.amount_minor < 0
                    ? `${formatMoney(line.amount!).replace("-", "")} back`
                    : formatMoney(line.amount!)}
                </span>
              </li>
            ))}
          </ul>
          {!all && good.length > FIRST && (
            <LinkButton className="mt-1 text-small" onClick={() => setAll(true)}>
              Show {good.length - FIRST} more
            </LinkButton>
          )}
        </section>
      )}
    </>
  );
}

type Columns = Pick<PreviewProps, "seen" | "change" | "busy">;

/** Which column is which. Every choice reads the file again, so the rows below are always true. */
function Columns({ seen, change, busy }: Columns) {
  const { mapping, titles, top } = seen;
  const split = useId();
  const [two, setTwo] = useState(mapping.amount === null);
  const set = (next: Partial<StatementMapping>) => change({ ...mapping, ...next });
  const column = (
    label: string,
    name: "date" | "description" | "debit" | "credit" | "amount" | "sign",
    more = {},
    none = "Choose",
    hint?: string,
  ) => (
    <SelectField
      label={label}
      hint={hint}
      disabled={busy}
      value={mapping[name] ?? ""}
      onChange={(event) =>
        set({
          [name]: event.target.value === "" ? null : Number(event.target.value),
          ...more,
        })
      }
    >
      <option value="">{none}</option>
      {titles.map((title, place) => (
        <option key={place} value={place}>
          {title || `Column ${place + 1}`}
        </option>
      ))}
    </SelectField>
  );
  return (
    <fieldset className="grid gap-3 rounded-card border border-line p-3.5">
      <legend className="px-1 font-medium">Columns</legend>
      <SelectField
        label="Row with the titles"
        disabled={busy}
        value={mapping.header_row}
        onChange={(event) =>
          change({
            header_row: Number(event.target.value),
            date: null,
            description: null,
            debit: null,
            credit: null,
            amount: null,
            money_out: null,
            date_order: null,
            sign: null,
          })
        }
      >
        {top.map((row, place) => (
          <option key={place} value={place}>
            {place + 1}: {row.filter(Boolean).join(", ").slice(0, 70) || "empty"}
          </option>
        ))}
      </SelectField>
      <div className="grid gap-3 min-[761px]:grid-cols-2">
        {column("Date", "date", { date_order: null })}
        {column("Description", "description")}
      </div>
      <div role="radiogroup" aria-label="Amounts" className="flex flex-wrap gap-x-4 gap-y-1">
        {(
          [
            [true, "Money out and money in have their own columns"],
            [false, "One column has both"],
          ] as const
        ).map(([value, label]) => (
          <label key={label} className="flex items-center gap-2 max-[760px]:min-h-10">
            <input type="radio" name={split} checked={two === value} onChange={() => setTwo(value)} />
            {label}
          </label>
        ))}
      </div>
      <div className="grid gap-3 min-[761px]:grid-cols-2">
        {two ? (
          <>
            {column("Money out", "debit", {
              amount: null,
              money_out: null,
              sign: null,
            })}
            {column("Money in", "credit", {
              amount: null,
              money_out: null,
              sign: null,
            })}
          </>
        ) : (
          <>
            {column("Amount", "amount", { debit: null, credit: null })}
            {column(
              "DR or CR",
              "sign",
              { money_out: null },
              "None",
              "A column that says DR or CR on each row. DR is money out.",
            )}
          </>
        )}
      </div>
    </fieldset>
  );
}
