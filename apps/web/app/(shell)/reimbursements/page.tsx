import type { Metadata } from "next";
import { ReimbursementsScreen } from "@/components/simple/payback";

export const metadata: Metadata = { title: "Reimbursements" };

export default function ReimbursementsPage() {
  return <ReimbursementsScreen />;
}
