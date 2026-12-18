"use client";

import { useState, type FormEvent, type ReactNode } from "react";
import { Button } from "@/components/ui/button";
import { FormError, SelectField, TextField } from "@/components/ui/field";
import { Toggle } from "@/components/ui/toggle";
import type { Project } from "@/lib/api/client";
import { ApiError, messageOf } from "@/lib/api/errors";
import { CURRENCIES, moneyToInput, parseMoney, type Money } from "@/lib/money";
import { useOrganization } from "@/lib/organization";
import { useClients, useCreateClient } from "@/lib/queries";

export type ProjectValues = {
  name: string;
  client_id: string | null;
  budget: Money | null;
  monthly_fee: Money | null;
  headcount: number | null;
  billing: "billable" | "included";
};

type Props = {
  project?: Project;
  action: string;
  save: (values: ProjectValues) => Promise<unknown>;
  children?: ReactNode;
};

const NEW_CLIENT = "new";

/** Which input an error from the API belongs to. */
const FIELDS: Record<string, string> = {
  name: "name",
  client_id: "client",
  budget: "budget",
  "budget.amount_minor": "budget",
  monthly_fee: "fee",
  "monthly_fee.amount_minor": "fee",
  headcount: "people",
  billing: "billing",
};

/** The same fields for a new project and an existing one. */
export function ProjectForm({ project, action, save, children }: Props) {
  const { base_currency: currency } = useOrganization();
  const clients = useClients();
  const createClient = useCreateClient();

  const [internal, setInternal] = useState(project ? project.client_id === null : false);
  const [name, setName] = useState(project?.name ?? "");
  const [clientId, setClientId] = useState(project?.client_id ?? "");
  const [clientName, setClientName] = useState("");
  const [budget, setBudget] = useState(moneyToInput(project?.budget ?? null));
  const [fee, setFee] = useState(moneyToInput(project?.monthly_fee ?? null));
  const [people, setPeople] = useState(project?.headcount?.toString() ?? "");
  const [billing, setBilling] = useState<ProjectValues["billing"]>(project?.billing ?? "billable");
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);

  // With no clients yet there is nothing to choose from, so ask for a name straight away.
  const noClients = clients.data?.length === 0;
  const choice = clientId || (noClients ? NEW_CLIENT : "");
  const symbol = CURRENCIES[currency].symbol.trim();
  const amountHint = "Enter an amount such as 1,200 or 1,200.50.";

  async function submit(event: FormEvent) {
    event.preventDefault();
    const problems: Record<string, string> = {};
    const budgetMoney = parseMoney(budget, currency);
    const feeMoney = internal ? null : parseMoney(fee, currency);
    if (!name.trim()) problems.name = "Give the project a name.";
    if (!internal && !choice) problems.client = "Choose a client, or mark the project internal.";
    if (!internal && choice === NEW_CLIENT && !clientName.trim()) {
      problems.clientName = "Enter the client's name.";
    }
    if (budgetMoney === undefined) problems.budget = amountHint;
    if (feeMoney === undefined) problems.fee = amountHint;
    if (!/^\d{0,5}$/.test(people.trim())) problems.people = "Enter a whole number.";
    setErrors(problems);
    if (Object.keys(problems).length || budgetMoney === undefined || feeMoney === undefined) return;

    setBusy(true);
    try {
      let client: string | null = null;
      if (!internal) {
        client = choice;
        if (choice === NEW_CLIENT) {
          client = (await createClient.mutateAsync({ name: clientName.trim(), default_markup_bp: 0 })).id;
          // If saving the project fails, trying again uses this client instead of adding another.
          setClientId(client);
        }
      }
      await save({
        name: name.trim(),
        client_id: client,
        budget: budgetMoney,
        monthly_fee: feeMoney,
        headcount: people.trim() === "" ? null : Number(people),
        billing,
      });
    } catch (error) {
      const field = error instanceof ApiError && error.field ? FIELDS[error.field] : undefined;
      setErrors({ [field ?? "form"]: messageOf(error) });
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={submit} noValidate className="grid gap-4">
      <TextField
        label="Project name"
        value={name}
        onChange={(event) => setName(event.target.value)}
        error={errors.name}
        maxLength={120}
        autoComplete="off"
      />
      <Toggle
        label="Internal project"
        hint="For your own costs, such as rent. Not billed to a client."
        checked={internal}
        onChange={setInternal}
      />
      {!internal && (
        <>
          <SelectField
            label="Client"
            value={choice}
            onChange={(event) => setClientId(event.target.value)}
            disabled={clients.isPending}
            error={
              errors.client ?? (clients.isError ? "Your clients didn't load. Close this and try again." : undefined)
            }
          >
            {clients.isPending ? (
              <option value="">Loading clients</option>
            ) : (
              !noClients && <option value="">Choose a client</option>
            )}
            {clients.data?.map((client) => (
              <option key={client.id} value={client.id}>
                {client.name}
              </option>
            ))}
            <option value={NEW_CLIENT}>New client</option>
          </SelectField>
          {choice === NEW_CLIENT && (
            <TextField
              label="Client name"
              value={clientName}
              onChange={(event) => setClientName(event.target.value)}
              error={errors.clientName}
              maxLength={120}
              autoComplete="off"
            />
          )}
        </>
      )}
      <TextField
        label="Monthly tool budget"
        hint="Optional. What you plan to spend on tools and services."
        prefix={symbol}
        inputMode="decimal"
        autoComplete="off"
        className="tabular-nums"
        value={budget}
        onChange={(event) => setBudget(event.target.value)}
        error={errors.budget}
      />
      {!internal && (
        <SelectField
          label="Its costs"
          hint="Each split line starts with this, and can be changed. Only billable costs go on the client's statement."
          value={billing}
          onChange={(event) => setBilling(event.target.value as ProjectValues["billing"])}
          error={errors.billing}
        >
          <option value="billable">Billable to the client</option>
          <option value="included">Included in the fee</option>
        </SelectField>
      )}
      {!internal && (
        <TextField
          label="Monthly fee"
          hint="Optional. What the client pays you."
          prefix={symbol}
          inputMode="decimal"
          autoComplete="off"
          className="tabular-nums"
          value={fee}
          onChange={(event) => setFee(event.target.value)}
          error={errors.fee}
        />
      )}
      <TextField
        label="People"
        hint="Optional. Used when a cost is split by headcount."
        inputMode="numeric"
        autoComplete="off"
        className="tabular-nums"
        value={people}
        onChange={(event) => setPeople(event.target.value)}
        error={errors.people}
      />
      {errors.form && <FormError>{errors.form}</FormError>}
      <div className="flex flex-wrap gap-2">
        <Button type="submit" look="primary" busy={busy}>
          {action}
        </Button>
        {children}
      </div>
    </form>
  );
}
