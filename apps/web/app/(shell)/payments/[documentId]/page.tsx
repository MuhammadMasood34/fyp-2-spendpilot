import type { Metadata } from "next";
import { PaymentScreen } from "@/components/simple/payments";

export const metadata: Metadata = { title: "Client payment" };

export default async function PaymentPage({ params, searchParams }: PageProps<"/payments/[documentId]">) {
  const { documentId } = await params;
  const { again } = await searchParams;
  return <PaymentScreen documentId={documentId} again={again === "1"} />;
}
