import type { Metadata } from "next";
import { ApprovalScreen } from "@/components/simple/approvals";

export const metadata: Metadata = { title: "Approval request" };

export default async function ApprovalPage({ params }: PageProps<"/approvals/[requestId]">) {
  const { requestId } = await params;
  return <ApprovalScreen requestId={requestId} />;
}
