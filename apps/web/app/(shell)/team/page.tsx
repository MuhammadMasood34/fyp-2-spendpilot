import type { Metadata } from "next";
import { TeamScreen } from "@/components/simple/team";

export const metadata: Metadata = { title: "Team" };

export default function TeamPage() {
  return <TeamScreen />;
}
