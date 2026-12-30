"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, send } from "@/lib/api/client";
import { ApiError, offline } from "@/lib/api/errors";
import type { components } from "@/lib/api/schema";
import { useOrganization } from "@/lib/organization";
import { MAX_BYTES } from "@/lib/photo";
import { simpleKey } from "@/lib/simple";

type S = components["schemas"];
export type Departments = S["DepartmentsOut"];
export type Approvals = S["ApprovalsOut"];
export type RequestRow = S["RequestRow"];
export type RequestView = S["RequestOut"];
export type RequestIn = S["RequestIn"];
export type LinkChoice = S["LinkOut"];
/** A person or a department to send a request to. */
export type Target = { to_user_id: string } | { to_department_id: string };

function useHeader() {
  const { id } = useOrganization();
  return { id, header: { "X-Org-Id": id } };
}

const approvalsKey = (id: string) => [...simpleKey(id), "approvals"] as const;

function useRefreshApprovals() {
  const { id } = useHeader();
  const queries = useQueryClient();
  return () => queries.invalidateQueries({ queryKey: simpleKey(id) });
}

export function useDepartments() {
  const { id, header } = useHeader();
  return useQuery({
    queryKey: [...simpleKey(id), "departments"],
    queryFn: ({ signal }) => send(api.GET("/v1/departments", { signal, params: { header } })),
  });
}

export function useAddDepartment() {
  const { header } = useHeader();
  const refresh = useRefreshApprovals();
  return useMutation({
    mutationFn: (name: string) => send(api.POST("/v1/departments", { params: { header }, body: { name } })),
    onSuccess: () => refresh(),
  });
}

export function usePlaceMember() {
  const { header } = useHeader();
  const refresh = useRefreshApprovals();
  return useMutation({
    mutationFn: ({ userId, departmentId }: { userId: string; departmentId: string | null }) =>
      send(
        api.PUT("/v1/members/{user_id}/department", {
          params: { header, path: { user_id: userId } },
          body: { department_id: departmentId },
        }),
      ),
    onSuccess: () => refresh(),
  });
}

export function useSetDepartmentHead() {
  const { header } = useHeader();
  const refresh = useRefreshApprovals();
  return useMutation({
    mutationFn: ({ departmentId, userId }: { departmentId: string; userId: string | null }) =>
      send(
        api.PUT("/v1/departments/{department_id}/head", {
          params: { header, path: { department_id: departmentId } },
          body: { user_id: userId },
        }),
      ),
    onSuccess: () => refresh(),
  });
}

/** Waiting for me, and sent by me. Also gives the count beside Approvals in the menu. */
export function useApprovals(live = false) {
  const { id, header } = useHeader();
  return useQuery({
    queryKey: approvalsKey(id),
    queryFn: ({ signal }) => send(api.GET("/v1/approvals", { signal, params: { header } })),
    refetchInterval: live ? 5_000 : 60_000,
  });
}

export function useApproval(requestId: string) {
  const { id, header } = useHeader();
  return useQuery({
    queryKey: [...approvalsKey(id), requestId],
    queryFn: ({ signal }) =>
      send(api.GET("/v1/approvals/{request_id}", { signal, params: { header, path: { request_id: requestId } } })),
    retry: (count, error) => !(error instanceof ApiError && error.status === 404) && count < 2,
    refetchInterval: (query) => (query.state.data?.state === "waiting" ? 5_000 : false),
  });
}

export function useLinkChoices(enabled: boolean) {
  const { id, header } = useHeader();
  return useQuery({
    queryKey: [...simpleKey(id), "approval-links"],
    queryFn: ({ signal }) => send(api.GET("/v1/approval-links", { signal, params: { header } })),
    enabled,
  });
}

export function useApprovalFile() {
  const { header } = useHeader();
  return (requestId: string, receipt = false) => {
    const path = receipt ? "/v1/approvals/{request_id}/receipt-file" : "/v1/approvals/{request_id}/file";
    return send(api.GET(path, { params: { header, path: { request_id: requestId } } }));
  };
}

const FILE_TYPES = ["application/pdf", "image/jpeg", "image/png", "image/webp"];

/** Send a new request, with its file first when there is one. The file is never read by AI. */
export function useSendRequest() {
  const { header } = useHeader();
  const refresh = useRefreshApprovals();
  return useMutation({
    mutationFn: async ({ body, file }: { body: RequestIn; file: File | null }) => {
      let upload: Pick<RequestIn, "upload_id" | "file_name"> = {};
      if (file) {
        if (!FILE_TYPES.includes(file.type))
          throw new ApiError(422, "wrong_type", "Attach a PDF or a photo (JPEG, PNG or WebP).");
        if (file.size > MAX_BYTES) throw new ApiError(422, "too_large", "This file is larger than 10 MB.");
        if (file.size === 0) throw new ApiError(422, "empty", "This file is empty. Choose it again.");
        const link = await send(
          api.POST("/v1/documents/upload-url", { params: { header }, body: { size_bytes: file.size } }),
        );
        const sent = await fetch(link.url, {
          method: "PUT",
          headers: { "Content-Type": file.type },
          body: file,
        }).catch(() => {
          throw offline();
        });
        if (!sent.ok) throw new ApiError(503, "storage_unavailable", "File storage didn't answer. Try again.");
        upload = { upload_id: link.upload_id, file_name: file.name };
      }
      return send(api.POST("/v1/approvals", { params: { header }, body: { ...body, ...upload } }));
    },
    onSuccess: () => refresh(),
  });
}

export type Act =
  | { kind: "approve"; version: number; note: string; next: Target | null }
  | { kind: "forward"; version: number; note: string; to: Target }
  | { kind: "reject"; version: number; reason: string };

export function useAct(requestId: string) {
  const { header } = useHeader();
  const refresh = useRefreshApprovals();
  return useMutation({
    mutationFn: (act: Act) => {
      const params = { header, path: { request_id: requestId } };
      if (act.kind === "approve") {
        const next =
          act.next && "to_user_id" in act.next
            ? { next_user_id: act.next.to_user_id }
            : act.next
              ? { next_department_id: act.next.to_department_id }
              : {};
        return send(
          api.POST("/v1/approvals/{request_id}/approve", {
            params,
            body: { version: act.version, note: act.note || null, ...next },
          }),
        );
      }
      if (act.kind === "forward")
        return send(
          api.POST("/v1/approvals/{request_id}/forward", {
            params,
            body: { version: act.version, note: act.note, ...act.to },
          }),
        );
      return send(
        api.POST("/v1/approvals/{request_id}/reject", { params, body: { version: act.version, reason: act.reason } }),
      );
    },
    onSettled: () => refresh(),
  });
}
