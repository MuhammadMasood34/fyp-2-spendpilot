"use client";

import { useId, useState } from "react";
import { Button, LinkButton } from "@/components/ui/button";
import { FormError } from "@/components/ui/field";
import { Dialog } from "@/components/ui/overlay";
import { useToast } from "@/components/ui/toast";
import type { Receipt } from "@/lib/api/client";
import { hasCode, messageOf } from "@/lib/api/errors";
import { useCorrectVendor, usePreviewVendor, useVendorNames } from "@/lib/inbox";
import { useOrganization } from "@/lib/organization";
import { plural } from "@/lib/words";
import { inputClass, Row, SaveButton, State, Why } from "./receipt-fields";

type Choice = { vendor_id: string } | { name: string };
type Question = { choice: Choice; name: string; renames: boolean; others: number };

/** Correcting a vendor can change other receipts, so it says how many and asks first. */
export function VendorField({ receipt, readOnly }: { receipt: Receipt; readOnly: boolean }) {
  const { role } = useOrganization();
  const vendors = useVendorNames();
  const preview = usePreviewVendor();
  const correct = useCorrectVendor();
  const say = useToast();
  const [draft, setDraft] = useState<string | null>(null);
  const [error, setError] = useState("");
  const [question, setQuestion] = useState<Question | null>(null);
  const id = useId();
  const { vendor, similar_vendor: similar, fields, version } = receipt;
  const value = vendor?.name ?? "";
  const changed = draft !== null && draft.trim() !== value;
  const busy = preview.isPending || correct.isPending;

  async function apply(choice: Choice, others: number | null, done: string) {
    await correct.mutateAsync({
      receiptId: receipt.id,
      body: {
        ...choice,
        version,
        ...(others === null ? { apply_to: "this" } : { apply_to: "all", other_receipts: others }),
      },
    });
    setDraft(null);
    setQuestion(null);
    say(done);
  }

  async function ask(choice: Choice) {
    setError("");
    try {
      const plan = await preview.mutateAsync({ receiptId: receipt.id, body: choice });
      const { vendor_name: name, other_receipts: others, renames } = plan;
      if (others > 0) return setQuestion({ choice, name, renames, others });
      await apply(choice, role === "owner" ? 0 : null, `Changed the vendor to ${name}`);
    } catch (problem) {
      setError(messageOf(problem));
    }
  }

  async function confirmAsItIs() {
    setError("");
    try {
      await apply({ vendor_id: vendor!.id }, null, "Confirmed the vendor");
    } catch (problem) {
      setError(messageOf(problem));
    }
  }

  return (
    <form
      onSubmit={(event) => {
        event.preventDefault();
        if (!changed) return;
        if (draft.trim()) void ask({ name: draft.trim() });
        else setError("Enter the vendor's name.");
      }}
      onKeyDown={(event) => {
        if (event.key !== "Escape" || !changed) return;
        event.stopPropagation();
        setDraft(null);
        setError("");
      }}
      className="py-[7px]"
    >
      <Row
        htmlFor={id}
        label="Vendor"
        end={changed ? <SaveButton busy={busy} /> : <State field={fields.vendor} />}
      >
        <input
          id={id}
          list={`${id}-known`}
          value={draft ?? value}
          disabled={readOnly}
          maxLength={120}
          autoComplete="off"
          aria-invalid={error ? true : undefined}
          aria-describedby={`${id}-why`}
          onChange={(event) => setDraft(event.target.value)}
          className={inputClass}
        />
      </Row>
      <datalist id={`${id}-known`}>
        {vendors.data?.map((known) => (
          <option key={known.id} value={known.name} />
        ))}
      </datalist>
      <Why id={`${id}-why`} error={error} field={fields.vendor}>
        {!readOnly && !changed && vendor && (
          <LinkButton disabled={busy} onClick={() => void confirmAsItIs()}>
            It&apos;s right
          </LinkButton>
        )}
      </Why>
      {similar && !changed && !readOnly && (
        <p className="mt-0.5 pl-28 text-small text-ink-2 max-[760px]:pl-0">
          Is this {similar.name}, spelled differently?{" "}
          <LinkButton disabled={busy} onClick={() => void ask({ vendor_id: similar.id })}>
            Use {similar.name}
          </LinkButton>
        </p>
      )}
      {question && (
        <Confirm
          from={value}
          question={question}
          busy={busy}
          close={() => setQuestion(null)}
          ask={ask}
          apply={apply}
        />
      )}
    </form>
  );
}

type ConfirmProps = {
  from: string;
  question: Question;
  busy: boolean;
  close: () => void;
  ask: (choice: Choice) => Promise<void>;
  apply: (choice: Choice, others: number | null, done: string) => Promise<void>;
};

function Confirm({ from, question, busy, close, ask, apply }: ConfirmProps) {
  const { choice, name, renames, others } = question;
  const [error, setError] = useState("");

  async function run(everywhere: boolean) {
    setError("");
    try {
      await apply(
        choice,
        everywhere ? others : null,
        everywhere ? `Changed ${plural(others + 1, "receipt")} to ${name}` : `Changed this receipt to ${name}`,
      );
    } catch (problem) {
      setError(messageOf(problem));
      // The number changed while the question was open. Ask again with the right one.
      if (hasCode(problem, "count_changed")) await ask(choice);
    }
  }

  return (
    <Dialog
      open
      onClose={close}
      title={`Change ${from} to ${name}?`}
      detail={`${plural(others, "other receipt")} from ${from} will change too.`}
    >
      <p className="mb-5 text-ink-2">
        {renames
          ? `${from} gets the new name, and receipts that say ${from} are recognized as ${name} from now on.`
          : `${from} and ${name} become one vendor, and receipts that say ${from} are recognized as ${name} from now on.`}{" "}
        Each change is written to the history.
      </p>
      {error && (
        <div className="mb-4">
          <FormError>{error}</FormError>
        </div>
      )}
      <div className="flex flex-wrap gap-2">
        <Button look="primary" busy={busy} onClick={() => void run(true)}>
          Change all {others + 1} receipts
        </Button>
        <Button busy={busy} onClick={() => void run(false)}>
          Only this receipt
        </Button>
      </div>
    </Dialog>
  );
}
