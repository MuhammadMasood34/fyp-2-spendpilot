"use client";

import {
  keepPreviousData,
  useInfiniteQuery,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import { useState } from "react";
import { api, send, type ChargeStatus, type StatementMapping } from "@/lib/api/client";
import type { components } from "@/lib/api/schema";
import { keyMaker } from "@/lib/idempotency";
import { bankKey, inboxKey, keep } from "@/lib/inbox";
import { useOrganization } from "@/lib/organization";

type Schemas = components["schemas"];
export type ChargeFilters = {
  status: ChargeStatus | null;
  q: string;
  month: string | null;
};

export function useAccounts() {
  const { id } = useOrganization();
  return useQuery({
    queryKey: [...bankKey(id), "accounts"],
    queryFn: ({ signal }) =>
      send(
        api.GET("/v1/accounts", {
          signal,
          params: { header: { "X-Org-Id": id } },
        }),
      ),
  });
}

export function useCreateAccount() {
  const { id } = useOrganization();
  const queries = useQueryClient();
  const [key] = useState(() => keyMaker());
  return useMutation({
    mutationFn: (body: Schemas["AccountIn"]) =>
      send(
        api.POST("/v1/accounts", {
          body,
          params: { header: { "X-Org-Id": id, "Idempotency-Key": key(body) } },
        }),
      ),
    onSuccess: () => queries.invalidateQueries({ queryKey: [...bankKey(id), "accounts"] }),
  });
}

/** Everyone in the organization, to choose whose card an account is. */
export function useHolders(enabled: boolean) {
  const { id } = useOrganization();
  return useQuery({
    queryKey: [...bankKey(id), "holders"],
    queryFn: ({ signal }) =>
      send(
        api.GET("/v1/accounts/holders", {
          signal,
          params: { header: { "X-Org-Id": id } },
        }),
      ),
    enabled,
  });
}

export function useEditAccount() {
  const { id } = useOrganization();
  const queries = useQueryClient();
  return useMutation({
    mutationFn: ({ accountId, ...body }: Schemas["AccountEdit"] & { accountId: string }) =>
      send(
        api.PATCH("/v1/accounts/{account_id}", {
          body,
          params: {
            path: { account_id: accountId },
            header: { "X-Org-Id": id },
          },
        }),
      ),
    // Names show on every charge, so everything from the bank is read again.
    onSuccess: () => queries.invalidateQueries({ queryKey: bankKey(id) }),
  });
}

type Statement = {
  accountId: string;
  file: File;
  mapping: StatementMapping | null;
};

/** The file goes as it is. The server reads it, and reads it again for the import. */
const statementRequest = (orgId: string, { accountId, file, mapping }: Statement) => ({
  params: {
    header: { "X-Org-Id": orgId },
    query: {
      account_id: accountId,
      mapping: mapping ? JSON.stringify(mapping) : "",
    },
  },
  body: "",
  bodySerializer: () => file,
  headers: { "Content-Type": "text/csv" },
});

export function usePreviewStatement() {
  const { id } = useOrganization();
  return useMutation({
    mutationFn: (statement: Statement) =>
      send(api.POST("/v1/statements/preview", statementRequest(id, statement))),
  });
}

/** New charges and new rates can change any receipt's match. */
function useBankChanged() {
  const { id } = useOrganization();
  const queries = useQueryClient();
  return async () => {
    void queries.invalidateQueries({ queryKey: inboxKey(id) });
    void queries.invalidateQueries({ queryKey: [id, "simple"] });
    await queries.invalidateQueries({ queryKey: bankKey(id) });
  };
}

export function useImportStatement() {
  const { id } = useOrganization();
  const changed = useBankChanged();
  return useMutation({
    mutationFn: (statement: Statement) =>
      send(api.POST("/v1/statements/import", statementRequest(id, statement))),
    onSuccess: changed,
  });
}

export function useCharges({ status, q, month }: ChargeFilters) {
  const { id } = useOrganization();
  return useInfiniteQuery({
    queryKey: [...bankKey(id), "charges", { status, q, month }],
    queryFn: ({ pageParam, signal }) =>
      send(
        api.GET("/v1/charges", {
          signal,
          params: {
            header: { "X-Org-Id": id },
            query: { status, q, month, cursor: pageParam },
          },
        }),
      ),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: (page) => page.next_cursor ?? undefined,
    select: (data) => ({
      ...data.pages[0]!,
      items: data.pages.flatMap((page) => page.items),
    }),
    placeholderData: keepPreviousData,
  });
}

export function useCharge(chargeId: string) {
  const { id } = useOrganization();
  return useQuery({
    queryKey: [...bankKey(id), "charge", chargeId],
    queryFn: ({ signal }) =>
      send(
        api.GET("/v1/charges/{charge_id}", {
          signal,
          params: { header: { "X-Org-Id": id }, path: { charge_id: chargeId } },
        }),
      ),
  });
}

export function usePreviewRate() {
  const { id } = useOrganization();
  return useMutation({
    mutationFn: (body: Schemas["RateIn"]) =>
      send(
        api.POST("/v1/fx-rates/preview", {
          body,
          params: { header: { "X-Org-Id": id } },
        }),
      ),
  });
}

export function useAddRate() {
  const { id } = useOrganization();
  const changed = useBankChanged();
  const [key] = useState(() => keyMaker());
  return useMutation({
    mutationFn: (body: Schemas["RateSave"]) =>
      send(
        api.POST("/v1/fx-rates", {
          body,
          params: { header: { "X-Org-Id": id, "Idempotency-Key": key(body) } },
        }),
      ),
    // Not waited for, so the form is ready for the next rate at once.
    onSuccess: () => void changed(),
  });
}

export function useCandidates(receiptId: string, q: string) {
  const { id } = useOrganization();
  return useQuery({
    queryKey: [...bankKey(id), "candidates", receiptId, q],
    queryFn: ({ signal }) =>
      send(
        api.GET("/v1/receipts/{receipt_id}/candidates", {
          signal,
          params: {
            header: { "X-Org-Id": id },
            path: { receipt_id: receiptId },
            query: { q },
          },
        }),
      ),
    placeholderData: keepPreviousData,
  });
}

type Decision =
  | { action: "confirm"; body: Schemas["MatchIn"] }
  | { action: "reject"; body: Schemas["MatchReject"] }
  | { action: "undo"; matchId: string };

/** Confirm a match, turn charges down, or take either back. */
export function useDecideMatch() {
  const { id } = useOrganization();
  const queries = useQueryClient();
  return useMutation({
    mutationFn: (decision: Decision) => {
      const header = { "X-Org-Id": id };
      if (decision.action === "confirm") {
        return send(api.POST("/v1/matches", { body: decision.body, params: { header } }));
      }
      if (decision.action === "reject") {
        return send(
          api.POST("/v1/matches/reject", {
            body: decision.body,
            params: { header },
          }),
        );
      }
      return send(
        api.POST("/v1/matches/{match_id}/undo", {
          params: { header, path: { match_id: decision.matchId } },
        }),
      );
    },
    onSuccess: (document) => keep(queries, id, document),
  });
}
