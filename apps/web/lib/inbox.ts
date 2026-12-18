"use client";

import {
  useInfiniteQuery,
  useMutation,
  useQuery,
  useQueryClient,
  type QueryClient,
} from "@tanstack/react-query";
import { useEffect } from "react";
import { api, send, type DocumentStatus, type InboxDocument, type ReceiptEdit } from "@/lib/api/client";
import type { components } from "@/lib/api/schema";
import { useOrganization } from "@/lib/organization";

type Schemas = components["schemas"];

export const inboxKey = (orgId: string) => [orgId, "inbox"] as const;
export const bankKey = (orgId: string) => [orgId, "bank"] as const;
const documentKey = (orgId: string, id: string) => [...inboxKey(orgId), "document", id] as const;

const BEING_READ: DocumentStatus[] = ["uploaded", "reading", "checking", "matching"];
export const isBeingRead = (status: DocumentStatus) => BEING_READ.includes(status);

export function useInbox({ done }: { done: boolean }) {
  const { id } = useOrganization();
  return useInfiniteQuery({
    queryKey: [...inboxKey(id), "list", { done }],
    queryFn: ({ pageParam, signal }) =>
      send(
        api.GET("/v1/documents", {
          signal,
          params: {
            header: { "X-Org-Id": id },
            query: { done, limit: done ? 20 : 100, cursor: pageParam },
          },
        }),
      ),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: (page) => page.next_cursor ?? undefined,
    select: (data) => ({
      items: data.pages.flatMap((page) => page.items),
      waiting: data.pages[0]?.waiting ?? 0,
    }),
    // Only while something is being read. The open receipt is followed more closely by itself.
    refetchInterval: ({ state }) =>
      state.data?.pages.some((page) => page.items.some((row) => isBeingRead(row.status))) ? 3000 : false,
  });
}

export function useDocument(documentId: string) {
  const { id } = useOrganization();
  return useQuery({
    queryKey: documentKey(id, documentId),
    queryFn: ({ signal }) =>
      send(
        api.GET("/v1/documents/{document_id}", {
          signal,
          params: { header: { "X-Org-Id": id }, path: { document_id: documentId } },
        }),
      ),
  });
}

/** What the worker has done so far, asked for every second until it is finished. */
export function useProgress(document: InboxDocument) {
  const { id } = useOrganization();
  const queries = useQueryClient();
  const busy = isBeingRead(document.status);
  const progress = useQuery({
    queryKey: [...inboxKey(id), "progress", document.id],
    queryFn: ({ signal }) =>
      send(
        api.GET("/v1/documents/{document_id}/events", {
          signal,
          params: { header: { "X-Org-Id": id }, path: { document_id: document.id } },
        }),
      ),
    enabled: busy,
    refetchInterval: 1000,
    gcTime: 0,
  });
  const status = progress.data?.status;
  const finished = busy && status !== undefined && !isBeingRead(status);
  useEffect(() => {
    if (finished) void queries.invalidateQueries({ queryKey: inboxKey(id) });
  }, [finished, id, queries]);
  return busy && progress.data ? progress.data : document;
}

/** Links to the pictures of a document. They stop working after five minutes. */
export function useDocumentFile(documentId: string, hasPages: boolean) {
  const { id } = useOrganization();
  return useQuery({
    queryKey: [id, "file", documentId, hasPages],
    queryFn: ({ signal }) =>
      send(
        api.GET("/v1/documents/{document_id}/file", {
          signal,
          params: { header: { "X-Org-Id": id }, path: { document_id: documentId } },
        }),
      ),
    staleTime: 4 * 60 * 1000,
    refetchInterval: 4 * 60 * 1000,
  });
}

/** Show the saved receipt at once, then refresh the lists and anything else that changed. */
export function keep(queries: QueryClient, orgId: string, document: InboxDocument) {
  queries.setQueryData(documentKey(orgId, document.id), document);
  void queries.invalidateQueries({ queryKey: inboxKey(orgId) });
  // Anything that changes a receipt can change which bank charge it belongs to.
  void queries.invalidateQueries({ queryKey: bankKey(orgId) });
  void queries.invalidateQueries({ queryKey: [orgId, "vendors"] });
}

export function useEditReceipt() {
  const { id } = useOrganization();
  const queries = useQueryClient();
  return useMutation({
    mutationFn: ({ receiptId, body }: { receiptId: string; body: ReceiptEdit }) =>
      send(
        api.PATCH("/v1/receipts/{receipt_id}", {
          body,
          params: { header: { "X-Org-Id": id }, path: { receipt_id: receiptId } },
        }),
      ),
    onSuccess: (document) => keep(queries, id, document),
  });
}

/** Say what a vendor correction would change. Changes nothing. */
export function usePreviewVendor() {
  const { id } = useOrganization();
  return useMutation({
    mutationFn: ({ receiptId, body }: { receiptId: string; body: Schemas["VendorChoice"] }) =>
      send(
        api.POST("/v1/receipts/{receipt_id}/vendor/preview", {
          body,
          params: { header: { "X-Org-Id": id }, path: { receipt_id: receiptId } },
        }),
      ),
  });
}

export function useCorrectVendor() {
  const { id } = useOrganization();
  const queries = useQueryClient();
  return useMutation({
    mutationFn: ({ receiptId, body }: { receiptId: string; body: Schemas["VendorCorrection"] }) =>
      send(
        api.POST("/v1/receipts/{receipt_id}/vendor", {
          body,
          params: { header: { "X-Org-Id": id }, path: { receipt_id: receiptId } },
        }),
      ),
    onSuccess: (document) => keep(queries, id, document),
  });
}

type Action =
  | { documentId: string; action: "retry" | "reject" }
  | { documentId: string; action: "remove" | "keep" };

/** Read it again, put it away, or settle a possible duplicate. */
export function useDocumentAction() {
  const { id } = useOrganization();
  const queries = useQueryClient();
  return useMutation({
    mutationFn: ({ documentId, action }: Action) => {
      const params = { header: { "X-Org-Id": id }, path: { document_id: documentId } };
      if (action === "retry") return send(api.POST("/v1/documents/{document_id}/retry", { params }));
      if (action === "reject") return send(api.POST("/v1/documents/{document_id}/reject", { params }));
      return send(
        api.POST("/v1/documents/{document_id}/resolve-duplicate", { params, body: { action } }),
      );
    },
    onSuccess: (document) => keep(queries, id, document),
  });
}

/** Vendors to suggest while typing. The first hundred are enough for that. */
export function useVendorNames() {
  const { id } = useOrganization();
  return useQuery({
    queryKey: [id, "vendors"],
    queryFn: ({ signal }) =>
      send(
        api.GET("/v1/vendors", { signal, params: { header: { "X-Org-Id": id }, query: { limit: 100 } } }),
      ),
    select: (page) => page.items,
  });
}

export function useProjectNames(enabled: boolean) {
  const { id } = useOrganization();
  return useQuery({
    queryKey: [id, "project-names"],
    queryFn: ({ signal }) =>
      send(api.GET("/v1/project-names", { signal, params: { header: { "X-Org-Id": id } } })),
    enabled,
  });
}
