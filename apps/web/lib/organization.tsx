"use client";

import { createContext, useContext } from "react";
import type { Organization } from "@/lib/api/client";

const OrganizationContext = createContext<Organization | null>(null);

export const OrganizationProvider = OrganizationContext.Provider;

/** The organization on screen. Only screens inside the app shell can use it. */
export function useOrganization(): Organization {
  const organization = useContext(OrganizationContext);
  if (!organization) throw new Error("useOrganization needs the app shell around it");
  return organization;
}
