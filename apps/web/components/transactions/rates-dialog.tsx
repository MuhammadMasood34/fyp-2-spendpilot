"use client";

import { useState, type FormEvent } from "react";
import { Button } from "@/components/ui/button";
import { FormError, SelectField, TextField } from "@/components/ui/field";
import { ListRow } from "@/components/ui/list-row";
import { Note } from "@/components/ui/note";
import { Dialog } from "@/components/ui/overlay";
import { useToast } from "@/components/ui/toast";
import type { MissingRate, RateIn } from "@/lib/api/client";
import { ApiError, hasCode, messageOf } from "@/lib/api/errors";
import { useAddRate, usePreviewRate, useRates } from "@/lib/bank";
import { rateWords } from "@/lib/bank-words";
import { CURRENCIES, type Currency } from "@/lib/money";
import { useOrganization } from "@/lib/organization";
import { formatDay, plural } from "@/lib/words";

const CODES = Object.keys(CURRENCIES) as Currency[];
type Question = { rate: RateIn; confirmed: number };

/** Rates are typed by an owner. Each has a date and a source, and none is ever guessed. */
export function RatesDialog({ missing, onClose }: { missing?: MissingRate; onClose: () => void }) {
  const { base_currency } = useOrganization();
  const rates = useRates();
  const preview = usePreviewRate();
  const add = useAddRate();
  const say = useToast();
  const [on, setOn] = useState(missing?.dates[0] ?? "");
  const [base, setBase] = useState<Currency>(missing?.base ?? base_currency);
  const [quote, setQuote] = useState<Currency>(
    missing?.quote ?? (base_currency === "PKR" ? "USD" : "PKR"),
  );
  const [rate, setRate] = useState("");
  const [source, setSource] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [question, setQuestion] = useState<Question | null>(null);
  const busy = preview.isPending || add.isPending;
  const field = error instanceof ApiError ? error.field : undefined;

  async function save(body: RateIn, fills: number, confirmed = 0, update = false) {
    await add.mutateAsync({ ...body, confirmed_matches: confirmed, update_confirmed: update });
    setQuestion(null);
    setRate("");
    // The next date that is still missing, so several can be typed one after another.
    const next = missing?.dates.find((day) => day > body.on);
    if (next) setOn(next);
    say(fills ? `Added the rate. It filled in ${plural(fills, "charge")}` : "Added the rate");
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    setError(null);
    const body: RateIn = { on, base, quote, rate: rate.trim(), source: source.trim() };
    try {
      const plan = await preview.mutateAsync(body);
      if (plan.confirmed_matches > 0) {
        setQuestion({ rate: body, confirmed: plan.confirmed_matches });
      } else {
        await save(body, plan.fills);
      }
    } catch (problem) {
      setError(problem);
    }
  }

  async function answer(update: boolean) {
    if (!question) return;
    setError(null);
    try {
      await save(question.rate, 0, question.confirmed, update);
    } catch (problem) {
      setError(problem);
      if (hasCode(problem, "count_changed")) setQuestion(null);
    }
  }

  return (
    <Dialog
      open
      onClose={onClose}
      title="Exchange rates"
      detail="A rate covers its own day and the 7 days after it. After that, nothing is guessed."
    >
      {question ? (
        <Note
          tone="bad"
          actions={
            <>
              <Button look="primary" busy={busy} onClick={() => void answer(false)}>
                Keep them as they are
              </Button>
              <Button busy={busy} onClick={() => void answer(true)}>
                Update them too
              </Button>
            </>
          }
        >
          {question.confirmed === 1 ? "1 confirmed match" : `${question.confirmed} confirmed matches`} used
          another rate for this date. Keep what you confirmed, or work{" "}
          {question.confirmed === 1 ? "it" : "them"} out again with {question.rate.rate}?
        </Note>
      ) : (
        <form onSubmit={submit} className="grid gap-4">
          <TextField
            label="Date"
            type="date"
            required
            value={on}
            onChange={(event) => setOn(event.target.value)}
            error={field === "on" ? messageOf(error) : undefined}
          />
          <div className="grid grid-cols-[minmax(0,1fr)_minmax(0,1.2fr)_minmax(0,1fr)] items-end gap-2">
            <SelectField
              label="1"
              value={base}
              onChange={(event) => setBase(event.target.value as Currency)}
            >
              {CODES.map((code) => (
                <option key={code}>{code}</option>
              ))}
            </SelectField>
            <TextField
              label="is worth"
              inputMode="decimal"
              required
              autoComplete="off"
              placeholder="281.5"
              value={rate}
              onChange={(event) => setRate(event.target.value)}
            />
            <SelectField
              label="of"
              value={quote}
              onChange={(event) => setQuote(event.target.value as Currency)}
            >
              {CODES.map((code) => (
                <option key={code}>{code}</option>
              ))}
            </SelectField>
          </div>
          <TextField
            label="Source"
            required
            maxLength={200}
            placeholder="State Bank of Pakistan"
            hint="Where the rate is from, so anyone can check it."
            value={source}
            onChange={(event) => setSource(event.target.value)}
          />
          {error !== null && field !== "on" && <FormError>{messageOf(error)}</FormError>}
          <div>
            <Button type="submit" look="primary" busy={busy}>
              Add rate
            </Button>
          </div>
        </form>
      )}
      <h3 className="mt-[22px] font-medium">Typed so far</h3>
      {rates.data?.length === 0 && <p className="mt-1 text-small text-ink-2">None yet.</p>}
      {rates.isError && !rates.data && (
        <p role="alert" className="mt-1 text-small text-bad">
          {messageOf(rates.error)}
        </p>
      )}
      <ul>
        {rates.data?.map((item) => (
          <ListRow
            key={item.id}
            title={<span className="tabular-nums">{rateWords(item)}</span>}
            detail={item.source}
            trailing={<span className="text-small text-ink-2">{formatDay(item.on)}</span>}
          />
        ))}
      </ul>
      {rates.hasNextPage && (
        <Button busy={rates.isFetchingNextPage} onClick={() => rates.fetchNextPage()}>
          Show more
        </Button>
      )}
    </Dialog>
  );
}
