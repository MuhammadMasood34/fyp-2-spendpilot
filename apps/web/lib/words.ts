import type { Role } from "@/lib/api/client";

export const plural = (count: number, word: string) =>
  `${count.toLocaleString("en-US")} ${word}${count === 1 ? "" : "s"}`;

export const ROLES: Record<Role, string> = {
  owner: "Owner",
  finance: "Finance",
  project_lead: "Project lead",
  member: "Member",
};

/** "9 Dec 2026", for a day that came without a time, such as one on a receipt or a statement. */
export const formatDay = (day: string) => formatDate(`${day}T00:00:00Z`, "UTC");

/** "December 2026" */
export const formatMonth = (day: string) =>
  new Intl.DateTimeFormat("en-GB", { month: "long", year: "numeric", timeZone: "UTC" }).format(
    new Date(`${day}T00:00:00Z`),
  );

/** "23 Dec 2026", in the organization's own time zone. */
export const formatDate = (iso: string, timeZone: string) =>
  new Intl.DateTimeFormat("en-GB", {
    day: "numeric",
    month: "short",
    year: "numeric",
    timeZone,
  }).format(new Date(iso));
