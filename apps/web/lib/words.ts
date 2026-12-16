import type { Role } from "@/lib/api/client";

export const plural = (count: number, word: string) =>
  `${count.toLocaleString("en-US")} ${word}${count === 1 ? "" : "s"}`;

export const ROLES: Record<Role, string> = {
  owner: "Owner",
  finance: "Finance",
  project_lead: "Project lead",
  member: "Member",
};

/** "23 Dec 2026", in the organization's own time zone. */
export const formatDate = (iso: string, timeZone: string) =>
  new Intl.DateTimeFormat("en-GB", {
    day: "numeric",
    month: "short",
    year: "numeric",
    timeZone,
  }).format(new Date(iso));
