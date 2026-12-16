"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect } from "react";
import { Button, buttonClass } from "@/components/ui/button";
import { FormError } from "@/components/ui/field";
import { Loading, Message, PageHead, Skeleton } from "@/components/ui/states";
import { hasCode, messageOf } from "@/lib/api/errors";
import { useAcceptInvitation, useInvitationPreview, useMe } from "@/lib/queries";
import { useSession } from "@/lib/session";
import { supabase } from "@/lib/supabase";
import { chosenOrganization, heldInvitation } from "@/lib/stored";
import { ROLES } from "@/lib/words";

const loading = (
  <Loading label="Opening your invitation">
    <Skeleton className="h-40" />
  </Loading>
);

export function AcceptInvitation() {
  const router = useRouter();
  const session = useSession();
  const me = useMe();
  const token = heldInvitation.useValue();
  const preview = useInvitationPreview(token);
  const accept = useAcceptInvitation();

  // The token is after the # so it never reaches a server log. Take it, then clean the address.
  useEffect(() => {
    const fromLink = window.location.hash.slice(1);
    if (!fromLink) return;
    heldInvitation.write(fromLink);
    window.history.replaceState(null, "", window.location.pathname);
  }, []);

  if (accept.isSuccess) return loading;

  if (token === null) {
    return (
      <Message
        title="This page needs an invitation link."
        detail="Open the whole link you were sent. If it still doesn't work, ask for a new one."
        action={
          <Link href="/projects" className={buttonClass()}>
            Go to SpendPilot
          </Link>
        }
      />
    );
  }

  if (session.status === "signed-out") {
    return (
      <>
        <PageHead
          title="You're invited to SpendPilot."
          detail="Use the email address the invitation was sent to."
        />
        <div className="flex flex-wrap gap-2">
          <Link href="/sign-up?next=/invite" className={buttonClass("primary")}>
            Create an account
          </Link>
          <Link href="/sign-in?next=/invite" className={buttonClass()}>
            Sign in
          </Link>
        </div>
      </>
    );
  }

  if (preview.isPending) return loading;

  if (preview.isError) {
    const wrongPerson = hasCode(preview.error, "wrong_email");
    return (
      <Message
        alert
        title={messageOf(preview.error)}
        detail={wrongPerson && me.data ? `You're signed in as ${me.data.email}.` : undefined}
        action={
          wrongPerson ? (
            // Keeps the invitation, so the right account can open it next.
            <Button look="primary" onClick={() => supabase().auth.signOut({ scope: "local" })}>
              Use another account
            </Button>
          ) : preview.error.name === "ApiError" && hasCode(preview.error, "offline") ? (
            <Button onClick={() => preview.refetch()}>Try again</Button>
          ) : (
            <Link href="/projects" className={buttonClass()} onClick={() => heldInvitation.write(null)}>
              Go to SpendPilot
            </Link>
          )
        }
      />
    );
  }

  const { organization_name: name, role } = preview.data;
  return (
    <>
      <PageHead
        title={`Join ${name}.`}
        detail={`You'll be ${role === "owner" ? "an owner" : `a ${ROLES[role].toLowerCase()}`}.`}
      />
      {accept.isError && (
        <div className="mb-4">
          <FormError>{messageOf(accept.error)}</FormError>
        </div>
      )}
      <Button
        look="primary"
        busy={accept.isPending}
        onClick={() =>
          accept.mutate(token, {
            onSuccess: (organization) => {
              chosenOrganization.write(organization.id);
              heldInvitation.write(null);
              router.replace("/projects");
            },
          })
        }
      >
        Join {name}
      </Button>
    </>
  );
}
