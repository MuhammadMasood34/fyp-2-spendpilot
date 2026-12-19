"use client";

import { useRouter } from "next/navigation";
import { useEffect, type ReactNode } from "react";
import { SignedInOnly } from "@/components/entry/signed-in-only";
import { Button } from "@/components/ui/button";
import { Message } from "@/components/ui/states";
import { hasCode, messageOf } from "@/lib/api/errors";
import { OrganizationProvider } from "@/lib/organization";
import { useMe } from "@/lib/queries";
import { signOut } from "@/lib/sign-out";
import { chosenOrganization } from "@/lib/stored";
import { UploadsProvider } from "@/lib/uploads";
import { SimpleShell } from "@/components/simple/shell";
import { Loading as SimpleLoading } from "@/components/simple/kit";

const waiting = (
  <div className="s">
    <main style={{ padding: 40 }}>
      <SimpleLoading />
    </main>
  </div>
);

/** Every screen inside the app: signed in, with an organization chosen. */
export const AppShell = ({ children }: { children: ReactNode }) => (
  <SignedInOnly next="/" waiting={waiting}>
    <WithOrganization>{children}</WithOrganization>
  </SignedInOnly>
);

function WithOrganization({ children }: { children: ReactNode }) {
  const router = useRouter();
  const me = useMe();
  const chosen = chosenOrganization.useValue();
  const organizations = me.data?.organizations;
  const organization = organizations?.find(({ id }) => id === chosen) ?? organizations?.[0];
  const hasNone = organizations?.length === 0;

  useEffect(() => {
    if (hasNone) router.replace("/new-organization");
  }, [hasNone, router]);

  if (me.isError && !me.data) {
    const ended = hasCode(me.error, "not_signed_in");
    return (
      <main className="mx-auto w-full max-w-[1120px] px-10 pt-10 pb-16 max-[760px]:px-4">
        <Message
          alert
          title={messageOf(me.error)}
          action={
            <>
              {!ended && (
                <Button look="primary" busy={me.isFetching} onClick={() => me.refetch()}>
                  Try again
                </Button>
              )}
              <Button look={ended ? "primary" : "secondary"} onClick={signOut}>
                {ended ? "Sign in again" : "Sign out"}
              </Button>
            </>
          }
        />
      </main>
    );
  }
  if (!me.data || !organization) return waiting;

  return (
    // The key starts every screen fresh when the organization changes.
    <OrganizationProvider value={organization} key={organization.id}>
      <UploadsProvider>
        <SimpleShell me={me.data}>{children}</SimpleShell>
      </UploadsProvider>
    </OrganizationProvider>
  );
}
