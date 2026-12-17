"use client";

import { useState, type FormEvent } from "react";
import { Button } from "@/components/ui/button";
import { FormError, SelectField, TextField } from "@/components/ui/field";
import { Dialog } from "@/components/ui/overlay";
import type { InvitationCreated } from "@/lib/api/client";
import { ApiError, messageOf } from "@/lib/api/errors";
import { useOrganization } from "@/lib/organization";
import { useCreateInvitation } from "@/lib/queries";
import { formatDate } from "@/lib/words";

type Props = { open: boolean; onClose: () => void };

export function InviteDialog({ open, onClose }: Props) {
  const { name } = useOrganization();
  return (
    <Dialog open={open} onClose={onClose} title="Invite someone" detail={`They join ${name}.`}>
      <Steps onClose={onClose} />
    </Dialog>
  );
}

function Steps({ onClose }: { onClose: () => void }) {
  const create = useCreateInvitation();
  if (create.data) return <CopyLink invitation={create.data} onClose={onClose} />;
  return <Form create={create} onClose={onClose} />;
}

type FormProps = { create: ReturnType<typeof useCreateInvitation>; onClose: () => void };

function Form({ create, onClose }: FormProps) {
  const [email, setEmail] = useState("");
  const [role, setRole] = useState<"owner" | "member">("member");
  const aboutEmail = create.error instanceof ApiError && create.error.field === "email";

  function submit(event: FormEvent) {
    event.preventDefault();
    create.mutate({ email: email.trim(), role });
  }

  return (
    <form onSubmit={submit} className="grid gap-4">
      <TextField
        label="Email"
        type="email"
        required
        autoComplete="off"
        hint="They must sign in with this address."
        value={email}
        onChange={(event) => setEmail(event.target.value)}
        error={aboutEmail ? messageOf(create.error) : undefined}
      />
      <SelectField
        label="Role"
        value={role}
        onChange={(event) => setRole(event.target.value as typeof role)}
        hint={
          role === "owner"
            ? "Sees every project and budget, and can invite others."
            : "Adds receipts and sees only their own. Can't see budgets or invite others."
        }
      >
        <option value="member">Member</option>
        <option value="owner">Owner</option>
      </SelectField>
      {create.isError && !aboutEmail && <FormError>{messageOf(create.error)}</FormError>}
      <div className="flex gap-2">
        <Button type="submit" look="primary" busy={create.isPending}>
          Create link
        </Button>
        <Button onClick={onClose}>Cancel</Button>
      </div>
    </form>
  );
}

function CopyLink({ invitation, onClose }: { invitation: InvitationCreated; onClose: () => void }) {
  const { timezone } = useOrganization();
  const [copied, setCopied] = useState<"no" | "yes" | "failed">("no");

  if (invitation.token === null) {
    // The first answer was lost on the way. The link is not stored, so it cannot be shown again.
    return (
      <div className="grid gap-4">
        <p>
          The invitation for {invitation.email} was created, but its link was lost on the way here.
          Revoke it, then invite them again.
        </p>
        <Button onClick={onClose}>Close</Button>
      </div>
    );
  }

  // After the # so the token never reaches a server log.
  const link = `${window.location.origin}/invite#${invitation.token}`;

  async function copy() {
    try {
      await navigator.clipboard.writeText(link);
      setCopied("yes");
    } catch {
      setCopied("failed");
    }
  }

  return (
    <div className="grid gap-4">
      <TextField
        label={`Link for ${invitation.email}`}
        readOnly
        value={link}
        onFocus={(event) => event.target.select()}
        className="font-mono text-small"
        hint={`Copy it now. It won't be shown again. It works once, until ${formatDate(invitation.expires_at, timezone)}.`}
        error={copied === "failed" ? "Your browser blocked copying. Select the link and copy it." : undefined}
      />
      <div className="flex gap-2">
        <Button look="primary" onClick={copy}>
          {copied === "yes" ? "Copied" : "Copy link"}
        </Button>
        <Button onClick={onClose}>Done</Button>
      </div>
    </div>
  );
}
