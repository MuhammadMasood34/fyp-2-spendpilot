"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, send } from "@/lib/api/client";
import type { components } from "@/lib/api/schema";
import { bankKey } from "@/lib/inbox";
import { formatMoney } from "@/lib/money";
import { useOrganization } from "@/lib/organization";
import { formatDay, plural } from "@/lib/words";

export type MoneyFinder = components["schemas"]["MoneyFinderOut"];
export type Finding = components["schemas"]["FindingOut"];

/** Under the bank's key, so an approval, a split or a statement brings it up to date. */
export const finderKey = (orgId: string) => [...bankKey(orgId), "money-finder"] as const;

export function useMoneyFinder(enabled = true) {
  const { id } = useOrganization();
  return useQuery({
    queryKey: finderKey(id),
    queryFn: ({ signal }) =>
      send(api.GET("/v1/money-finder", { signal, params: { header: { "X-Org-Id": id } } })),
    enabled,
  });
}

export function useFindingAction() {
  const { id } = useOrganization();
  const queries = useQueryClient();
  return useMutation({
    mutationFn: ({ key, dismiss }: { key: string; dismiss: boolean }) =>
      send(
        api.POST(dismiss ? "/v1/money-finder/dismiss" : "/v1/money-finder/restore", {
          params: { header: { "X-Org-Id": id } },
          body: { key },
        }),
      ),
    onSuccess: (data) => queries.setQueryData(finderKey(id), data),
  });
}

const vendorName = (finding: Finding) => finding.vendor_names[0] ?? "A vendor";

/** The reason, in one plain sentence, written from the finding's data. */
export function reason(finding: Finding): string {
  const amount = formatMoney(finding.amount);
  switch (finding.kind) {
    case "unbilled": {
      const count = finding.charges.length;
      return `${amount} of billable costs on ${finding.project_name ?? "this project"}, from ${plural(count, "charge")}, ${count === 1 ? "is" : "are"} not on an issued client statement yet, so the client hasn't been asked to pay ${count === 1 ? "it" : "them"}.`;
    }
    case "double": {
      const [first, second] = finding.charges;
      const days = finding.days_apart ?? 0;
      const when = days === 0 ? "on the same day" : `${plural(days, "day")} apart`;
      const paid = second ? formatMoney(second.amount) : amount;
      return `${vendorName(finding)} charged ${paid} twice, ${when}${first ? ` (${formatDay(first.posted_on)}${second ? ` and ${formatDay(second.posted_on)}` : ""})` : ""}. If it was one bill, ask for the second back.`;
    }
    case "price": {
      const usual = finding.usual ? formatMoney(finding.usual) : "its usual amount";
      return `${vendorName(finding)} usually costs ${usual} a month, but its latest charge was ${amount} more. Check whether the plan or the number of seats changed.`;
    }
    case "overlap": {
      const [kept, ...others] = finding.vendor_names;
      const names = others.join(" and ");
      return `You pay for more than one ${finding.tool_kind ?? "kind of"} tool: ${kept ?? "one"} and ${names}. Dropping ${names} would save about ${amount} a month.`;
    }
  }
}

export const KIND_TITLES: Record<Finding["kind"], string> = {
  unbilled: "Not billed to the client yet",
  double: "Possible double charge",
  price: "Price went up",
  overlap: "Two tools for one job",
};
