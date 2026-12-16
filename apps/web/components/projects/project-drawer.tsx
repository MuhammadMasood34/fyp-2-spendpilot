"use client";

import { useState } from "react";
import { Button } from "@/components/ui/button";
import { FormError } from "@/components/ui/field";
import { Drawer } from "@/components/ui/overlay";
import { Loading, Message, Skeleton } from "@/components/ui/states";
import { useToast } from "@/components/ui/toast";
import type { Project } from "@/lib/api/client";
import { hasCode, messageOf } from "@/lib/api/errors";
import { useEditProject, useProject } from "@/lib/queries";
import { ProjectForm } from "./project-form";

type Props = { projectId: string | null; onClose: () => void };

export function ProjectDrawer({ projectId, onClose }: Props) {
  if (projectId === null) return null;
  return <OpenDrawer key={projectId} projectId={projectId} onClose={onClose} />;
}

function OpenDrawer({ projectId, onClose }: { projectId: string; onClose: () => void }) {
  const project = useProject(projectId);
  const say = useToast();
  // The form keeps the project it opened with, so a background refresh never wipes what is being
  // typed. Only loading the latest on purpose starts it again.
  const [round, setRound] = useState(0);
  async function loadLatest() {
    const { error } = await project.refetch();
    if (error) say(messageOf(error));
    else setRound((last) => last + 1);
  }
  return (
    <Drawer
      open
      onClose={onClose}
      title={project.data?.name ?? "Project"}
      detail={project.data && (project.data.client_name ?? "Internal project")}
    >
      {project.data ? (
        <Editor
          key={round}
          opened={project.data}
          loadLatest={loadLatest}
          onClose={onClose}
        />
      ) : project.isError ? (
        <Message
          alert
          title={messageOf(project.error)}
          action={
            hasCode(project.error, "not_found") ? (
              <Button onClick={onClose}>Back to projects</Button>
            ) : (
              <Button busy={project.isFetching} onClick={() => project.refetch()}>
                Try again
              </Button>
            )
          }
        />
      ) : (
        <Loading label="Loading the project">
          <Skeleton className="h-80" />
        </Loading>
      )}
    </Drawer>
  );
}

type EditorProps = { opened: Project; loadLatest: () => Promise<void>; onClose: () => void };

function Editor({ opened, loadLatest, onClose }: EditorProps) {
  const [project] = useState(opened);
  const edit = useEditProject();
  const say = useToast();
  const [stale, setStale] = useState("");
  const [archiveError, setArchiveError] = useState("");
  const archived = project.archived_at !== null;

  const setArchived = (from: Project, next: boolean) =>
    edit.mutateAsync({ projectId: from.id, body: { version: from.version, archived: next } });

  async function archive() {
    setArchiveError("");
    try {
      const after = await setArchived(project, !archived);
      onClose();
      if (archived) {
        say(`Restored ${after.name}`);
      } else {
        say(`Archived ${after.name}`, () => {
          setArchived(after, false).then(
            () => say(`Restored ${after.name}`),
            (error: unknown) => say(messageOf(error)),
          );
        });
      }
    } catch (error) {
      if (hasCode(error, "stale_version")) setStale(messageOf(error));
      else setArchiveError(messageOf(error));
    }
  }

  if (stale) {
    return (
      <Message
        alert
        title={stale}
        detail="Your changes here were not saved."
        action={
          <Button look="primary" onClick={loadLatest}>
            Load the latest
          </Button>
        }
      />
    );
  }

  return (
    <>
      <ProjectForm
        project={project}
        action="Save changes"
        save={async (values) => {
          try {
            await edit.mutateAsync({
              projectId: project.id,
              body: { version: project.version, ...values },
            });
          } catch (error) {
            if (!hasCode(error, "stale_version")) throw error;
            setStale(messageOf(error));
            return;
          }
          say("Saved changes");
          onClose();
        }}
      >
        <Button onClick={archive} busy={edit.isPending}>
          {archived ? "Restore" : "Archive"}
        </Button>
      </ProjectForm>
      {archiveError && (
        <div className="mt-4">
          <FormError>{archiveError}</FormError>
        </div>
      )}
    </>
  );
}
