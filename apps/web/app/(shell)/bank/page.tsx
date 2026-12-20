import type { Metadata } from "next";
import { BankScreen } from "@/components/simple/bank";

export const metadata: Metadata = { title: "Bank check" };

export default async function BankPage({ searchParams }: PageProps<"/bank">) {
  const { tab } = await searchParams;
  return <BankScreen start={tab === "check" ? "check" : "miss"} />;
}
