"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { Button, LinkButton } from "@/components/ui/button";
import { cardClass } from "@/components/ui/card";
import { cn } from "@/components/ui/cn";
import { ListRow } from "@/components/ui/list-row";
import { Pill } from "@/components/ui/pill";
import { ProjectDot, projectColor } from "@/components/ui/project-color";
import { Loading, Message, PageHead, Skeleton } from "@/components/ui/states";
import { useToast } from "@/components/ui/toast";
import type { Project } from "@/lib/api/client";
import { messageOf } from "@/lib/api/errors";
import { formatMoney } from "@/lib/money";
import { useOrganization } from "@/lib/organization";
import { useEditProject, useProjects } from "@/lib/queries";
import { formatDate, plural } from "@/lib/words";
import { NewProjectDialog } from "./new-project-dialog";
import { ProjectDrawer } from "./project-drawer";

export function ProjectsScreen({
  openProject,
  startAdding = false,
}: {
  openProject: string | null;
  startAdding?: boolean;
}) {
  const { role, name } = useOrganization();
  if (role !== "owner") {
    return (
      <>
        <PageHead title="Projects" />
        <Message
          title="Only owners can see projects."
          detail={`You're a member of ${name}. If you need to see project budgets, ask an owner.`}
        />
      </>
    );
  }
  return <OwnerProjects openProject={openProject} startAdding={startAdding} />;
}

const summary = (projects: Project[]) => {
  const internal = projects.filter((project) => project.client_id === null).length;
  const client = projects.length - internal;
  return [client && plural(client, "client project"), internal && `${internal} internal`]
    .filter(Boolean)
    .join(" and ");
};

function OwnerProjects({ openProject, startAdding }: { openProject: string | null; startAdding: boolean }) {
  const router = useRouter();
  const [archived, setArchived] = useState(false);
  const [adding, setAdding] = useState(startAdding);
  const projects = useProjects({ archived });
  const items = projects.data?.items;
  const complete = items !== undefined && !projects.hasNextPage;

  const add = (
    <Button look="primary" onClick={() => setAdding(true)}>
      New project
    </Button>
  );

  return (
    <>
      <PageHead
        title="Projects"
        detail={!archived && complete && items.length > 0 ? `${summary(items)}.` : undefined}
        actions={add}
      />
      <div role="group" aria-label="Which projects" className="mb-3.5 flex gap-1.5">
        <Pill pressed={!archived} onClick={() => setArchived(false)}>
          Active
        </Pill>
        <Pill pressed={archived} onClick={() => setArchived(true)}>
          Archived
        </Pill>
      </div>

      {projects.isPending ? (
        <Loading label="Loading projects">
          <div className="grid gap-2.5 min-[761px]:grid-cols-2">
            <Skeleton className="h-[150px]" />
            <Skeleton className="h-[150px]" />
          </div>
        </Loading>
      ) : !items ? (
        <Message
          alert
          title={messageOf(projects.error)}
          action={
            <Button busy={projects.isFetching} onClick={() => projects.refetch()}>
              Try again
            </Button>
          }
        />
      ) : items.length === 0 ? (
        archived ? (
          <Message
            title="Nothing is archived."
            detail="Archive a project when the work is done. Its history stays."
          />
        ) : (
          <Message
            title="No projects yet."
            detail="Add one for each client job, and one for your own costs, such as rent."
            action={add}
          />
        )
      ) : archived ? (
        <ArchivedList projects={items} />
      ) : (
        <div className="grid gap-2.5 min-[761px]:grid-cols-2">
          {items.map((project) => (
            <ProjectCard key={project.id} project={project} />
          ))}
        </div>
      )}

      {projects.hasNextPage && (
        <Button
          className="mt-4"
          busy={projects.isFetchingNextPage}
          onClick={() => projects.fetchNextPage()}
        >
          Show more
        </Button>
      )}

      <NewProjectDialog open={adding} onClose={() => setAdding(false)} />
      <ProjectDrawer
        projectId={openProject}
        onClose={() => router.replace("/projects", { scroll: false })}
      />
    </>
  );
}

function ProjectCard({ project }: { project: Project }) {
  const { budget, monthly_fee: fee, headcount, spent_this_month: spent } = project;
  const facts = [
    project.client_name ?? "Internal",
    fee && `${formatMoney(fee, { trim: true })} monthly fee`,
    headcount !== null && (headcount === 1 ? "1 person" : `${headcount} people`),
  ];
  return (
    <Link href={`/projects/${project.id}`} className={cn(cardClass, "block hover:border-line-strong")}>
      <h2 className="mb-3.5 flex items-center gap-2">
        <ProjectDot slot={project.color_slot} />
        <span className="truncate">{project.name}</span>
      </h2>
      <p className="text-figure tabular-nums">{formatMoney(spent, { trim: true })}</p>
      <p className="text-ink-2">
        {budget
          ? `spent this month, of a ${formatMoney(budget, { trim: true })} budget`
          : "spent this month, no budget set"}
      </p>
      {budget && budget.amount_minor > 0 && (
        <div
          role="img"
          aria-label={`${Math.round((spent.amount_minor * 100) / budget.amount_minor)}% of the budget`}
          className="mt-2 h-1.5 overflow-hidden rounded-[3px] bg-selected"
        >
          <span
            className={cn("block h-full", spent.amount_minor > budget.amount_minor ? "bg-bad" : projectColor(project.color_slot))}
            style={{ width: `${Math.min(100, (spent.amount_minor * 100) / budget.amount_minor)}%` }}
          />
        </div>
      )}
      <p className="mt-3 truncate text-small text-ink-2 tabular-nums">
        {facts.filter(Boolean).join(", ")}
      </p>
    </Link>
  );
}

function ArchivedList({ projects }: { projects: Project[] }) {
  const { timezone } = useOrganization();
  const edit = useEditProject();
  const say = useToast();
  const restore = (project: Project) =>
    edit.mutate(
      { projectId: project.id, body: { version: project.version, archived: false } },
      {
        onSuccess: () => say(`Restored ${project.name}`),
        onError: (error) => say(messageOf(error)),
      },
    );
  return (
    <ul>
      {projects.map((project) => (
        <ListRow
          key={project.id}
          leading={<ProjectDot slot={null} />}
          title={project.name}
          detail={`${project.client_name ?? "Internal"}, archived ${formatDate(project.archived_at!, timezone)}`}
          trailing={
            <LinkButton
              aria-label={`Restore ${project.name}`}
              disabled={edit.isPending}
              onClick={() => restore(project)}
            >
              Restore
            </LinkButton>
          }
        />
      ))}
    </ul>
  );
}
