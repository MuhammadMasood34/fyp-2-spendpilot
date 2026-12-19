import type { Metadata } from "next";
import { ReviewScreen } from "@/components/simple/review";

export const metadata: Metadata = { title: "Receipt" };

export default async function ReceiptPage({ params }: PageProps<"/receipts/[documentId]">) {
  const { documentId } = await params;
  return <ReviewScreen documentId={documentId} />;
}
