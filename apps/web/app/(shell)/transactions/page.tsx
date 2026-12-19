import type { Metadata } from "next";
import { TransactionsScreen } from "@/components/transactions/transactions-screen";

export const metadata: Metadata = { title: "Transactions" };

export default async function TransactionsPage({ searchParams }: PageProps<"/transactions">) {
  const { charge, import: importing } = await searchParams;
  return (
    <TransactionsScreen
      openCharge={typeof charge === "string" ? charge : null}
      startImport={importing === "1"}
    />
  );
}
