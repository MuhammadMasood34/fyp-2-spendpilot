import type { Metadata } from "next";
import { OverviewScreen } from "@/components/overview/overview-screen";

export const metadata: Metadata = { title: "Overview" };

export default async function OverviewPage({ searchParams }: PageProps<"/">) {
  const { month } = await searchParams;
  const chosen = typeof month === "string" && /^\d{4}-\d{2}-\d{2}$/.test(month) ? month : null;
  return <OverviewScreen month={chosen} />;
}
