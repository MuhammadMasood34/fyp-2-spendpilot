"use client";

import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, send } from "@/lib/api/client";
import type { components } from "@/lib/api/schema";
import { bankKey, inboxKey, keep } from "@/lib/inbox";
import { useOrganization } from "@/lib/organization";

type Schemas = components["schemas"];

export const rulesKey = (orgId: string) => [orgId, "rules"] as const;
const projectsKey = (orgId: string) => [orgId, "projects"] as const;
const statementsKey = (orgId: string) => [orgId, "statements"] as const;

/** A split, an approval or a statement changes charges, projects and their statements. */
function useSpendChanged() {
  const { id } = useOrganization();
  const queries = useQueryClient();
  return () => {
    void queries.invalidateQueries({ queryKey: bankKey(id) });
    void queries.invalidateQueries({ queryKey: projectsKey(id) });
    void queries.invalidateQueries({ queryKey: statementsKey(id) });
    void queries.invalidateQueries({ queryKey: inboxKey(id) });
  };
}

// Approving and cash

type ReceiptStep =
  | { action: "approve"; receiptId: string; body: Schemas["ApproveIn"] }
  | { action: "undo-approval" | "cash" | "undo-cash"; receiptId: string; version: number };

export function useReceiptStep() {
  const { id } = useOrganization();
  const queries = useQueryClient();
  const changed = useSpendChanged();
  return useMutation({
    mutationFn: (step: ReceiptStep) => {
      const params = { header: { "X-Org-Id": id }, path: { receipt_id: step.receiptId } };
      if (step.action === "approve") {
        return send(api.POST("/v1/receipts/{receipt_id}/approve", { params, body: step.body }));
      }
      const body = { version: step.version };
      if (step.action === "undo-approval") {
        return send(api.POST("/v1/receipts/{receipt_id}/approve/undo", { params, body }));
      }
      if (step.action === "cash") {
        return send(api.POST("/v1/receipts/{receipt_id}/cash", { params, body }));
      }
      return send(api.POST("/v1/receipts/{receipt_id}/cash/undo", { params, body }));
    },
    onSuccess: (document) => {
      keep(queries, id, document);
      changed();
    },
  });
}

// Splits

/** The exact amounts a choice gives. Saves nothing. */
export function useSplitPreview(chargeId: string, split: Schemas["SplitIn"] | null) {
  const { id } = useOrganization();
  return useQuery({
    queryKey: [...bankKey(id), "split-preview", chargeId, split],
    queryFn: ({ signal }) =>
      send(
        api.POST("/v1/splits/preview", {
          signal,
          body: { charge_id: chargeId, split: split! },
          params: { header: { "X-Org-Id": id } },
        }),
      ),
    enabled: split !== null && split.parts.length > 0,
    placeholderData: keepPreviousData,
    retry: false,
  });
}

type SplitChange =
  | { action: "save"; chargeId: string; body: Schemas["SplitSave"] }
  | { action: "restore"; chargeId: string; body: Schemas["SplitRestore"] };

export function useChangeSplit() {
  const { id } = useOrganization();
  const changed = useSpendChanged();
  const queries = useQueryClient();
  return useMutation({
    mutationFn: (change: SplitChange) => {
      const params = { header: { "X-Org-Id": id }, path: { charge_id: change.chargeId } };
      if (change.action === "save") {
        return send(api.PUT("/v1/charges/{charge_id}/split", { params, body: change.body }));
      }
      return send(api.POST("/v1/charges/{charge_id}/split/restore", { params, body: change.body }));
    },
    onSuccess: (panel, change) => {
      // The answer is the charge's split as saved: shown at once, not after the charge is
      // fetched again, so nothing on screen is based on the version before.
      queries.setQueryData<Schemas["ChargeDetail"]>([...bankKey(id), "charge", change.chargeId], (old) =>
        old ? { ...old, splitting: panel } : old,
      );
      changed();
    },
  });
}

export function useSplitHistory(chargeId: string, enabled: boolean) {
  const { id } = useOrganization();
  return useQuery({
    queryKey: [...bankKey(id), "split-history", chargeId],
    queryFn: ({ signal }) =>
      send(
        api.GET("/v1/charges/{charge_id}/split-history", {
          signal,
          params: { header: { "X-Org-Id": id }, path: { charge_id: chargeId } },
        }),
      ),
    enabled,
  });
}

// Rules

export function useRules() {
  const { id } = useOrganization();
  return useQuery({
    queryKey: rulesKey(id),
    queryFn: ({ signal }) =>
      send(api.GET("/v1/rules", { signal, params: { header: { "X-Org-Id": id } } })),
  });
}

export function useRuleVendors() {
  const { id } = useOrganization();
  return useQuery({
    queryKey: [...rulesKey(id), "vendors"],
    queryFn: ({ signal }) =>
      send(api.GET("/v1/rules/vendors", { signal, params: { header: { "X-Org-Id": id } } })),
  });
}

type RuleChange =
  | { action: "create"; body: Schemas["RuleIn"] }
  | { action: "edit"; ruleId: string; body: Schemas["RuleEdit"] }
  | { action: "monthly"; vendorId: string; body: Schemas["VendorMonthly"] };

export function useChangeRule() {
  const { id } = useOrganization();
  const queries = useQueryClient();
  return useMutation({
    mutationFn: (change: RuleChange): Promise<unknown> => {
      const header = { "X-Org-Id": id };
      if (change.action === "create") {
        return send(api.POST("/v1/rules", { body: change.body, params: { header } }));
      }
      if (change.action === "edit") {
        return send(
          api.PATCH("/v1/rules/{rule_id}", {
            body: change.body,
            params: { header, path: { rule_id: change.ruleId } },
          }),
        );
      }
      return send(
        api.PATCH("/v1/vendors/{vendor_id}/monthly", {
          body: change.body,
          params: { header, path: { vendor_id: change.vendorId } },
        }),
      );
    },
    onSuccess: () => {
      void queries.invalidateQueries({ queryKey: rulesKey(id) });
      // A rule changes what is suggested for every open receipt.
      void queries.invalidateQueries({ queryKey: inboxKey(id) });
      void queries.invalidateQueries({ queryKey: bankKey(id) });
      void queries.invalidateQueries({ queryKey: projectsKey(id) });
    },
  });
}

export function useRulePreview(ruleId: string | null) {
  const { id } = useOrganization();
  return useQuery({
    queryKey: [...rulesKey(id), "preview", ruleId],
    queryFn: ({ signal }) =>
      send(
        api.POST("/v1/rules/{rule_id}/preview", {
          signal,
          params: { header: { "X-Org-Id": id }, path: { rule_id: ruleId! } },
        }),
      ),
    enabled: ruleId !== null,
  });
}

// Projects and client statements

export function useProjectSummary(projectId: string, month: string | null) {
  const { id } = useOrganization();
  return useQuery({
    queryKey: [...projectsKey(id), projectId, "summary", month],
    queryFn: ({ signal }) =>
      send(
        api.GET("/v1/projects/{project_id}/summary", {
          signal,
          params: { header: { "X-Org-Id": id }, path: { project_id: projectId }, query: { month } },
        }),
      ),
    placeholderData: keepPreviousData,
  });
}

export function useStatements(projectId: string) {
  const { id } = useOrganization();
  return useQuery({
    queryKey: [...statementsKey(id), "of", projectId],
    queryFn: ({ signal }) =>
      send(
        api.GET("/v1/projects/{project_id}/statements", {
          signal,
          params: { header: { "X-Org-Id": id }, path: { project_id: projectId } },
        }),
      ),
  });
}

export function useStatement(statementId: string | null) {
  const { id } = useOrganization();
  return useQuery({
    queryKey: [...statementsKey(id), statementId],
    queryFn: ({ signal }) =>
      send(
        api.GET("/v1/statements/{statement_id}", {
          signal,
          params: { header: { "X-Org-Id": id }, path: { statement_id: statementId! } },
        }),
      ),
    enabled: statementId !== null,
  });
}

type StatementChange =
  | { action: "draft"; projectId: string; period: string }
  | { action: "markup" | "issue" | "void"; statementId: string; body: Schemas["StatementEdit"] };

export function useChangeStatement() {
  const { id } = useOrganization();
  const queries = useQueryClient();
  const changed = useSpendChanged();
  return useMutation({
    mutationFn: (change: StatementChange) => {
      const header = { "X-Org-Id": id };
      if (change.action === "draft") {
        return send(
          api.POST("/v1/projects/{project_id}/statements", {
            body: { period: change.period },
            params: { header, path: { project_id: change.projectId } },
          }),
        );
      }
      const params = { header, path: { statement_id: change.statementId } };
      if (change.action === "markup") {
        return send(api.PATCH("/v1/statements/{statement_id}", { params, body: change.body }));
      }
      if (change.action === "issue") {
        return send(api.POST("/v1/statements/{statement_id}/issue", { params, body: change.body }));
      }
      return send(api.POST("/v1/statements/{statement_id}/void", { params, body: change.body }));
    },
    onSuccess: (statement) => {
      queries.setQueryData([...statementsKey(id), statement.id], statement);
      changed();
    },
  });
}

/** The statement as a CSV file, fetched with the person's session and saved by the browser. */
export function useStatementCsv() {
  const { id } = useOrganization();
  return useMutation({
    mutationFn: async ({ statementId, name }: { statementId: string; name: string }) => {
      const text = await send(
        api.GET("/v1/statements/{statement_id}/csv", {
          params: { header: { "X-Org-Id": id }, path: { statement_id: statementId } },
          parseAs: "text",
        }),
      );
      const link = document.createElement("a");
      const url = URL.createObjectURL(new Blob([text as string], { type: "text/csv" }));
      link.href = url;
      link.download = name;
      link.click();
      // Some browsers start the download after click returns, so let go of the file a bit later.
      setTimeout(() => URL.revokeObjectURL(url), 10_000);
    },
  });
}
