"use client";

import Link from "next/link";
import { useState } from "react";
import { Button, LinkButton } from "@/components/ui/button";
import { Note } from "@/components/ui/note";
import { Loading, Skeleton } from "@/components/ui/states";
import { useToast } from "@/components/ui/toast";
import type { ChargeDetail } from "@/lib/api/client";
import { messageOf } from "@/lib/api/errors";
import { formatMoney } from "@/lib/money";
import { useOrganization } from "@/lib/organization";
import { useProjects } from "@/lib/queries";
import { useChangeSplit, useSplitHistory } from "@/lib/splits";
import { METHOD_WORDS, SOURCE_WORDS } from "@/lib/split-words";
import { formatDate, formatMonth } from "@/lib/words";
import { choiceOf, SplitEditor, SplitLines, startingDraft, useDraft } from "./split-editor";

/** A charge's split in the drawer. It can be split without a receipt, and stays on that list. */
export function ChargeSplit({ charge }: { charge: ChargeDetail }) {
  const panel = charge.splitting;
  return (
    <section>
      {charge.paid_in_cash && (
        <Note tone="bad">
          This fits a receipt marked as paid in cash:{" "}
          <Link
            href={{ pathname: "/inbox", query: { receipt: charge.paid_in_cash.document_id } }}
            className="underline-offset-3 hover:underline"
          >
            {charge.paid_in_cash.vendor_name ?? "a receipt"}, {formatMoney(charge.paid_in_cash.total)}
          </Link>
          . Keeping both would count it twice. Nothing is merged by itself.
        </Note>
      )}
      <h3 className="mt-[22px] mb-2 font-medium">Project split</h3>
      {!panel.booked ? (
        <Note>This charge is waiting for a rate, so it has no value to split yet.</Note>
      ) : (
        <Editing
          key={`${panel.current?.version ?? 0}-${panel.suggestion?.source ?? ""}`}
          charge={charge}
        />
      )}
      {panel.current && <History chargeId={charge.id} current={panel.current.version} />}
    </section>
  );
}

function Editing({ charge }: { charge: ChargeDetail }) {
  const { base_currency: currency } = useOrganization();
  const panel = charge.splitting;
  const projects = useProjects();
  const change = useChangeSplit();
  const say = useToast();
  const [editing, setEditing] = useState(!panel.current);
  const [draft, setDraft, changed] = useDraft(() => startingDraft(panel.current, panel.suggestion));

  if (panel.current && !editing) {
    const held = panel.current.issued_on;
    return (
      <>
        <SplitLines lines={panel.current.lines} />
        <p className="mt-1.5 text-small text-ink-2">
          {held
            ? `On the issued client statement for ${held.project_name}, ${formatMonth(held.period)}. Void that statement to change it.`
            : `${METHOD_WORDS[panel.current.method]}. ${panel.current.reason}`}
        </p>
        {!held && (
          <Button className="mt-2" onClick={() => setEditing(true)}>
            Change the split
          </Button>
        )}
      </>
    );
  }

  const save = () => {
    const choice = choiceOf(draft, projects.data?.items ?? [], currency);
    if (!choice) {
      say("Choose how to split it first.");
      return;
    }
    change.mutate(
      {
        action: "save",
        chargeId: charge.id,
        body: { based_on: panel.current?.version ?? null, split: choice },
      },
      {
        onSuccess: () => {
          say("Saved the split");
          setEditing(false);
        },
        onError: (error) => say(messageOf(error)),
      },
    );
  };

  return (
    <>
      <p className="mb-1.5 text-small text-ink-2">
        {changed
          ? "Changed by you. Every earlier version is kept."
          : panel.suggestion && !panel.current
          ? `${SOURCE_WORDS[panel.suggestion.source]}. ${panel.suggestion.reason}`
          : !panel.current
            ? "Nothing says how to split this yet. Choose below."
            : "Every earlier version is kept."}
      </p>
      <SplitEditor chargeId={charge.id} booked={panel.booked} draft={draft} onChange={setDraft} />
      <div className="mt-3 flex flex-wrap gap-2">
        <Button look="primary" busy={change.isPending} onClick={save}>
          Save the split
        </Button>
        {panel.current && <Button onClick={() => setEditing(false)}>Cancel</Button>}
      </div>
    </>
  );
}

function History({ chargeId, current }: { chargeId: string; current: number }) {
  const { timezone } = useOrganization();
  const [open, setOpen] = useState(false);
  const history = useSplitHistory(chargeId, open);
  const change = useChangeSplit();
  const say = useToast();
  // The newest version in the list is the current one: the list and its buttons always agree,
  // even while the charge itself is still being fetched again.
  const latest = history.data?.versions[0]?.version ?? current;
  return (
    <div className="mt-3">
      <LinkButton className="text-small" aria-expanded={open} onClick={() => setOpen((last) => !last)}>
        {open ? "Hide earlier versions" : "Earlier versions"}
      </LinkButton>
      {open &&
        (history.isPending ? (
          <Loading label="Loading earlier versions">
            <Skeleton className="mt-2 h-16" />
          </Loading>
        ) : history.isError ? (
          <p role="alert" className="mt-2 text-small text-bad">
            {messageOf(history.error)}
          </p>
        ) : (
          <ol className="mt-2 grid gap-3">
            {history.data.versions.map((version) => (
              <li key={version.version} className="rounded-card border border-line p-2.5">
                <p className="mb-1 text-small text-ink-2">
                  Version {version.version}, {formatDate(version.created_at, timezone)}
                  {version.version === latest && ", current"}
                </p>
                <SplitLines lines={version.lines} />
                {version.version !== latest && (
                  <LinkButton
                    className="mt-1 text-small"
                    disabled={change.isPending}
                    onClick={() =>
                      change.mutate(
                        {
                          action: "restore",
                          chargeId,
                          body: { based_on: latest, version: version.version },
                        },
                        {
                          onSuccess: () => say(`Brought back version ${version.version}`),
                          onError: (error) => say(messageOf(error)),
                        },
                      )
                    }
                  >
                    Use this version again
                  </LinkButton>
                )}
              </li>
            ))}
          </ol>
        ))}
    </div>
  );
}
