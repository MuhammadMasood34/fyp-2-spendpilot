"use client";

import Link from "next/link";
import { ApprovePanel } from "@/components/splits/approve-panel";
import { Button } from "@/components/ui/button";
import { Note } from "@/components/ui/note";
import { ReceiptViewer, type Mark } from "@/components/ui/receipt-viewer";
import { Message, Skeleton } from "@/components/ui/states";
import { StepTrace } from "@/components/ui/step-trace";
import { useToast } from "@/components/ui/toast";
import type { FieldName, InboxDocument, InboxRow } from "@/lib/api/client";
import { messageOf } from "@/lib/api/errors";
import { isBeingRead, useDocumentAction, useDocumentFile, useProgress } from "@/lib/inbox";
import { FIELD_WORDS, slowWords } from "@/lib/inbox-words";
import { formatMoney } from "@/lib/money";
import { useOrganization } from "@/lib/organization";
import { formatDate } from "@/lib/words";
import { BankMatch } from "./bank-match";
import { ReceiptFields } from "./receipt-fields";

export function OpenReceipt({ document }: { document: InboxDocument }) {
  const progress = useProgress(document);
  return (
    <>
      <Pages document={document} opened={progress.events.length > 0} />
      <Review document={document} progress={progress} />
    </>
  );
}

function Pages({ document, opened }: { document: InboxDocument; opened: boolean }) {
  const file = useDocumentFile(document.id, opened);
  const fields = document.receipt?.fields;
  const marks = document.unsure.flatMap((name): Mark[] => {
    const place = fields?.[name].place;
    return place ? [{ name, ...place }] : [];
  });
  const waiting = isBeingRead(document.status) || file.isPending;
  return (
    <section
      aria-label="Document"
      className="flex min-h-105 bg-canvas px-5 py-8 min-[1101px]:overflow-y-auto"
    >
      <div className="m-auto flex w-full flex-col items-center">
      {file.data?.pages.length ? (
        <ReceiptViewer
          name={document.file_name}
          pages={file.data.pages}
          marks={marks}
          onBroken={() => void file.refetch()}
        />
      ) : file.isError ? (
        <Message
          alert
          title="The document can't be shown right now."
          detail={messageOf(file.error)}
          action={
            <Button busy={file.isFetching} onClick={() => file.refetch()}>
              Try again
            </Button>
          }
        />
      ) : waiting ? (
        <Skeleton className="h-105 w-[min(440px,100%)]" />
      ) : (
        <p className="text-small">There are no pages to show.</p>
      )}
      {file.data && (
        <a
          href={file.data.original}
          target="_blank"
          rel="noreferrer"
          className="mt-5 inline-flex items-center text-small underline underline-offset-3 max-[760px]:min-h-10"
        >
          Open the original file
        </a>
      )}
      </div>
    </section>
  );
}

type ReviewProps = {
  document: InboxDocument;
  progress: Pick<InboxDocument, "status" | "events" | "slow" | "reader_running">;
};

function Review({ document, progress }: ReviewProps) {
  const { timezone } = useOrganization();
  // Busy until the result itself has arrived, not only the news that there is one.
  const busy = isBeingRead(document.status);
  return (
    <section
      aria-label="Review"
      className="flex min-w-0 flex-col border-line min-[1101px]:overflow-y-auto min-[1101px]:border-l max-[1100px]:border-t"
    >
      <div className="flex-1 px-[18px] pt-[18px] pb-6">
        <h2 className="mb-2 font-medium wrap-anywhere">
          {document.added_by} added this on {formatDate(document.created_at, timezone)}
          {document.project_name && ` for ${document.project_name}`}
        </h2>
        <StepTrace
          steps={progress.events}
          working={busy ? (progress.status === "uploaded" ? "Waiting to be read" : "Working") : null}
        />
        {busy && progress.slow && (
          <SlowNotice documentId={document.id} readerRunning={progress.reader_running} />
        )}
        {!busy && <Outcome document={document} />}
        {!busy && document.receipt && (
          <ReceiptFields
            key={document.receipt.id}
            receipt={document.receipt}
            readOnly={document.status === "duplicate" || document.status === "rejected"}
          />
        )}
        {!busy && document.receipt && document.bank && (
          <BankMatch
            key={`bank-${document.receipt.id}`}
            receipt={document.receipt}
            bank={document.bank}
            unsure={document.unsure}
            suspected={document.possible_duplicate}
          />
        )}
        {!busy && document.receipt && (
          <ApprovePanel
            key={[
              document.id,
              document.status,
              document.bank?.splitting?.charge_id,
              document.bank?.splitting?.current?.version,
              document.bank?.splitting?.suggestion?.source,
            ].join("-")}
            document={document}
          />
        )}
      </div>
      {!busy && <Actions document={document} />}
    </section>
  );
}

/** Shown when a receipt has waited over 30 seconds to be picked up. */
function SlowNotice({ documentId, readerRunning }: { documentId: string; readerRunning: boolean }) {
  const act = useDocumentAction();
  const say = useToast();
  return (
    <Note
      actions={
        <Button
          busy={act.isPending}
          onClick={() =>
            act.mutate(
              { documentId, action: "retry" },
              { onSuccess: () => say("Tried again"), onError: (error) => say(messageOf(error)) },
            )
          }
        >
          Try again
        </Button>
      }
    >
      {slowWords(readerRunning)}
    </Note>
  );
}

/** What a person should know before the details. */
function Outcome({ document }: { document: InboxDocument }) {
  const { status, possible_duplicate, duplicate, failure_reason, unsure } = document;
  if (status === "failed") {
    return (
      <Note tone="bad">
        <p role="alert">{failure_reason ?? "This couldn't be read."}</p>
      </Note>
    );
  }
  if (status === "rejected") return <Note>Put away. Nothing was recorded from this file.</Note>;
  if (status === "duplicate") {
    return (
      <Note tone="good">
        Removed as a duplicate. The original receipt is still here. <Original row={duplicate?.original} />
      </Note>
    );
  }
  if (possible_duplicate && duplicate) {
    return (
      <Note tone="bad">
        {duplicate.reason === "same_image"
          ? "This looks like the same picture as a receipt that was already added."
          : "Same vendor, date and amount as a receipt that was already added. Keeping both would count it twice."}{" "}
        {duplicate.original ? (
          <Original row={duplicate.original} />
        ) : (
          "Someone else added it, so you can't open it."
        )}
      </Note>
    );
  }
  // When the sums are wrong, the suggestion below already talks about the total and the tax.
  const alone = unsure.filter(
    (name: FieldName) => !(document.receipt?.suggested_total && (name === "total" || name === "tax")),
  );
  if (alone.length > 0) {
    const names = alone.map((name) => FIELD_WORDS[name].toLowerCase());
    return (
      <Note>
        Check the {new Intl.ListFormat("en-GB").format(names)} against the document. Change what&apos;s
        wrong, or say it&apos;s right.
      </Note>
    );
  }
  return null;
}

function Original({ row }: { row: InboxRow | null | undefined }) {
  if (!row) return null;
  return (
    <Link
      href={{ pathname: "/inbox", query: { receipt: row.id } }}
      className="text-accent underline-offset-3 hover:underline"
    >
      See {row.vendor_name ?? row.file_name}
      {row.total && `, ${formatMoney(row.total)}`}
    </Link>
  );
}

function Actions({ document }: { document: InboxDocument }) {
  const act = useDocumentAction();
  const say = useToast();
  const { id: documentId, status, possible_duplicate } = document;

  const run = (action: "retry" | "reject" | "remove" | "keep", done: string, undo?: "keep") =>
    act.mutate(
      { documentId, action },
      {
        onSuccess: () =>
          say(
            done,
            undo &&
              (() =>
                act.mutate(
                  { documentId, action: undo },
                  {
                    onSuccess: () => say("Kept both"),
                    onError: (error) => say(messageOf(error)),
                  },
                )),
          ),
        onError: (error) => say(messageOf(error)),
      },
    );

  const buttons =
    status === "failed" ? (
      <>
        <Button look="primary" busy={act.isPending} onClick={() => run("retry", "Reading it again")}>
          Read it again
        </Button>
        <Button busy={act.isPending} onClick={() => run("reject", "Put away")}>
          Put away
        </Button>
      </>
    ) : status === "rejected" ? (
      <Button busy={act.isPending} onClick={() => run("retry", "Reading it again")}>
        Read it again
      </Button>
    ) : possible_duplicate ? (
      <>
        <Button
          look="primary"
          busy={act.isPending}
          onClick={() => run("remove", "Removed the duplicate", "keep")}
        >
          Remove duplicate
        </Button>
        <Button busy={act.isPending} onClick={() => run("keep", "Kept both")}>
          Keep both
        </Button>
      </>
    ) : status === "duplicate" ? (
      <Button busy={act.isPending} onClick={() => run("keep", "Kept both")}>
        Keep both after all
      </Button>
    ) : null;
  if (!buttons) return null;
  return (
    <div className="sticky bottom-0 flex flex-wrap items-center gap-2 border-t border-line bg-page px-[18px] py-3">
      {buttons}
    </div>
  );
}

