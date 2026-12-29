"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { api, send } from "@/lib/api/client";
import type { components } from "@/lib/api/schema";
import { useOrganization } from "@/lib/organization";
import { chosenOrganization } from "@/lib/stored";

type SampleScenario = components["schemas"]["SampleScenario"];

export const SAMPLE_COMPANIES: readonly { scenario: SampleScenario; name: string }[] = [
  { scenario: "school", name: "The Horizon School (sample)" },
  { scenario: "northstar", name: "Northstar Labs (sample)" },
];

/** After opening or resetting it, show the new sample company's Overview. */
function useGoTo() {
  const queries = useQueryClient();
  const router = useRouter();
  return async ({ id }: { id: string }) => {
    await queries.invalidateQueries({
      predicate: ({ queryKey }) => queryKey[1] === "me",
    });
    chosenOrganization.write(id);
    router.push("/");
  };
}

/** Create the chosen demo on first use, or reopen its latest copy. */
export function useOpenSample() {
  const goTo = useGoTo();
  return useMutation({
    mutationFn: (scenario: SampleScenario) => send(api.POST("/v1/sample", { params: { query: { scenario } } })),
    onSuccess: goTo,
  });
}

/** Only for a sample company, and only its owner. The server checks both. */
export function useResetSample() {
  const { id } = useOrganization();
  const goTo = useGoTo();
  return useMutation({
    mutationFn: () =>
      send(
        api.POST("/v1/sample/reset", {
          params: { header: { "X-Org-Id": id } },
        }),
      ),
    onSuccess: goTo,
  });
}
