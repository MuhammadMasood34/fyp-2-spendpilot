import type { Metadata } from "next";
import { ProjectPage } from "@/components/projects/project-page";

export const metadata: Metadata = { title: "Project" };

export default async function OneProjectPage({ params, searchParams }: PageProps<"/projects/[projectId]">) {
  const { projectId } = await params;
  const { month } = await searchParams;
  return <ProjectPage projectId={projectId} month={typeof month === "string" ? month : null} />;
}
