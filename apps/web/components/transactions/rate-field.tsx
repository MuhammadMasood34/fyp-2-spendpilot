"use client";

import { useId, useState, type FormEvent } from "react";
import { Button } from "@/components/ui/button";
import { FormError } from "@/components/ui/field";
import { Note } from "@/components/ui/note";
import { useToast } from "@/components/ui/toast";
import type { MissingRate, RateIn } from "@/lib/api/client";
import { hasCode, messageOf } from "@/lib/api/errors";
import { useAddRate, usePreviewRate } from "@/lib/bank";
import { ratePair } from "@/lib/bank-words";
import { formatDay, plural } from "@/lib/words";

/** Rates come from the rate service. This one field appears only when it failed or had none. */
export function RateField({ missing, detail }: { missing: MissingRate; detail: string }) {
  const id = useId();
  const preview = usePreviewRate();
  const add = useAddRate();
  const say = useToast();
  const [one, other] = ratePair(missing);
  const on = missing.dates[0] ?? "";
  const [rate, setRate] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [asking, setAsking] = useState<{
    body: RateIn;
    confirmed: number;
  } | null>(null);
  const busy = preview.isPending || add.isPending;

  async function save(body: RateIn, fills: number, confirmed = 0, update = false) {
    await add.mutateAsync({
      ...body,
      confirmed_matches: confirmed,
      update_confirmed: update,
    });
    setAsking(null);
    setRate("");
    say(fills ? `Saved the rate. It filled in ${plural(fills, "charge")}` : "Saved the rate");
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    setError(null);
    const body: RateIn = {
      on,
      base: one,
      quote: other,
      rate: rate.trim(),
      source: "Typed by hand",
    };
    try {
      const plan = await preview.mutateAsync(body);
      if (plan.confirmed_matches > 0) setAsking({ body, confirmed: plan.confirmed_matches });
      else await save(body, plan.fills);
    } catch (problem) {
      setError(problem);
    }
  }

  async function answer(update: boolean) {
    if (!asking) return;
    setError(null);
    try {
      await save(asking.body, 0, asking.confirmed, update);
    } catch (problem) {
      setError(problem);
      if (hasCode(problem, "count_changed")) setAsking(null);
    }
  }

  if (asking) {
    const them = asking.confirmed === 1 ? "it" : "them";
    return (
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
        {asking.confirmed === 1 ? "1 confirmed match" : `${asking.confirmed} confirmed matches`} used another
        rate for this date. Keep what you confirmed, or work {them} out again with {asking.body.rate}?
        {error !== null && <FormError>{messageOf(error)}</FormError>}
      </Note>
    );
  }

  return (
    <Note tone="bad">
      <p>
        {detail} Type the rate for {formatDay(on)}.
      </p>
      <form onSubmit={submit} className="mt-[9px] flex flex-wrap items-center gap-1.5">
        <label htmlFor={id} className="whitespace-nowrap">
          1 {one} =
        </label>
        <input
          id={id}
          inputMode="decimal"
          autoComplete="off"
          required
          value={rate}
          onChange={(event) => setRate(event.target.value)}
          aria-invalid={error !== null}
          className="min-h-[34px] w-28 rounded-card border border-line-strong bg-sheet px-2.5 py-1 text-right tabular-nums aria-invalid:border-bad max-[760px]:min-h-10"
        />
        <span>{other}</span>
        <Button type="submit" look="primary" busy={busy}>
          Save rate
        </Button>
      </form>
      {error !== null && <FormError>{messageOf(error)}</FormError>}
    </Note>
  );
}
