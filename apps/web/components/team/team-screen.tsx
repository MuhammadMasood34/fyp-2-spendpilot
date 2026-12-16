"use client";

import { useState } from "react";
import { Button, LinkButton } from "@/components/ui/button";
import { cn } from "@/components/ui/cn";
import { Loading, Message, PageHead, Skeleton } from "@/components/ui/states";
import { StatusDot } from "@/components/ui/status-dot";
import { Table, Td, Th } from "@/components/ui/table";
import { useToast } from "@/components/ui/toast";
import type { Invitation } from "@/lib/api/client";
import { messageOf } from "@/lib/api/errors";
import { useOrganization } from "@/lib/organization";
import { useInvitations, useRevokeInvitation } from "@/lib/queries";
import { formatDate, ROLES } from "@/lib/words";
import { InviteDialog } from "./invite-dialog";

const STATES = {
  pending: { tone: "check", label: "Waiting" },
  accepted: { tone: "good", label: "Accepted" },
  revoked: { tone: "quiet", label: "Revoked" },
  expired: { tone: "quiet", label: "Expired" },
} as const;

export function TeamScreen() {
  const { role, name } = useOrganization();
  if (role !== "owner") {
    return (
      <>
        <PageHead title="Team" />
        <Message
          title="Only owners can invite people."
          detail={`You're a member of ${name}. Ask an owner to send an invitation.`}
        />
      </>
    );
  }
  return <OwnerTeam />;
}

function OwnerTeam() {
  const { name } = useOrganization();
  const [inviting, setInviting] = useState(false);
  const invitations = useInvitations();
  const items = invitations.data?.items;

  const invite = (
    <Button look="primary" onClick={() => setInviting(true)}>
      Invite someone
    </Button>
  );

  return (
    <>
      <PageHead
        title={`Invite people to ${name}.`}
        detail="You copy the link and send it yourself."
        actions={invite}
      />
      {invitations.isPending ? (
        <Loading label="Loading invitations">
          <Skeleton className="h-40" />
        </Loading>
      ) : !items ? (
        <Message
          alert
          title={messageOf(invitations.error)}
          action={
            <Button busy={invitations.isFetching} onClick={() => invitations.refetch()}>
              Try again
            </Button>
          }
        />
      ) : items.length === 0 ? (
        <Message
          title="Nobody has been invited yet."
          detail="Each link is for one email address, works once, and lasts 7 days."
          action={invite}
        />
      ) : (
        <InvitationTable invitations={items} />
      )}
      {invitations.hasNextPage && (
        <Button
          className="mt-4"
          busy={invitations.isFetchingNextPage}
          onClick={() => invitations.fetchNextPage()}
        >
          Show more
        </Button>
      )}
      <InviteDialog open={inviting} onClose={() => setInviting(false)} />
    </>
  );
}

const wide = "max-[760px]:hidden";

function InvitationTable({ invitations }: { invitations: Invitation[] }) {
  const { timezone } = useOrganization();
  const revoke = useRevokeInvitation();
  const say = useToast();
  return (
    <Table>
      <caption className="sr-only">Invitations</caption>
      <thead>
        <tr>
          <Th>Email</Th>
          <Th className={wide}>Role</Th>
          <Th>Status</Th>
          <Th className={wide}>Link ends</Th>
          <Th>
            <span className="sr-only">Actions</span>
          </Th>
        </tr>
      </thead>
      <tbody>
        {invitations.map(({ id, email, role, state, expires_at }) => (
          <tr key={id}>
            {/* On a phone the role and date sit under the address, so Revoke stays in reach. */}
            <Td className="max-w-0 min-w-32 w-full min-[761px]:w-auto min-[761px]:max-w-80">
              <span className="block truncate">{email}</span>
              <span className="block text-small text-ink-2 min-[761px]:hidden">
                {ROLES[role]}
                {state === "pending" && `, until ${formatDate(expires_at, timezone)}`}
              </span>
            </Td>
            <Td className={wide}>{ROLES[role]}</Td>
            <Td>
              <StatusDot tone={STATES[state].tone}>{STATES[state].label}</StatusDot>
            </Td>
            <Td className={cn(wide, "whitespace-nowrap text-ink-2 tabular-nums")}>
              {state === "pending" ? formatDate(expires_at, timezone) : ""}
            </Td>
            <Td className="text-right">
              {state === "pending" && (
                <LinkButton
                  aria-label={`Revoke the invitation for ${email}`}
                  disabled={revoke.isPending}
                  onClick={() =>
                    revoke.mutate(id, {
                      onSuccess: () => say("Revoked. The link no longer works."),
                      onError: (error) => say(messageOf(error)),
                    })
                  }
                >
                  Revoke
                </LinkButton>
              )}
            </Td>
          </tr>
        ))}
      </tbody>
    </Table>
  );
}
