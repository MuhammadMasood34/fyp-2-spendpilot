"use client";

import { useId, useState, type ReactNode } from "react";
import { Button, LinkButton } from "@/components/ui/button";
import { cn } from "@/components/ui/cn";
import { Note } from "@/components/ui/note";
import { useToast } from "@/components/ui/toast";
import type { CheckedField, Receipt, ReceiptEdit } from "@/lib/api/client";
import { hasCode, messageOf } from "@/lib/api/errors";
import { useEditReceipt } from "@/lib/inbox";
import { DOUBT_WORDS } from "@/lib/inbox-words";
import { CURRENCIES, formatMoney, parseMoney, type Currency } from "@/lib/money";
import { ReceiptLines } from "./receipt-lines";
import { VendorField } from "./vendor-field";

type Change = Omit<ReceiptEdit, "version">;
export type Save = (change: Change, done: string) => Promise<void>;

export const inputClass = cn(
  "-ml-1.5 w-full min-w-0 rounded-[5px] border border-transparent bg-transparent px-1.5 py-0.5",
  "enabled:hover:border-line-strong enabled:hover:bg-sheet focus:border-line-strong focus:bg-sheet",
  "aria-invalid:border-bad max-[760px]:min-h-10",
);

export function ReceiptFields({ receipt, readOnly }: { receipt: Receipt; readOnly: boolean }) {
  const edit = useEditReceipt();
  const say = useToast();
  const { currency, fields, suggested_total, total } = receipt;

  const save: Save = async (change, done) => {
    try {
      await edit.mutateAsync({ receiptId: receipt.id, body: { version: receipt.version, ...change } });
      say(done);
    } catch (error) {
      if (hasCode(error, "stale_version")) edit.reset();
      throw error;
    }
  };
  const money = (text: string) => {
    const read = parseMoney(text, currency, { receipt: true });
    if (!read) throw new Error(`Enter an amount, such as ${formatMoney({ amount_minor: 120050, currency })}.`);
    return read;
  };
  const shared = { readOnly, busy: edit.isPending };

  return (
    <>
      {suggested_total && total && !readOnly && (
        <Note
          tone="bad"
          actions={
            <Button
              look="primary"
              busy={edit.isPending}
              onClick={() =>
                save({ total: suggested_total }, `Changed the total to ${formatMoney(suggested_total)}`).catch(
                  (error: unknown) => say(messageOf(error)),
                )
              }
            >
              Use {formatMoney(suggested_total)}
            </Button>
          }
        >
          The total reads {formatMoney(total)}, but the lines and tax add up to{" "}
          {formatMoney(suggested_total)}.
        </Note>
      )}
      <h2 className="mt-[22px] mb-2 font-medium">What it says</h2>
      <div className="divide-y divide-line">
        <VendorField receipt={receipt} readOnly={readOnly} />
        <FieldRow
          label="Date"
          type="date"
          value={receipt.issued_on ?? ""}
          field={fields.issued_on}
          save={(issued_on) => {
            if (!issued_on) throw new Error("Enter the date on the receipt.");
            return save({ issued_on }, "Saved the date");
          }}
          {...shared}
        />
        <FieldRow
          label="Currency"
          value={currency}
          field={fields.currency}
          options={Object.entries(CURRENCIES).map(([code, { name }]) => [code, `${code}, ${name}`])}
          save={(code) => save({ currency: code as Currency }, "Saved the currency")}
          {...shared}
        />
        <FieldRow
          label="Total"
          value={total ? formatMoney(total) : ""}
          field={fields.total}
          save={(text) => save({ total: money(text) }, "Saved the total")}
          {...shared}
        />
        <FieldRow
          label="Tax"
          value={formatMoney(receipt.tax)}
          field={fields.tax}
          save={(text) => save({ tax: money(text) }, "Saved the tax")}
          {...shared}
        />
        <FieldRow
          label="Number"
          value={receipt.invoice_number ?? ""}
          save={(invoice_number) => save({ invoice_number }, "Saved the number")}
          {...shared}
        />
      </div>
      <ReceiptLines key={receipt.version} receipt={receipt} save={save} {...shared} />
    </>
  );
}

type RowProps = {
  label: string;
  value: string;
  field?: CheckedField;
  type?: "text" | "date";
  options?: [value: string, label: string][];
  readOnly: boolean;
  busy: boolean;
  save: (value: string) => Promise<void>;
};

/** One value. Change it and press Enter or Save. An unsure one can also be confirmed as it is. */
function FieldRow({ label, value, field, type = "text", options, readOnly, busy, save }: RowProps) {
  // null means it shows what is saved, so a refresh never wipes what is being typed.
  const [draft, setDraft] = useState<string | null>(null);
  const [error, setError] = useState("");
  const id = useId();
  const changed = draft !== null && draft !== value;

  async function submit(next: string) {
    setError("");
    try {
      await save(next);
      setDraft(null);
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : messageOf(problem));
    }
  }

  const control = {
    id,
    value: draft ?? value,
    disabled: readOnly,
    "aria-invalid": error ? true : undefined,
    "aria-describedby": `${id}-why`,
    className: cn(inputClass, "tabular-nums"),
  };
  return (
    <form
      onSubmit={(event) => {
        event.preventDefault();
        if (changed) void submit(draft);
      }}
      onKeyDown={(event) => {
        if (event.key !== "Escape" || !changed) return;
        event.stopPropagation();
        setDraft(null);
        setError("");
      }}
      className="py-[7px]"
    >
      <Row htmlFor={id} label={label} end={changed ? <SaveButton busy={busy} /> : <State field={field} />}>
        {options ? (
          <select {...control} className={cn(control.className, "px-0.5")} onChange={(event) => setDraft(event.target.value)}>
            {options.map(([code, name]) => (
              <option key={code} value={code}>
                {name}
              </option>
            ))}
          </select>
        ) : (
          <input {...control} type={type} onChange={(event) => setDraft(event.target.value)} />
        )}
      </Row>
      <Why id={`${id}-why`} error={error} field={field}>
        {!readOnly && !changed && value !== "" && (
          <LinkButton disabled={busy} onClick={() => void submit(value)}>
            It&apos;s right
          </LinkButton>
        )}
      </Why>
    </form>
  );
}

export const Row = ({ htmlFor, label, end, children }: { htmlFor: string; label: string; end: ReactNode; children: ReactNode }) => (
  <div className="grid grid-cols-[104px_minmax(0,1fr)_auto] items-center gap-2">
    <label htmlFor={htmlFor} className="text-ink-2">
      {label}
    </label>
    {children}
    {end}
  </div>
);

export const SaveButton = ({ busy }: { busy: boolean }) => (
  <LinkButton type="submit" disabled={busy} className="text-small">
    Save
  </LinkButton>
);

/** Clear, unsure, or settled by a person. In words, never only in color. */
export function State({ field }: { field?: CheckedField }) {
  if (!field) return <span />;
  if (!field.clear) return <span className="text-small text-bad">Unsure</span>;
  return <span className="text-small text-ink-3">{field.by_person ? "Checked" : "Clear"}</span>;
}

/** Why it is unsure, and what the receipt says in its own words. */
export function Why({ id, error, field, children }: { id: string; error: string; field?: CheckedField; children?: ReactNode }) {
  const unsure = field && !field.clear;
  if (!error && !unsure) return null;
  return (
    <div id={id} className="mt-0.5 pl-28 text-small text-ink-2 max-[760px]:pl-0">
      {error ? (
        <p role="alert" className="text-bad">
          {error}
        </p>
      ) : (
        <p className="wrap-anywhere">
          {DOUBT_WORDS[field!.doubts[0]!]}
          {field!.evidence && ` We read “${field!.evidence}”.`} {children}
        </p>
      )}
    </div>
  );
}
