"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, send } from "@/lib/api/client";
import type { components } from "@/lib/api/schema";
import { useOrganization } from "@/lib/organization";

type S = components["schemas"];
export type Money = S["SignedMoney"];
export type Home = S["HomeOut"];
export type ReceiptRow = S["ReceiptRow"];
export type ReceiptView = S["ReceiptView"];
export type Share = S["Share"];
export type BankCheck = S["BankCheckOut"];
export type BankRow = S["BankRow"];
export type PaymentFlag = S["FlagOut"];
export type Invoice = S["InvoiceOut"];
export type Payback = S["PaybackOut"];
export type ProjectMoney = S["ProjectMoneyOut"];
export type ProjectCost = S["ProjectCost"];
export type CostLine = S["CostLine"];
export type Bill = S["BillOut"];
export type Subscriptions = S["SubscriptionsOut"];

/** Everything here sits under one key, so any change refreshes every simple screen. */
export const simpleKey = (orgId: string) => [orgId, "simple"] as const;

function useHeader() {
  const { id } = useOrganization();
  return { id, header: { "X-Org-Id": id } };
}

export function useRefresh() {
  const { id } = useOrganization();
  const queries = useQueryClient();
  return () =>
    Promise.all([
      queries.invalidateQueries({ queryKey: simpleKey(id) }),
      queries.invalidateQueries({ queryKey: [id, "inbox"] }),
    ]);
}

export function useHome(enabled = true) {
  const { id, header } = useHeader();
  return useQuery({
    queryKey: [...simpleKey(id), "home"],
    queryFn: ({ signal }) => send(api.GET("/v1/home", { signal, params: { header } })),
    enabled,
  });
}

export function useReceiptList() {
  const { id, header } = useHeader();
  return useQuery({
    queryKey: [...simpleKey(id), "receipts"],
    queryFn: ({ signal }) => send(api.GET("/v1/receipt-list", { signal, params: { header } })),
    refetchInterval: (query) => {
      const pending = query.state.data?.to_check.filter((row) => row.state === "reading");
      if (!pending?.length) return false;
      return pending.some((row) => !row.reading_delayed) ? 2000 : 10000;
    },
  });
}

export function useReceiptView(documentId: string) {
  const { id, header } = useHeader();
  return useQuery({
    queryKey: [...simpleKey(id), "receipt", documentId],
    queryFn: ({ signal }) =>
      send(
        api.GET("/v1/documents/{document_id}/plain", {
          signal,
          params: { header, path: { document_id: documentId } },
        }),
      ),
    refetchInterval: (query) => {
      const view = query.state.data;
      return view?.state === "reading" ? (view.reading_delayed ? 10000 : 1000) : false;
    },
  });
}

export function useReceiptFile(documentId: string, enabled: boolean) {
  const { id, header } = useHeader();
  return useQuery({
    queryKey: [id, "file", documentId],
    queryFn: ({ signal }) =>
      send(
        api.GET("/v1/documents/{document_id}/file", {
          signal,
          params: { header, path: { document_id: documentId } },
        }),
      ),
    enabled,
    staleTime: 4 * 60 * 1000,
    refetchInterval: 4 * 60 * 1000,
  });
}

export type SaveBody = S["SaveIn"];

export function useSaveReceipt() {
  const { header } = useHeader();
  const refresh = useRefresh();
  return useMutation({
    mutationFn: ({ receiptId, body }: { receiptId: string; body: SaveBody }) =>
      send(
        api.POST("/v1/receipts/{receipt_id}/save", {
          params: { header, path: { receipt_id: receiptId } },
          body,
        }),
      ),
    onSuccess: () => refresh(),
  });
}

export function useUseBank() {
  const { header } = useHeader();
  const refresh = useRefresh();
  return useMutation({
    mutationFn: ({ receiptId, chargeId }: { receiptId: string; chargeId: string }) =>
      send(
        api.POST("/v1/receipts/{receipt_id}/use-bank", {
          params: { header, path: { receipt_id: receiptId } },
          body: { charge_id: chargeId },
        }),
      ),
    onSuccess: () => refresh(),
  });
}

export function useFixReceipt() {
  const { header } = useHeader();
  const refresh = useRefresh();
  return useMutation({
    mutationFn: ({ receiptId, body }: { receiptId: string; body: S["ReceiptEdit"] }) =>
      send(
        api.PATCH("/v1/receipts/{receipt_id}", {
          params: { header, path: { receipt_id: receiptId } },
          body,
        }),
      ),
    onSuccess: () => refresh(),
  });
}

/** Correct the seller on this receipt only. The same name again confirms it. */
export function useFixVendor() {
  const { header } = useHeader();
  const refresh = useRefresh();
  return useMutation({
    mutationFn: ({ receiptId, version, name }: { receiptId: string; version: number; name: string }) =>
      send(
        api.POST("/v1/receipts/{receipt_id}/vendor", {
          params: { header, path: { receipt_id: receiptId } },
          body: { version, name, apply_to: "this" },
        }),
      ),
    onSuccess: () => refresh(),
  });
}

/** Open a saved receipt for changes. It leaves the totals until it is saved again. */
export function useReopenReceipt() {
  const { header } = useHeader();
  const refresh = useRefresh();
  return useMutation({
    mutationFn: ({ receiptId, version }: { receiptId: string; version: number }) =>
      send(
        api.POST("/v1/receipts/{receipt_id}/approve/undo", {
          params: { header, path: { receipt_id: receiptId } },
          body: { version },
        }),
      ),
    onSuccess: () => refresh(),
  });
}

export function useDocumentAction() {
  const { header } = useHeader();
  const refresh = useRefresh();
  return useMutation({
    mutationFn: ({
      documentId,
      action,
    }: {
      documentId: string;
      action: "remove" | "keep" | "retry" | "reject" | "read-again";
    }) => {
      const params = { header, path: { document_id: documentId } };
      if (action === "retry") return send(api.POST("/v1/documents/{document_id}/retry", { params }));
      if (action === "read-again") {
        return send(api.POST("/v1/documents/{document_id}/read-again", { params }));
      }
      if (action === "reject") return send(api.POST("/v1/documents/{document_id}/reject", { params }));
      return send(
        api.POST("/v1/documents/{document_id}/resolve-duplicate", { params, body: { action } }),
      );
    },
    onSuccess: () => refresh(),
  });
}

export function useBankCheck(enabled = true) {
  const { id, header } = useHeader();
  return useQuery({
    queryKey: [...simpleKey(id), "bank"],
    queryFn: ({ signal }) => send(api.GET("/v1/bank-check", { signal, params: { header } })),
    enabled,
  });
}

export function useDecideFlag() {
  const { header } = useHeader();
  const refresh = useRefresh();
  return useMutation({
    mutationFn: ({ flagId, decision }: { flagId: string; decision: "fine" | "not_ours" }) =>
      send(
        api.POST("/v1/payment-flags/{flag_id}/decide", {
          params: { header, path: { flag_id: flagId } },
          body: { decision },
        }),
      ),
    onSuccess: () => refresh(),
  });
}

export function useNoReceipt() {
  const { header } = useHeader();
  const refresh = useRefresh();
  return useMutation({
    mutationFn: ({ chargeId, projectId }: { chargeId: string; projectId: string }) =>
      send(
        api.POST("/v1/charges/{charge_id}/no-receipt", {
          params: { header, path: { charge_id: chargeId } },
          body: { project_id: projectId },
        }),
      ),
    onSuccess: () => refresh(),
  });
}

export function useProjectCosts() {
  const { id, header } = useHeader();
  return useQuery({
    queryKey: [...simpleKey(id), "projects"],
    queryFn: ({ signal }) => send(api.GET("/v1/project-costs", { signal, params: { header } })),
  });
}

export function useProjectCost(projectId: string) {
  const { id, header } = useHeader();
  return useQuery({
    queryKey: [...simpleKey(id), "project", projectId],
    queryFn: ({ signal }) =>
      send(
        api.GET("/v1/projects/{project_id}/costs", {
          signal,
          params: { header, path: { project_id: projectId } },
        }),
      ),
  });
}

export function useBill(projectId: string, feePercent: number, enabled: boolean) {
  const { id, header } = useHeader();
  return useQuery({
    queryKey: [...simpleKey(id), "bill", projectId, feePercent],
    queryFn: ({ signal }) =>
      send(
        api.GET("/v1/projects/{project_id}/bill", {
          signal,
          params: { header, path: { project_id: projectId }, query: { fee_percent: feePercent } },
        }),
      ),
    enabled,
  });
}

/** The bill as a file. The link needs the sign-in, so it is fetched and saved from memory. */
export function useDownloadBill() {
  const { header } = useHeader();
  return async (projectId: string, feePercent: number) => {
    const { data, response } = await api.GET("/v1/projects/{project_id}/bill.csv", {
      params: { header, path: { project_id: projectId }, query: { fee_percent: feePercent } },
      parseAs: "blob",
    });
    if (!response.ok || !(data instanceof Blob)) throw new Error("The file couldn't be made. Try again.");
    const blob = data;
    const name =
      /filename="([^"]+)"/.exec(response.headers.get("Content-Disposition") ?? "")?.[1] ?? "bill.csv";
    const link = document.createElement("a");
    link.href = URL.createObjectURL(blob);
    link.download = name;
    document.body.append(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(link.href), 1000);
  };
}

export function useProjectMoney(projectId: string) {
  const { id, header } = useHeader();
  return useQuery({
    queryKey: [...simpleKey(id), "invoices", projectId],
    queryFn: ({ signal }) =>
      send(
        api.GET("/v1/projects/{project_id}/invoices", {
          signal,
          params: { header, path: { project_id: projectId } },
        }),
      ),
  });
}

export function useCreateInvoice() {
  const { header } = useHeader();
  const refresh = useRefresh();
  return useMutation({
    mutationFn: ({ projectId, month, feePercent }: { projectId: string; month: string; feePercent: number }) =>
      send(
        api.POST("/v1/projects/{project_id}/invoices", {
          params: { header, path: { project_id: projectId } },
          body: { month, fee_percent: feePercent },
        }),
      ),
    onSuccess: () => refresh(),
  });
}

export function useCancelInvoice() {
  const { header } = useHeader();
  const refresh = useRefresh();
  return useMutation({
    mutationFn: (invoice: Invoice) =>
      send(
        api.POST("/v1/invoices/{invoice_id}/cancel", {
          params: { header, path: { invoice_id: invoice.id } },
          body: { version: invoice.version },
        }),
      ),
    onSuccess: () => refresh(),
  });
}

export function useLinkInvoice() {
  const { header } = useHeader();
  const refresh = useRefresh();
  return useMutation({
    mutationFn: ({ documentId, invoiceId }: { documentId: string; invoiceId: string | null }) =>
      send(
        api.POST("/v1/payments/{document_id}/invoice", {
          params: { header, path: { document_id: documentId } },
          body: { statement_id: invoiceId },
        }),
      ),
    onSuccess: () => refresh(),
  });
}

/** The invoice PDF. The link needs the sign-in, so it is fetched and saved from memory. */
export function useDownloadInvoice() {
  const { header } = useHeader();
  return async (invoiceId: string) => {
    const { data, response } = await api.GET("/v1/invoices/{invoice_id}/pdf", {
      params: { header, path: { invoice_id: invoiceId } },
      parseAs: "blob",
    });
    if (!response.ok || !(data instanceof Blob)) throw new Error("The PDF couldn't be made. Try again.");
    const name =
      /filename="([^"]+)"/.exec(response.headers.get("Content-Disposition") ?? "")?.[1] ?? "invoice.pdf";
    const link = document.createElement("a");
    link.href = URL.createObjectURL(data);
    link.download = name;
    document.body.append(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(link.href), 1000);
  };
}

export function usePaybacks() {
  const { id, header } = useHeader();
  return useQuery({
    queryKey: [...simpleKey(id), "paybacks"],
    queryFn: ({ signal }) => send(api.GET("/v1/paybacks", { signal, params: { header } })),
  });
}

export function useAddSampleClaims() {
  const { header } = useHeader();
  const refresh = useRefresh();
  return useMutation({
    mutationFn: () => send(api.POST("/v1/sample/reimbursements", { params: { header } })),
    onSuccess: () => refresh(),
  });
}

export function useAskPayback() {
  const { header } = useHeader();
  const refresh = useRefresh();
  return useMutation({
    mutationFn: (documentId: string) =>
      send(
        api.POST("/v1/documents/{document_id}/payback", {
          params: { header, path: { document_id: documentId } },
        }),
      ),
    onSuccess: () => refresh(),
  });
}

type PaybackAction =
  | { kind: "approve"; paybackId: string; projectId: string }
  | { kind: "decline"; paybackId: string; reason: string }
  | { kind: "paid"; paybackId: string; chargeId: string | null };

export function usePaybackAction() {
  const { header } = useHeader();
  const refresh = useRefresh();
  return useMutation({
    mutationFn: (action: PaybackAction) => {
      const path = { payback_id: action.paybackId };
      if (action.kind === "approve")
        return send(
          api.POST("/v1/paybacks/{payback_id}/approve", {
            params: { header, path },
            body: { project_id: action.projectId },
          }),
        );
      if (action.kind === "decline")
        return send(
          api.POST("/v1/paybacks/{payback_id}/decline", { params: { header, path }, body: { reason: action.reason } }),
        );
      return send(
        api.POST("/v1/paybacks/{payback_id}/paid", { params: { header, path }, body: { charge_id: action.chargeId } }),
      );
    },
    onSuccess: () => refresh(),
  });
}

export type ExportName = "receipts" | "bank";

/** One part of the company's data as a CSV file, fetched and saved like the bill. */
export function useExport() {
  const { header } = useHeader();
  return async (name: ExportName) => {
    const { data, response } =
      name === "receipts"
        ? await api.GET("/v1/export/receipts.csv", { params: { header }, parseAs: "blob" })
        : await api.GET("/v1/export/bank.csv", { params: { header }, parseAs: "blob" });
    if (!response.ok || !(data instanceof Blob)) throw new Error("The file couldn't be made. Try again.");
    const found = /filename="([^"]+)"/.exec(response.headers.get("Content-Disposition") ?? "")?.[1];
    const link = document.createElement("a");
    link.href = URL.createObjectURL(data);
    link.download = found ?? `SpendPilot ${name}.csv`;
    document.body.append(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(link.href), 1000);
  };
}

/** The company's own address for receipts by email, or null when that is off. */
export function useEmailAddress() {
  const { id, header } = useHeader();
  return useQuery({
    queryKey: [id, "email-address"],
    queryFn: ({ signal }) => send(api.GET("/v1/email-address", { signal, params: { header } })),
    staleTime: Infinity,
  });
}

export function useSubscriptions(enabled = true) {
  const { id, header } = useHeader();
  return useQuery({
    queryKey: [...simpleKey(id), "subscriptions"],
    queryFn: ({ signal }) => send(api.GET("/v1/subscriptions", { signal, params: { header } })),
    enabled,
  });
}

export function useSeenRise() {
  const { header } = useHeader();
  const refresh = useRefresh();
  return useMutation({
    mutationFn: (key: string) =>
      send(api.POST("/v1/money-finder/dismiss", { params: { header }, body: { key } })),
    onSuccess: () => refresh(),
  });
}

export function useTeam() {
  const { id, header } = useHeader();
  return useQuery({
    queryKey: [...simpleKey(id), "team"],
    queryFn: ({ signal }) => send(api.GET("/v1/team", { signal, params: { header } })),
  });
}

export function useAsk() {
  const { header } = useHeader();
  return useMutation({
    mutationFn: (question: string) => send(api.POST("/v1/ask", { params: { header }, body: { question } })),
  });
}

// Client payments

export type Payments = S["PaymentsOut"];
export type PaymentRow = S["PaymentRow"];
export type BankLine = S["BankLine"];

export function usePayments(enabled = true) {
  const { id, header } = useHeader();
  return useQuery({
    queryKey: [...simpleKey(id), "payments"],
    queryFn: ({ signal }) => send(api.GET("/v1/payments", { signal, params: { header } })),
    enabled,
    refetchInterval: (query) =>
      query.state.data?.rows.some((row) => row.state === "reading") ? 2000 : false,
  });
}

export function usePayment(documentId: string) {
  const { id, header } = useHeader();
  return useQuery({
    queryKey: [...simpleKey(id), "payment", documentId],
    queryFn: ({ signal }) =>
      send(
        api.GET("/v1/payments/{document_id}", {
          signal,
          params: { header, path: { document_id: documentId } },
        }),
      ),
    refetchInterval: (query) => (query.state.data?.state === "reading" ? 1000 : false),
  });
}

export function useChoosePayment() {
  const { header } = useHeader();
  const refresh = useRefresh();
  return useMutation({
    mutationFn: ({ documentId, chargeId }: { documentId: string; chargeId: string }) =>
      send(
        api.POST("/v1/payments/{document_id}/choose", {
          params: { header, path: { document_id: documentId } },
          body: { charge_id: chargeId },
        }),
      ),
    onSuccess: () => refresh(),
  });
}

export function useRemovePayment() {
  const { header } = useHeader();
  const refresh = useRefresh();
  return useMutation({
    mutationFn: (documentId: string) =>
      send(
        api.POST("/v1/payments/{document_id}/remove", {
          params: { header, path: { document_id: documentId } },
        }),
      ),
    onSuccess: () => refresh(),
  });
}

// The receipt check

export type FileCheck = S["FileCheckOut"];

export function useMarkChecked() {
  const { header } = useHeader();
  const refresh = useRefresh();
  return useMutation({
    mutationFn: (documentId: string) =>
      send(
        api.POST("/v1/documents/{document_id}/checked", {
          params: { header, path: { document_id: documentId } },
        }),
      ),
    onSuccess: () => refresh(),
  });
}
