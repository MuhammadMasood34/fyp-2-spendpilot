"use client";

import Link from "next/link";
import { useRef, useState } from "react";
import { Button, LinkButton } from "@/components/ui/button";
import { cn } from "@/components/ui/cn";
import { SelectField } from "@/components/ui/field";
import { Flag, Spinner, Tick } from "@/components/ui/icons";
import { ListRow } from "@/components/ui/list-row";
import { Dialog } from "@/components/ui/overlay";
import { useProjectNames } from "@/lib/inbox";
import { accepted } from "@/lib/photo";
import { useUploads, type Upload } from "@/lib/uploads";

const onPhone = () => window.matchMedia("(pointer: coarse)").matches;

export function AddReceipts({ open, onClose }: { open: boolean; onClose: () => void }) {
  const { uploads, add, retry, clearFinished } = useUploads();
  const projects = useProjectNames(open);
  const [project, setProject] = useState("");
  const [over, setOver] = useState(false);
  const picker = useRef<HTMLInputElement>(null);
  const camera = useRef<HTMLInputElement>(null);

  const take = (files: FileList | null) => {
    if (files?.length) add(files, project || null);
  };
  const close = () => {
    clearFinished();
    onClose();
  };

  return (
    <Dialog
      open={open}
      onClose={close}
      title="Add receipts"
      detail="PDF, JPEG, PNG or WebP, up to 10 MB each."
    >
      {(projects.data?.length ?? 0) > 0 && (
        <div className="mb-4">
          <SelectField
            label="Project"
            hint="Optional. It applies to the files you add next."
            value={project}
            onChange={(event) => setProject(event.target.value)}
          >
            <option value="">Decide later</option>
            {projects.data!.map(({ id, name }) => (
              <option key={id} value={id}>
                {name}
              </option>
            ))}
          </SelectField>
        </div>
      )}
      <div
        onDragOver={(event) => {
          event.preventDefault();
          setOver(true);
        }}
        onDragLeave={() => setOver(false)}
        onDrop={(event) => {
          event.preventDefault();
          setOver(false);
          take(event.dataTransfer.files);
        }}
        className={cn(
          "flex flex-wrap items-center gap-2 rounded-box border border-dashed border-line-strong p-5",
          over && "bg-hover",
        )}
      >
        <Button
          look="primary"
          onClick={() => {
            picker.current!.accept = accepted(onPhone());
            picker.current!.click();
          }}
        >
          Choose files
        </Button>
        <span className="hidden pointer-coarse:inline">
          <Button onClick={() => camera.current!.click()}>Take a photo</Button>
        </span>
        <span className="text-small text-ink-2 pointer-coarse:hidden">or drop them here</span>
        <input
          ref={picker}
          type="file"
          multiple
          hidden
          aria-label="Receipt files"
          onChange={(event) => {
            take(event.target.files);
            event.target.value = "";
          }}
        />
        <input
          ref={camera}
          type="file"
          accept="image/jpeg"
          capture="environment"
          hidden
          aria-label="Receipt photo"
          onChange={(event) => {
            take(event.target.files);
            event.target.value = "";
          }}
        />
      </div>
      {uploads.length > 0 && (
        <>
          <ul className="mt-4" aria-label="Files">
            {uploads.map((one) => (
              <UploadRow key={one.id} upload={one} retry={() => retry(one.id)} close={close} />
            ))}
          </ul>
          <p className="mt-3 text-small text-ink-2">
            You can close this. Files keep going, and receipts appear in the Inbox.
          </p>
        </>
      )}
    </Dialog>
  );
}

const WORDS: Record<Upload["state"], string> = {
  waiting: "Waiting",
  sending: "Sending",
  checking: "Checking the file",
  added: "Added",
  already: "Already added",
  failed: "Not added",
};

function UploadRow({ upload, retry, close }: { upload: Upload; retry: () => void; close: () => void }) {
  const { name, state, percent, message, canRetry, document } = upload;
  const finished = state === "added" || state === "already";
  return (
    <ListRow
      leading={
        finished ? <Tick /> : state === "failed" ? <Flag /> : <Spinner />
      }
      title={name}
      detail={
        <span role="status" className={cn("block whitespace-normal", state === "failed" && "text-bad")}>
          {message ?? WORDS[state]}
          {state === "sending" && ` ${percent}%`}
        </span>
      }
      trailing={
        finished && document ? (
          <Link
            href={{ pathname: "/inbox", query: { receipt: document.id } }}
            onClick={close}
            className="text-small text-accent underline-offset-3 hover:underline"
          >
            {state === "already" ? "See the original" : "Open"}
          </Link>
        ) : state === "failed" && canRetry ? (
          <LinkButton className="text-small" onClick={retry}>
            Try again
          </LinkButton>
        ) : undefined
      }
    />
  );
}
