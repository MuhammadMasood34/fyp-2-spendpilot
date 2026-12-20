import type { Metadata } from "next";
import { PaymentsScreen } from "@/components/simple/payments";

export const metadata: Metadata = { title: "Client payments" };

export default function PaymentsPage() {
  return <PaymentsScreen />;
}
