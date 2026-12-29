"use client";

import { useReceiptList } from "@/lib/simple";
import { EmailReceipts } from "./email-in";
import { ExportData } from "./export";
import { Failed, Head, Loading, ReceiptLine } from "./kit";
import { PaybackSection } from "./payback";
import { AddReceipt } from "./shell";

export function ReceiptsScreen() {
  const list = useReceiptList();
  return (
    <>
      <Head
        title="Receipts"
        lead="Add a receipt, check it, choose a project. That’s all."
        action={<ExportData />}
      />
      <AddReceipt />
      <EmailReceipts />
      {list.isPending ? (
        <section>
          <Loading />
        </section>
      ) : list.isError ? (
        <section>
          <Failed error={list.error} retry={() => list.refetch()} />
        </section>
      ) : (
        <>
          {list.data.to_check.length ? (
            <section>
              <h2>
                To check <span className="count">{list.data.to_check.length}</span>
              </h2>
              {list.data.to_check.map((row) => (
                <ReceiptLine key={row.document_id ?? row.charge_id} row={row} />
              ))}
            </section>
          ) : null}
          <PaybackSection />
          <section>
            <h2>
              Saved {list.data.saved.length ? <span className="count">{list.data.saved.length}</span> : null}
            </h2>
            {list.data.saved.length === 0 ? (
              <p className="g">No saved receipts yet. Add one above and save it.</p>
            ) : (
              list.data.saved.map((row) => <ReceiptLine key={row.document_id ?? row.charge_id} row={row} />)
            )}
          </section>
        </>
      )}
    </>
  );
}
