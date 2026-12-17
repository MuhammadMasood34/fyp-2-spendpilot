import type { Metadata } from "next";
import { InboxScreen } from "@/components/inbox/inbox-screen";

export const metadata: Metadata = { title: "Inbox" };

export default async function InboxPage({ searchParams }: PageProps<"/inbox">) {
  const { receipt } = await searchParams;
  return <InboxScreen chosen={typeof receipt === "string" ? receipt : null} />;
}
