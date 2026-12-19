import type { Metadata } from "next";
import { AskScreen } from "@/components/simple/ask";

export const metadata: Metadata = { title: "Ask" };

export default function AskPage() {
  return <AskScreen />;
}
