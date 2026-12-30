"use client";

import { useQueryClient } from "@tanstack/react-query";
import { createContext, useCallback, useContext, useRef, useState, type ReactNode } from "react";
import { api, send, type InboxRow } from "@/lib/api/client";
import { ApiError, messageOf, offline } from "@/lib/api/errors";
import { inboxKey } from "@/lib/inbox";
import { useOrganization } from "@/lib/organization";
import { HEIC_MESSAGE, isHeic, MAX_BYTES, toJpeg } from "@/lib/photo";

export type Upload = {
  id: number;
  name: string;
  state: "waiting" | "sending" | "checking" | "added" | "already" | "failed";
  /** How much of the file has really been sent, from 0 to 100. */
  percent: number;
  message?: string;
  canRetry?: boolean;
  /** Missing when the receipt belongs to someone whose receipts you may not see. */
  document?: InboxRow | null;
};

export type UploadKind = "receipt" | "payment";
type Job = { file: File; projectId: string | null; kind: UploadKind; uploadId?: string };
type Uploads = {
  uploads: Upload[];
  add: (files: Iterable<File>, projectId: string | null, kind?: UploadKind) => void;
  retry: (id: number) => void;
  clearFinished: () => void;
};

const AT_ONCE = 3;
const UploadsContext = createContext<Uploads | null>(null);

export function useUploads(): Uploads {
  const uploads = useContext(UploadsContext);
  if (!uploads) throw new Error("useUploads needs the app shell around it");
  return uploads;
}

/** Keeps files going while you look at another screen. Each one succeeds or fails by itself. */
export function UploadsProvider({ children }: { children: ReactNode }) {
  const { id: orgId } = useOrganization();
  const queries = useQueryClient();
  const [uploads, setUploads] = useState<Upload[]>([]);
  const jobs = useRef(new Map<number, Job>());
  const queue = useRef<number[]>([]);
  const running = useRef(0);
  const lastId = useRef(0);

  const change = useCallback(
    (id: number, next: Partial<Upload>) =>
      setUploads((all) => all.map((one) => (one.id === id ? { ...one, ...next } : one))),
    [],
  );

  const run = useCallback(
    async (id: number) => {
      const job = jobs.current.get(id)!;
      try {
        const { result, document } = await upload(orgId, job, (percent) =>
          change(id, percent < 100 ? { state: "sending", percent } : { state: "checking", percent }),
        );
        change(id, { state: result === "added" ? "added" : "already", document });
        jobs.current.delete(id);
        void queries.invalidateQueries({ queryKey: inboxKey(orgId) });
      } catch (error) {
        change(id, { state: "failed", message: messageOf(error), canRetry: worthRetrying(error) });
      }
    },
    [change, orgId, queries],
  );

  /** Takes files from the queue until it is empty. A few of these run at once. */
  const work = useCallback(async () => {
    running.current += 1;
    for (let id = queue.current.shift(); id !== undefined; id = queue.current.shift()) await run(id);
    running.current -= 1;
  }, [run]);

  const start = useCallback(() => {
    const free = Math.min(AT_ONCE - running.current, queue.current.length);
    for (let count = 0; count < free; count += 1) void work();
  }, [work]);

  const add = useCallback(
    (files: Iterable<File>, projectId: string | null, kind: UploadKind = "receipt") => {
      const fresh = Array.from(files, (file): Upload => {
        const id = ++lastId.current;
        jobs.current.set(id, { file, projectId, kind });
        queue.current.push(id);
        return { id, name: file.name, state: "waiting", percent: 0 };
      });
      setUploads((all) => [...all, ...fresh]);
      start();
    },
    [start],
  );

  const retry = useCallback(
    (id: number) => {
      change(id, { state: "waiting", percent: 0, message: undefined });
      queue.current.push(id);
      start();
    },
    [change, start],
  );

  const clearFinished = useCallback(
    () => setUploads((all) => all.filter(({ state }) => !["added", "already", "failed"].includes(state))),
    [],
  );

  return (
    <UploadsContext value={{ uploads, add, retry, clearFinished }}>{children}</UploadsContext>
  );
}

/** A refused file will be refused again. A lost connection or a busy server may not. */
const worthRetrying = (error: unknown) =>
  !(error instanceof ApiError) ||
  error.status === 0 ||
  error.status === 408 ||
  error.status === 429 ||
  error.status >= 500 ||
  error.code === "not_uploaded";

async function upload(orgId: string, job: Job, onPercent: (percent: number) => void) {
  const header = { "X-Org-Id": orgId };
  if (await isHeic(job.file)) {
    job.file = await toJpeg(job.file).catch(() => {
      throw new ApiError(422, "heic", HEIC_MESSAGE);
    });
  }
  if (job.file.size > MAX_BYTES) {
    throw new ApiError(422, "too_large", "This file is larger than 10 MB. Use a smaller copy.");
  }
  if (job.file.size === 0) {
    throw new ApiError(422, "empty", "This file is empty. Choose it again.");
  }

  // The last step can be repeated with the same upload, so a retry does not send the file twice.
  if (!job.uploadId) {
    onPercent(0);
    const link = await send(
      api.POST("/v1/documents/upload-url", {
        params: { header },
        body: { size_bytes: job.file.size },
        signal: AbortSignal.timeout(30000),
      }),
    );
    await put(link.url, job.file, onPercent);
    job.uploadId = link.upload_id;
  }
  onPercent(100);
  try {
    return await send(
      api.POST("/v1/documents", {
        params: { header },
        body: { upload_id: job.uploadId, file_name: job.file.name, project_id: job.projectId, kind: job.kind },
        signal: AbortSignal.timeout(45000),
      }),
    );
  } catch (error) {
    if (error instanceof ApiError && error.code === "not_uploaded") job.uploadId = undefined;
    throw error;
  }
}

/** fetch() cannot say how much has been sent, so this uses the older request. */
function put(url: string, file: File, onPercent: (percent: number) => void): Promise<void> {
  return new Promise((resolve, reject) => {
    const request = new XMLHttpRequest();
    request.open("PUT", url);
    request.timeout = 60000;
    request.setRequestHeader("Content-Type", file.type || "application/octet-stream");
    request.upload.onprogress = (event) => {
      if (event.lengthComputable) onPercent(Math.min(99, Math.floor((event.loaded / event.total) * 100)));
    };
    request.onload = () => {
      if (request.status < 300) resolve();
      else if (request.status < 500) {
        reject(
          new ApiError(422, "wrong_type", "This file can't be read here. Use a PDF, JPEG, PNG or WebP."),
        );
      } else reject(new ApiError(503, "storage_unavailable", "File storage didn't answer. Try again."));
    };
    request.onerror = () => reject(offline());
    request.ontimeout = () =>
      reject(new ApiError(408, "upload_timeout", "The upload took too long. Try again."));
    request.send(file);
  });
}
