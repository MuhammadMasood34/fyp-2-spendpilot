import type { Metadata } from "next";
import { ProjectsScreen } from "@/components/projects/projects-screen";

export const metadata: Metadata = { title: "Projects" };

export default async function ProjectsPage({ searchParams }: PageProps<"/projects">) {
  const { project, new: adding } = await searchParams;
  return (
    <ProjectsScreen openProject={typeof project === "string" ? project : null} startAdding={adding === "1"} />
  );
}
