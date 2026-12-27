import type { Metadata } from "next";
import { ApprovalsScreen } from "@/components/simple/approvals";

export const metadata: Metadata = { title: "Approvals" };

export default function ApprovalsPage() {
  return <ApprovalsScreen />;
}
