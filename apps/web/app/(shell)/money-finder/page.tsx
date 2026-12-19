import type { Metadata } from "next";
import { FinderScreen } from "@/components/money-finder/finder-screen";

export const metadata: Metadata = { title: "Money Finder" };

export default function MoneyFinderPage() {
  return <FinderScreen />;
}
