"use client";

import {
  useInfiniteQuery,
  useMutation,
  useQuery,
  useQueryClient,
  type InfiniteData,
} from "@tanstack/react-query";
import { useState } from "react";
import { api, send, type Project } from "@/lib/api/client";
import type { components } from "@/lib/api/schema";
import { keyMaker } from "@/lib/idempotency";
import { useOrganization } from "@/lib/organization";
import { useSession } from "@/lib/session";

type Schemas = components["schemas"];

/** One key maker for as long as a form is open. */
const useKeyMaker = () => useState(() => keyMaker())[0];

/** Every query is stored under the person and organization it was read for. */
const keys = {
  me: (userId: string) => [userId, "me"] as const,
  projects: (orgId: string) => [orgId, "projects"] as const,
  clients: (orgId: string) => [orgId, "clients"] as const,
  invitations: (orgId: string) => [orgId, "invitations"] as const,
};

export function useMe() {
  const session = useSession();
  const userId = session.status === "signed-in" ? session.userId : "";
  return useQuery({
    queryKey: keys.me(userId),
    queryFn: ({ signal }) => send(api.GET("/v1/me", { signal })),
    enabled: userId !== "",
  });
}

export function useCreateOrganization() {
  const queries = useQueryClient();
  const key = useKeyMaker();
  return useMutation({
    mutationFn: (body: Schemas["OrganizationIn"]) =>
      send(
        api.POST("/v1/organizations", {
          body,
          params: { header: { "Idempotency-Key": key(body) } },
        }),
      ),
    // Wait for the fresh list, so the next screen already knows the new organization.
    onSuccess: () => queries.invalidateQueries({ predicate: ({ queryKey }) => queryKey[1] === "me" }),
  });
}

const nextCursor = (page: { next_cursor: string | null }) => page.next_cursor ?? undefined;
export const allItems = <T>(data: InfiniteData<{ items: T[] }>): T[] =>
  data.pages.flatMap((page) => page.items);

export function useProjects({ archived = false, enabled = true } = {}) {
  const { id } = useOrganization();
  return useInfiniteQuery({
    queryKey: [...keys.projects(id), { archived }],
    queryFn: ({ pageParam, signal }) =>
      send(
        api.GET("/v1/projects", {
          signal,
          params: { header: { "X-Org-Id": id }, query: { archived, cursor: pageParam } },
        }),
      ),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: nextCursor,
    select: (data) => ({ items: allItems(data) }),
    enabled,
  });
}

export function useProject(projectId: string) {
  const { id } = useOrganization();
  return useQuery({
    queryKey: [...keys.projects(id), projectId],
    queryFn: ({ signal }) =>
      send(
        api.GET("/v1/projects/{project_id}", {
          signal,
          params: { header: { "X-Org-Id": id }, path: { project_id: projectId } },
        }),
      ),
  });
}

/** Keep the open project in step with what was just saved, then refresh the lists. */
function useProjectSaved() {
  const { id } = useOrganization();
  const queries = useQueryClient();
  return (project: Project) => {
    queries.setQueryData([...keys.projects(id), project.id], project);
    return queries.invalidateQueries({ queryKey: keys.projects(id) });
  };
}

export function useCreateProject() {
  const { id } = useOrganization();
  const key = useKeyMaker();
  const saved = useProjectSaved();
  return useMutation({
    mutationFn: (body: Schemas["ProjectIn"]) =>
      send(
        api.POST("/v1/projects", {
          body,
          params: { header: { "X-Org-Id": id, "Idempotency-Key": key(body) } },
        }),
      ),
    onSuccess: saved,
  });
}

export function useEditProject() {
  const { id } = useOrganization();
  const saved = useProjectSaved();
  return useMutation({
    mutationFn: ({ projectId, body }: { projectId: string; body: Schemas["ProjectEdit"] }) =>
      send(
        api.PATCH("/v1/projects/{project_id}", {
          body,
          params: { header: { "X-Org-Id": id }, path: { project_id: projectId } },
        }),
      ),
    onSuccess: saved,
  });
}

/** Every client, for choosing one. Reads all the pages. */
export function useClients() {
  const { id } = useOrganization();
  return useQuery({
    queryKey: keys.clients(id),
    queryFn: async ({ signal }) => {
      const clients: Schemas["ClientOut"][] = [];
      let cursor: string | undefined;
      do {
        const page = await send(
          api.GET("/v1/clients", {
            signal,
            params: { header: { "X-Org-Id": id }, query: { cursor } },
          }),
        );
        clients.push(...page.items);
        cursor = nextCursor(page);
      } while (cursor);
      return clients;
    },
  });
}

export function useCreateClient() {
  const { id } = useOrganization();
  const key = useKeyMaker();
  const queries = useQueryClient();
  return useMutation({
    mutationFn: (body: Schemas["ClientIn"]) =>
      send(
        api.POST("/v1/clients", {
          body,
          params: { header: { "X-Org-Id": id, "Idempotency-Key": key(body) } },
        }),
      ),
    onSuccess: () => queries.invalidateQueries({ queryKey: keys.clients(id) }),
  });
}

export function useInvitations({ enabled = true } = {}) {
  const { id } = useOrganization();
  return useInfiniteQuery({
    queryKey: keys.invitations(id),
    queryFn: ({ pageParam, signal }) =>
      send(
        api.GET("/v1/invitations", {
          signal,
          params: { header: { "X-Org-Id": id }, query: { cursor: pageParam } },
        }),
      ),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: nextCursor,
    select: (data) => ({ items: allItems(data) }),
    enabled,
  });
}

export function useCreateInvitation() {
  const { id } = useOrganization();
  const key = useKeyMaker();
  const queries = useQueryClient();
  return useMutation({
    mutationFn: (body: Schemas["InvitationIn"]) =>
      send(
        api.POST("/v1/invitations", {
          body,
          params: { header: { "X-Org-Id": id, "Idempotency-Key": key(body) } },
        }),
      ),
    onSuccess: () => void queries.invalidateQueries({ queryKey: keys.invitations(id) }),
    // The answer holds the link's secret. Forget it as soon as the dialog closes.
    gcTime: 0,
  });
}

export function useRevokeInvitation() {
  const { id } = useOrganization();
  const queries = useQueryClient();
  return useMutation({
    mutationFn: (invitationId: string) =>
      send(
        api.POST("/v1/invitations/{invitation_id}/revoke", {
          params: { header: { "X-Org-Id": id }, path: { invitation_id: invitationId } },
        }),
      ),
    onSettled: () => queries.invalidateQueries({ queryKey: keys.invitations(id) }),
  });
}

export function useInvitationPreview(token: string | null) {
  const session = useSession();
  return useQuery({
    queryKey: [session.status === "signed-in" ? session.userId : "", "invitation", token],
    queryFn: ({ signal }) =>
      send(api.POST("/v1/invitations/preview", { signal, body: { token: token! } })),
    enabled: session.status === "signed-in" && token !== null,
    gcTime: 0,
  });
}

export function useAcceptInvitation() {
  const queries = useQueryClient();
  return useMutation({
    mutationFn: (token: string) => send(api.POST("/v1/invitations/accept", { body: { token } })),
    onSuccess: () => queries.invalidateQueries({ predicate: ({ queryKey }) => queryKey[1] === "me" }),
  });
}
