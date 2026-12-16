import type { Metadata } from "next";
import { AcceptInvitation } from "@/components/entry/accept-invitation";

export const metadata: Metadata = { title: "Invitation" };

export default function InvitePage() {
  return <AcceptInvitation />;
}
