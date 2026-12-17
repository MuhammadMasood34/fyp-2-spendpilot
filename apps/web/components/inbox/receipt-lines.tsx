"use client";

import { useState } from "react";
import { Button, LinkButton } from "@/components/ui/button";
import { cn } from "@/components/ui/cn";
import type { Receipt } from "@/lib/api/client";
import { messageOf } from "@/lib/api/errors";
import { formatMoney, parseMoney } from "@/lib/money";
import { inputClass, type Save } from "./receipt-fields";

type Props = { receipt: Receipt; readOnly: boolean; busy: boolean; save: Save };
type Draft = { key: number; text: string; amount: string };

const drafts = (receipt: Receipt): Draft[] =>
  receipt.lines.map(({ text, amount }, key) => ({
    key,
    text,
    amount: amount ? formatMoney(amount) : "",
  }));

/** What was bought. Saved together, because the lines have to add up as a whole. */
export function ReceiptLines({ receipt, readOnly, busy, save }: Props) {
  const [lines, setLines] = useState(() => drafts(receipt));
  const [error, setError] = useState("");
  const { currency, adds_up } = receipt;
  const changed = JSON.stringify(lines) !== JSON.stringify(drafts(receipt));
  const change = (key: number, next: Partial<Draft>) =>
    setLines((all) => all.map((line) => (line.key === key ? { ...line, ...next } : line)));

  async function submit() {
    setError("");
    const read = lines.map(({ text, amount }) => ({
      text: text.trim(),
      amount: parseMoney(amount, currency, { receipt: true }),
    }));
    if (read.some(({ text }) => !text)) return setError("Say what each line is for, or remove it.");
    if (read.some(({ amount }) => amount === undefined)) {
      return setError(`Enter amounts such as ${formatMoney({ amount_minor: 120050, currency })}.`);
    }
    try {
      await save({ lines: read.map(({ text, amount }) => ({ text, amount: amount ?? null })) }, "Saved the lines");
    } catch (problem) {
      setError(messageOf(problem));
    }
  }

  return (
    <form
      onSubmit={(event) => {
        event.preventDefault();
        void submit();
      }}
    >
      <div className="mt-[22px] mb-2 flex items-baseline justify-between gap-2">
        <h2 className="font-medium">Lines</h2>
        <span className={cn("text-small", adds_up === false ? "text-bad" : "text-ink-3")}>
          {adds_up === true && "Adds up to the total"}
          {adds_up === false && "Doesn't add up"}
        </span>
      </div>
      {lines.length === 0 && <p className="text-small text-ink-2">No lines were found.</p>}
      <ul className="divide-y divide-line">
        {lines.map((line, index) => (
          <li key={line.key} className="grid grid-cols-[minmax(0,1fr)_108px_auto] items-center gap-2 py-[5px]">
            <input
              aria-label={`Line ${index + 1}`}
              value={line.text}
              title={line.text}
              disabled={readOnly}
              maxLength={300}
              onChange={(event) => change(line.key, { text: event.target.value })}
              className={inputClass}
            />
            <input
              aria-label={`Amount of line ${index + 1}`}
              value={line.amount}
              disabled={readOnly}
              inputMode="decimal"
              onChange={(event) => change(line.key, { amount: event.target.value })}
              className={cn(inputClass, "ml-0 text-right tabular-nums")}
            />
            {!readOnly && (
              <button
                type="button"
                aria-label={`Remove line ${index + 1}`}
                onClick={() => setLines((all) => all.filter(({ key }) => key !== line.key))}
                className="grid size-7 place-items-center rounded-full text-ink-3 hover:bg-hover hover:text-ink max-[760px]:size-10"
              >
                <svg width="10" height="10" viewBox="0 0 14 14" aria-hidden>
                  <path d="m2 2 10 10M12 2 2 12" stroke="currentColor" strokeWidth="1.6" />
                </svg>
              </button>
            )}
          </li>
        ))}
      </ul>
      {error && (
        <p role="alert" className="mt-1 text-small text-bad">
          {error}
        </p>
      )}
      {!readOnly && (
        <div className="mt-2 flex flex-wrap items-center gap-2">
          {changed && (
            <>
              <Button type="submit" look="primary" busy={busy}>
                Save lines
              </Button>
              <Button
                onClick={() => {
                  setLines(drafts(receipt));
                  setError("");
                }}
              >
                Cancel
              </Button>
            </>
          )}
          <LinkButton
            className="text-small"
            onClick={() =>
              setLines((all) => [
                ...all,
                { key: Math.max(-1, ...all.map(({ key }) => key)) + 1, text: "", amount: "" },
              ])
            }
          >
            Add a line
          </LinkButton>
        </div>
      )}
    </form>
  );
}
