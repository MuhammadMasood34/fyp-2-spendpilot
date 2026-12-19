"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { api, send } from "@/lib/api/client";
import { useOrganization } from "@/lib/organization";
import { chosenOrganization } from "@/lib/stored";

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

/** Your sample company, made the first time. Asking again opens the same one. */
export function useOpenSample() {
  const goTo = useGoTo();
  return useMutation({
    mutationFn: () => send(api.POST("/v1/sample")),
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
