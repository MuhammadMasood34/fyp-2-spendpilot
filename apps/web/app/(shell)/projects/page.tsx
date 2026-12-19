import type { Metadata } from "next";
import { ProjectsScreen } from "@/components/simple/projects";

export const metadata: Metadata = { title: "Projects" };

export default function ProjectsPage() {
  return <ProjectsScreen />;
}
