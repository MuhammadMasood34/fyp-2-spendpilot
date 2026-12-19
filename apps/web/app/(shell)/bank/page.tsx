import type { Metadata } from "next";
import { BankScreen } from "@/components/simple/bank";

export const metadata: Metadata = { title: "Bank check" };

export default function BankPage() {
  return <BankScreen />;
}
