"use client";

import { useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { Loading, Message, Skeleton } from "@/components/ui/states";
import { hasCode, messageOf } from "@/lib/api/errors";
import { isBeingRead, useDocument, useInbox } from "@/lib/inbox";
import { useOrganization } from "@/lib/organization";
import { AddReceipts } from "./add-receipts";
import { InboxGroup } from "./inbox-list";
import { OpenReceipt } from "./open-receipt";

const grid =
  "grid min-[1101px]:h-dvh min-[1101px]:grid-cols-[248px_minmax(0,1fr)_396px] min-[761px]:max-[1100px]:h-dvh min-[761px]:max-[1100px]:grid-cols-[220px_minmax(0,1fr)]";

/** Three panes: the list, the real document, and what was read from it. */
export function InboxScreen({ chosen }: { chosen: string | null }) {
  const { role } = useOrganization();
  const open = useInbox({ done: false });
  const done = useInbox({ done: true });
  const [adding, setAdding] = useState(false);
  const receipt = useRef<HTMLDivElement>(null);

  const reading = open.data?.items.filter((row) => isBeingRead(row.status)) ?? [];
  const review = open.data?.items.filter((row) => !isBeingRead(row.status)) ?? [];
  const finished = done.data?.items ?? [];
  const loaded = open.data !== undefined && done.data !== undefined;
  // The first one opens by itself, and stays open when others finish and move above it.
  const [first, setFirst] = useState<string | null>(null);
  const top = loaded ? (review[0]?.id ?? reading[0]?.id ?? finished[0]?.id ?? null) : null;
  if (first === null && top !== null) setFirst(top);
  const openId = chosen ?? first;
  const failed = open.isError && !open.data ? open : done.isError && !done.data ? done : null;

  const add = (
    <Button look="primary" onClick={() => setAdding(true)}>
      Add receipt
    </Button>
  );
  // On a phone the receipt is below the list, so opening one goes there.
  const goToReceipt = () => {
    if (window.matchMedia("(max-width: 760px)").matches) {
      receipt.current?.scrollIntoView({ block: "start" });
    }
  };
  const list = { openId, onOpen: goToReceipt };

  return (
    <>
      <h1 className="sr-only">Inbox</h1>
      <div className={grid}>
        <div className="border-line bg-panel py-3.5 min-[761px]:overflow-y-auto min-[761px]:border-r max-[760px]:border-b">
          <div className="grid px-3.5 pb-1.5">{add}</div>
          {failed ? (
            <div className="px-3.5">
              <Message
                alert
                title={messageOf(failed.error)}
                action={
                  <Button
                    busy={open.isFetching || done.isFetching}
                    // Both lists, so one click is enough when both failed.
                    onClick={() => {
                      if (open.isError) void open.refetch();
                      if (done.isError) void done.refetch();
                    }}
                  >
                    Try again
                  </Button>
                }
              />
            </div>
          ) : !loaded ? (
            <Loading label="Loading receipts">
              {[0, 1, 2, 3].map((row) => (
                <Skeleton key={row} className="mx-3.5 my-3 h-9" />
              ))}
            </Loading>
          ) : (
            <nav aria-label="Receipts">
              <InboxGroup label="Reading" rows={reading} {...list} />
              <InboxGroup
                label="To review"
                rows={review}
                more={
                  open.hasNextPage
                    ? { busy: open.isFetchingNextPage, load: () => void open.fetchNextPage() }
                    : undefined
                }
                {...list}
              />
              <InboxGroup
                label="Done"
                rows={finished}
                more={
                  done.hasNextPage
                    ? { busy: done.isFetchingNextPage, load: () => void done.fetchNextPage() }
                    : undefined
                }
                {...list}
              />
            </nav>
          )}
        </div>
        <div
          ref={receipt}
          className="min-w-0 scroll-mt-14 min-[1101px]:col-span-2 min-[1101px]:grid min-[1101px]:min-h-0 min-[1101px]:grid-cols-[minmax(0,1fr)_396px] min-[761px]:max-[1100px]:overflow-y-auto"
        >
          {openId ? (
            <Receipt key={openId} id={openId} />
          ) : loaded ? (
            <div className="px-10 max-[760px]:px-4 min-[1101px]:col-span-2">
              <Message
                title="No receipts yet."
                detail={
                  role === "owner"
                    ? "Add one and SpendPilot reads it, checks the sums and looks for duplicates. You see every receipt in the organization."
                    : "Add one and SpendPilot reads it, checks the sums and looks for duplicates. You see only the receipts you add."
                }
                action={add}
              />
            </div>
          ) : (
            !failed && <ReceiptSkeleton />
          )}
        </div>
      </div>
      <AddReceipts open={adding} onClose={() => setAdding(false)} />
    </>
  );
}

const ReceiptSkeleton = () => (
  <>
    <Loading label="Loading the receipt">
      <div className="grid h-full min-h-105 place-items-center bg-canvas p-8">
        <Skeleton className="h-96 w-80 max-w-full" />
      </div>
    </Loading>
    <div className="border-line p-[18px] min-[1101px]:border-l">
      <Skeleton className="mb-6 h-28" />
      <Skeleton className="h-56" />
    </div>
  </>
);

function Receipt({ id }: { id: string }) {
  const document = useDocument(id);
  if (document.data) return <OpenReceipt document={document.data} />;
  if (!document.isError) return <ReceiptSkeleton />;
  const gone = hasCode(document.error, "not_found") || hasCode(document.error, "invalid");
  return (
    <div className="px-10 max-[760px]:px-4 min-[1101px]:col-span-2">
      <Message
        alert
        title={gone ? "That receipt doesn't exist, or you can't see it." : messageOf(document.error)}
        detail={gone ? "People see only the receipts they add. Owners see all of them." : undefined}
        action={
          !gone && (
            <Button busy={document.isFetching} onClick={() => document.refetch()}>
              Try again
            </Button>
          )
        }
      />
    </div>
  );
}
