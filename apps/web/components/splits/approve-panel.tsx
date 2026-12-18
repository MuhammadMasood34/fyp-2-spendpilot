"use client";

import Link from "next/link";
import { useState } from "react";
import { Button, LinkButton } from "@/components/ui/button";
import { Note } from "@/components/ui/note";
import { useToast } from "@/components/ui/toast";
import type { InboxDocument } from "@/lib/api/client";
import { messageOf } from "@/lib/api/errors";
import { formatMoney } from "@/lib/money";
import { useOrganization } from "@/lib/organization";
import { useProjects } from "@/lib/queries";
import { useReceiptStep } from "@/lib/splits";
import { SOURCE_WORDS } from "@/lib/split-words";
import { formatDay } from "@/lib/words";
import { choiceOf, SplitEditor, SplitLines, startingDraft, useDraft } from "./split-editor";

type Props = { document: InboxDocument };

/** How the charge is shared, and the button that books it. A person always presses it. */
export function ApprovePanel({ document }: Props) {
  const { role } = useOrganization();
  if (role !== "owner") return <MemberApproval document={document} />;
  if (document.approval) return <Approved document={document} />;
  if (!document.receipt || !document.bank) return null;
  return <ToApprove document={document} />;
}

function MemberApproval({ document }: Props) {
  if (document.status !== "approved") return null;
  return <Note tone="good">An owner approved this receipt.</Note>;
}

function Approved({ document }: Props) {
  const step = useReceiptStep();
  const say = useToast();
  const approval = document.approval!;
  const receipt = document.receipt!;
  const undo = () =>
    step.mutate(
      { action: "undo-approval", receiptId: receipt.id, version: receipt.version },
      {
        onSuccess: () => say("Undid the approval"),
        onError: (error) => say(messageOf(error)),
      },
    );
  return (
    <section>
      <h2 className="mt-[22px] font-medium">Approved</h2>
      <Note tone="good">
        Booked at {formatMoney(approval.booked)} from{" "}
        <Link
          href={{ pathname: "/transactions", query: { charge: approval.charge.id } }}
          className="underline-offset-3 hover:underline"
        >
          {approval.charge.description}, {formatDay(approval.charge.posted_on)}
        </Link>
        .
      </Note>
      {approval.split && (
        <div className="mt-3">
          <SplitLines lines={approval.split.lines} />
          {approval.split.issued_on && (
            <p className="mt-1.5 text-small text-ink-2">
              On the issued client statement for {approval.split.issued_on.project_name}. Void that
              statement to change it.
            </p>
          )}
        </div>
      )}
      {!approval.split?.issued_on && (
        <div className="mt-3">
          <Button busy={step.isPending} onClick={undo}>
            Undo the approval
          </Button>
        </div>
      )}
    </section>
  );
}

const BLOCKING = new Set(["total", "currency", "issued_on", "vendor"]);

function ToApprove({ document }: Props) {
  const { base_currency: currency } = useOrganization();
  const receipt = document.receipt!;
  const bank = document.bank!;
  const panel = bank.splitting;
  const projects = useProjects();
  const step = useReceiptStep();
  const say = useToast();
  const [draft, setDraft, changed] = useDraft(() =>
    startingDraft(panel?.current ?? null, panel?.suggestion ?? null),
  );
  const [always, setAlways] = useState(false);
  const vendor = receipt.vendor?.name;

  const markCash = () =>
    step.mutate(
      { action: "cash", receiptId: receipt.id, version: receipt.version },
      {
        onSuccess: (saved) =>
          say("Marked as paid in cash", () =>
            step.mutate(
              { action: "undo-cash", receiptId: receipt.id, version: saved.receipt!.version },
              { onSuccess: () => say("Undid paid in cash"), onError: (error) => say(messageOf(error)) },
            ),
          ),
        onError: (error) => say(messageOf(error)),
      },
    );
  const undoCash = () =>
    step.mutate(
      { action: "undo-cash", receiptId: receipt.id, version: receipt.version },
      { onSuccess: () => say("Undid paid in cash"), onError: (error) => say(messageOf(error)) },
    );

  const unsettled = document.unsure.some((name) => BLOCKING.has(name)) || document.possible_duplicate;
  const confirmed = bank.match?.state === "confirmed";

  return (
    <section>
      {bank.paid_in_cash && (
        <Note
          actions={
            <Button busy={step.isPending} onClick={undoCash}>
              Undo paid in cash
            </Button>
          }
        >
          Paid in cash. It is booked from the receipt&apos;s own total, on the Cash account.
        </Note>
      )}
      {bank.cash_lookalike && (
        <Note tone="bad">
          The bank also has a charge that fits this receipt:{" "}
          <Link
            href={{ pathname: "/transactions", query: { charge: bank.cash_lookalike.id } }}
            className="underline-offset-3 hover:underline"
          >
            {bank.cash_lookalike.description}, {formatDay(bank.cash_lookalike.posted_on)},{" "}
            {formatMoney(bank.cash_lookalike.amount)}
          </Link>
          . Keeping both would count it twice. If it was paid by card, undo paid in cash.
        </Note>
      )}
      {!confirmed && !unsettled && receipt.total && receipt.issued_on && (
        <p className="mt-2 text-small text-ink-2">
          No card or bank payment?{" "}
          <LinkButton disabled={step.isPending} onClick={markCash}>
            Paid in cash
          </LinkButton>
        </p>
      )}

      {panel && (
        <>
          <h2 className="mt-[22px] font-medium">Project split</h2>
          {!panel.booked ? (
            <Note tone="bad">
              This charge is waiting for an exchange rate, so it has no value to split yet. Add the
              rate, then approve.
            </Note>
          ) : (
            <>
              <p className="mb-1.5 text-small text-ink-2">
                {changed
                  ? "Changed by you."
                  : panel.current
                  ? `Split already: ${panel.current.reason}`
                  : panel.suggestion
                    ? `${SOURCE_WORDS[panel.suggestion.source]}. ${panel.suggestion.reason}`
                    : "Nothing says how to split this yet. Choose below."}
              </p>
              {panel.current?.issued_on ? (
                <>
                  <SplitLines lines={panel.current.lines} />
                  <p className="mt-1.5 text-small text-ink-2">
                    On the issued client statement for {panel.current.issued_on.project_name}. Void
                    that statement to change it.
                  </p>
                </>
              ) : (
                <SplitEditor
                  chargeId={panel.charge_id}
                  booked={panel.booked}
                  draft={draft}
                  onChange={setDraft}
                />
              )}
              {vendor && (
                <label className="mt-3.5 flex min-h-10 items-center gap-2">
                  <input
                    type="checkbox"
                    checked={always}
                    onChange={(event) => setAlways(event.target.checked)}
                    className="size-4 accent-ink"
                  />
                  Always split {vendor} this way
                </label>
              )}
            </>
          )}
        </>
      )}
      {panel && panel.booked && (
        <ApproveBar
          busy={step.isPending}
          blocked={
            unsettled
              ? "Settle the fields and any duplicate first"
              : null
          }
          onApprove={() => {
            const choice = panel.current?.issued_on
              ? null
              : choiceOf(draft, projects.data?.items ?? [], currency);
            if (!choice && !panel.current) {
              say("Choose how to split it first.");
              return;
            }
            step.mutate(
              {
                action: "approve",
                receiptId: receipt.id,
                body: {
                  version: receipt.version,
                  charge_id: panel.charge_id,
                  ...(choice ? { split: choice } : {}),
                  always,
                },
              },
              {
                onSuccess: (saved) =>
                  say("Approved", () =>
                    step.mutate(
                      { action: "undo-approval", receiptId: receipt.id, version: saved.receipt!.version },
                      {
                        onSuccess: () => say("Undid the approval"),
                        onError: (error) => say(messageOf(error)),
                      },
                    ),
                  ),
                onError: (error) => say(messageOf(error)),
              },
            );
          }}
        />
      )}
    </section>
  );
}

function ApproveBar({
  busy,
  blocked,
  onApprove,
}: {
  busy: boolean;
  blocked: string | null;
  onApprove: () => void;
}) {
  return (
    <div className="mt-4 flex flex-wrap items-center gap-2">
      <Button look="primary" busy={busy} disabled={blocked !== null} onClick={onApprove}>
        Approve
      </Button>
      <span className="text-small text-ink-2">{blocked ?? "Books the charge to these projects"}</span>
    </div>
  );
}
