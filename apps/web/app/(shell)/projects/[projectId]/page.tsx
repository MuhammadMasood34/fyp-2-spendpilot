import type { Metadata } from "next";
import { ProjectScreen } from "@/components/simple/projects";

export const metadata: Metadata = { title: "Project" };

export default async function OneProjectPage({ params }: PageProps<"/projects/[projectId]">) {
  const { projectId } = await params;
  return <ProjectScreen projectId={projectId} />;
}
