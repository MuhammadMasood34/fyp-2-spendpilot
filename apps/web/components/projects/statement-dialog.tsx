"use client";

import { useEffect, useState } from "react";
import { Button } from "@/components/ui/button";
import { TextField } from "@/components/ui/field";
import { Note } from "@/components/ui/note";
import { Dialog } from "@/components/ui/overlay";
import { Loading, Message, Skeleton } from "@/components/ui/states";
import { Table, Td, Th } from "@/components/ui/table";
import { useToast } from "@/components/ui/toast";
import type { components } from "@/lib/api/schema";
import { messageOf } from "@/lib/api/errors";
import { formatMoney } from "@/lib/money";
import { useChangeStatement, useStatement, useStatementCsv } from "@/lib/splits";
import { formatShare, parseShare, shareToInput } from "@/lib/split-words";
import { formatDay, formatMonth } from "@/lib/words";

type Statement = components["schemas"]["StatementOut"];

type Props = {
  projectId: string;
  statementId: string | null;
  period: string;
  onClose: () => void;
};

/** "Expenses for Harbor", as in the prototype. A draft follows the splits; issuing locks it. */
export function StatementDialog({ projectId, statementId, period, onClose }: Props) {
  const change = useChangeStatement();
  const [id, setId] = useState(statementId);
  const statement = useStatement(id);
  const { mutate } = change;

  // Opening it for the month makes the draft, or finds the one there is.
  useEffect(() => {
    if (statementId === null) {
      mutate({ action: "draft", projectId, period }, { onSuccess: (made) => setId(made.id) });
    }
  }, [statementId, projectId, period, mutate]);

  const data = statement.data;
  return (
    <Dialog
      open
      wide
      onClose={onClose}
      title={data ? `Expenses for ${data.project_name}` : "Client statement"}
      detail={
        data &&
        `${formatMonth(data.period)}, from ${data.organization_name}${data.client_name ? ` to ${data.client_name}` : ""}`
      }
    >
      {data ? (
        <Body key={`${data.id}-${data.version}`} statement={data} onClose={onClose} />
      ) : change.isError || statement.isError ? (
        <Message alert title={messageOf(change.error ?? statement.error)} />
      ) : (
        <Loading label="Loading the statement">
          <Skeleton className="h-48" />
        </Loading>
      )}
    </Dialog>
  );
}

function Body({ statement, onClose }: { statement: Statement; onClose: () => void }) {
  const change = useChangeStatement();
  const csv = useStatementCsv();
  const say = useToast();
  const [markup, setMarkup] = useState(shareToInput(statement.markup_bp));
  const draft = statement.state === "draft";
  const [asking, setAsking] = useState<"issue" | "void" | null>(null);
  const markupBp = parseShare(markup);
  const typedMarkupChanged = markupBp !== undefined && markupBp !== statement.markup_bp;
  const body = { version: statement.version, markup_bp: statement.markup_bp };
  const done = (words: string) => ({
    onSuccess: () => say(words),
    onError: (error: unknown) => say(messageOf(error)),
  });

  return (
    <>
      {statement.state === "issued" && (
        <Note tone="good">
          Issued. Its lines are locked: their splits can&apos;t change until it is voided.
        </Note>
      )}
      {statement.state === "voided" && (
        <Note>Voided. Its lines are free again, and it stays here in the history.</Note>
      )}
      {statement.lines.length === 0 ? (
        <Message
          title="No billable costs this month."
          detail="Only lines marked billable go on a statement. Lines on another issued statement are left out."
        />
      ) : (
        <Table className="mt-3">
          <thead>
            <tr>
              <Th>Item</Th>
              <Th className="max-[760px]:hidden">Date</Th>
              <Th className="text-right">Share</Th>
              <Th className="text-right">Amount</Th>
            </tr>
          </thead>
          <tbody>
            {statement.lines.map((line) => (
              <tr key={line.split_line_id}>
                <Td>
                  {line.item}
                  <span className="block text-small text-ink-2 min-[761px]:hidden">
                    {formatDay(line.posted_on)}
                  </span>
                </Td>
                <Td className="whitespace-nowrap max-[760px]:hidden">{formatDay(line.posted_on)}</Td>
                <Td className="text-right tabular-nums">{formatShare(line.share_bp)}</Td>
                <Td className="text-right whitespace-nowrap tabular-nums">{formatMoney(line.amount)}</Td>
              </tr>
            ))}
            <tr>
              <Td colSpan={3} className="max-[760px]:hidden">
                Costs
              </Td>
              <Td colSpan={2} className="pl-0 min-[761px]:hidden">
                Costs
              </Td>
              <Td className="text-right whitespace-nowrap tabular-nums">{formatMoney(statement.costs)}</Td>
            </tr>
            <tr>
              <Td colSpan={3} className="max-[760px]:hidden">
                Handling, {formatShare(statement.markup_bp)}
              </Td>
              <Td colSpan={2} className="pl-0 min-[761px]:hidden">
                Handling, {formatShare(statement.markup_bp)}
              </Td>
              <Td className="text-right whitespace-nowrap tabular-nums">{formatMoney(statement.markup)}</Td>
            </tr>
            <tr className="font-medium">
              <Td colSpan={3} className="max-[760px]:hidden">
                To invoice
              </Td>
              <Td colSpan={2} className="pl-0 min-[761px]:hidden">
                To invoice
              </Td>
              <Td className="text-right whitespace-nowrap tabular-nums">
                {formatMoney(statement.to_invoice)}
              </Td>
            </tr>
          </tbody>
        </Table>
      )}
      {draft && (
        <div className="mt-4 flex flex-wrap items-end gap-2">
          <div className="w-32">
            <TextField
              label="Handling, %"
              inputMode="decimal"
              value={markup}
              onChange={(event) => setMarkup(event.target.value)}
              error={markupBp === undefined ? "Enter a percentage such as 10 or 12.5." : undefined}
            />
          </div>
          {typedMarkupChanged && (
            <Button
              busy={change.isPending}
              onClick={() =>
                change.mutate(
                  {
                    action: "markup",
                    statementId: statement.id,
                    body: { ...body, markup_bp: markupBp },
                  },
                  done("Changed the handling"),
                )
              }
            >
              Use {formatShare(markupBp)}
            </Button>
          )}
        </div>
      )}
      {asking && (
        <div
          role="alertdialog"
          aria-label={asking === "issue" ? "Issue this statement?" : "Void this statement?"}
          className="mt-[18px] rounded-card border border-line-strong bg-sheet p-3.5"
        >
          <p className="font-medium">
            {asking === "issue"
              ? `Issue this statement for ${formatMoney(statement.to_invoice)}?`
              : "Void this statement?"}
          </p>
          <p className="text-ink-2">
            {asking === "issue"
              ? "Its lines are locked: their splits can't change until it is voided."
              : "It stays in the history, marked voided, and its lines are free for another statement."}
          </p>
          <div className="mt-3 flex flex-wrap gap-2">
            <Button
              look="primary"
              busy={change.isPending}
              onClick={() =>
                change.mutate(
                  { action: asking, statementId: statement.id, body },
                  {
                    ...done(asking === "issue" ? "Issued the statement" : "Voided the statement"),
                    onSettled: () => setAsking(null),
                  },
                )
              }
            >
              {asking === "issue" ? "Issue it" : "Void it"}
            </Button>
            <Button disabled={change.isPending} onClick={() => setAsking(null)}>
              {asking === "issue" ? "Not yet" : "Keep it"}
            </Button>
          </div>
        </div>
      )}
      <div className="mt-[18px] flex flex-wrap gap-2">
        {draft && (
          <Button
            look="primary"
            disabled={statement.lines.length === 0 || typedMarkupChanged || asking !== null}
            onClick={() => setAsking("issue")}
          >
            Issue
          </Button>
        )}
        {statement.state === "issued" && (
          <Button disabled={asking !== null} onClick={() => setAsking("void")}>
            Void
          </Button>
        )}
        <Button
          busy={csv.isPending}
          disabled={statement.lines.length === 0}
          onClick={() =>
            csv.mutate(
              {
                statementId: statement.id,
                name: `${statement.project_name} ${statement.period.slice(0, 7)}.csv`,
              },
              { onError: (error) => say(messageOf(error)) },
            )
          }
        >
          Download CSV
        </Button>
        <Button onClick={onClose}>Close</Button>
      </div>
    </>
  );
}
