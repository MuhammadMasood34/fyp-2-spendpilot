"use client";

import { useState, type FormEvent } from "react";
import { Button, LinkButton } from "@/components/ui/button";
import { FormError, SelectField, TextField } from "@/components/ui/field";
import { Dialog } from "@/components/ui/overlay";
import { Loading, Skeleton } from "@/components/ui/states";
import type { Account } from "@/lib/api/client";
import { messageOf } from "@/lib/api/errors";
import { useAccounts, useEditAccount, useHolders } from "@/lib/bank";
import { accountWords } from "@/lib/bank-words";

/** The bank accounts and cards: their names, last four digits, and whose card each one is. */
export function AccountsDialog({ open, onClose }: { open: boolean; onClose: () => void }) {
  const accounts = useAccounts();
  const holders = useHolders(open);
  const [editing, setEditing] = useState<string | null>(null);
  const nameOf = (userId: string | null | undefined) =>
    holders.data?.find((holder) => holder.id === userId)?.name;

  return (
    <Dialog
      open={open}
      onClose={() => {
        setEditing(null);
        onClose();
      }}
      title="Accounts"
      detail="Rename an account, or say whose card it is. Its currency never changes."
    >
      {accounts.isPending ? (
        <Loading label="Loading accounts">
          <Skeleton className="h-32" />
        </Loading>
      ) : !accounts.data ? (
        <div className="grid justify-items-start gap-3">
          <FormError>{messageOf(accounts.error)}</FormError>
          <Button busy={accounts.isFetching} onClick={() => accounts.refetch()}>
            Try again
          </Button>
        </div>
      ) : accounts.data.length === 0 ? (
        <p className="text-ink-2">No accounts yet. One is added when you import a statement.</p>
      ) : (
        <ul>
          {accounts.data.map((account) =>
            editing === account.id ? (
              <li key={account.id} className="border-t border-line py-3 first:border-t-0">
                <EditAccount account={account} holders={holders.data ?? []} onDone={() => setEditing(null)} />
              </li>
            ) : (
              <li
                key={account.id}
                className="flex items-center gap-3 border-t border-line py-2.5 first:border-t-0"
              >
                <div className="min-w-0 flex-1">
                  <div className="truncate">{accountWords(account)}</div>
                  <div className="truncate text-small text-ink-2">
                    {account.kind === "cash"
                      ? `Cash, ${account.currency}`
                      : `${account.currency}, ${nameOf(account.holder_user_id) ? `${nameOf(account.holder_user_id)}'s card` : "no card holder set"}`}
                  </div>
                </div>
                <LinkButton onClick={() => setEditing(account.id)} aria-label={`Change ${account.name}`}>
                  Change
                </LinkButton>
              </li>
            ),
          )}
        </ul>
      )}
    </Dialog>
  );
}

function EditAccount({
  account,
  holders,
  onDone,
}: {
  account: Account;
  holders: { id: string; name: string }[];
  onDone: () => void;
}) {
  const edit = useEditAccount();
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const last4 = String(form.get("last4") ?? "").trim();
    const holder = String(form.get("holder") ?? "");
    try {
      await edit.mutateAsync({
        accountId: account.id,
        version: account.version,
        name: String(form.get("name")).trim(),
        ...(account.kind === "cash" ? {} : { last4: last4 || null, holder_user_id: holder || null }),
      });
      onDone();
    } catch {
      // The message is shown below.
    }
  }
  return (
    <form onSubmit={submit} className="grid gap-3">
      <TextField label="Name" name="name" required maxLength={120} defaultValue={account.name} />
      {account.kind !== "cash" && (
        <>
          <TextField
            label="Last four digits"
            name="last4"
            inputMode="numeric"
            pattern="\d{4}"
            maxLength={4}
            defaultValue={account.last4 ?? ""}
            hint="Optional. Never enter the full number."
          />
          <SelectField label="Card holder" name="holder" defaultValue={account.holder_user_id ?? ""}>
            <option value="">Nobody in particular</option>
            {holders.map((holder) => (
              <option key={holder.id} value={holder.id}>
                {holder.name}
              </option>
            ))}
          </SelectField>
        </>
      )}
      {edit.isError && <FormError>{messageOf(edit.error)}</FormError>}
      <div className="flex gap-2">
        <Button type="submit" look="primary" busy={edit.isPending}>
          Save
        </Button>
        <Button onClick={onDone}>Cancel</Button>
      </div>
    </form>
  );
}
