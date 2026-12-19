import type { Metadata } from "next";
import { ReceiptsScreen } from "@/components/simple/receipts";

export const metadata: Metadata = { title: "Receipts" };

export default function ReceiptsPage() {
  return <ReceiptsScreen />;
}
