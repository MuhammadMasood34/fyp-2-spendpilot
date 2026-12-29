"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";
import { Button } from "@/components/ui/button";
import { FormError, SelectField, TextField } from "@/components/ui/field";
import { Loading, PageHead, Skeleton } from "@/components/ui/states";
import { messageOf } from "@/lib/api/errors";
import { CURRENCIES, type Currency } from "@/lib/money";
import { useCreateOrganization, useMe } from "@/lib/queries";
import { SAMPLE_COMPANIES, useOpenSample } from "@/lib/sample";
import { chosenOrganization } from "@/lib/stored";
import { signOut } from "@/lib/sign-out";
import { SignedInOnly } from "./signed-in-only";

const waiting = (
  <Loading label="Loading">
    <Skeleton className="h-64" />
  </Loading>
);

export const NewOrganization = () => (
  <SignedInOnly next="/new-organization" waiting={waiting}>
    <Form />
  </SignedInOnly>
);

/** The device's time zone, under a name the API knows. */
const deviceTimeZone = () => Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";

function Form() {
  const router = useRouter();
  const me = useMe();
  const create = useCreateOrganization();
  const openSample = useOpenSample();
  const [name, setName] = useState("");
  const [currency, setCurrency] = useState<Currency>("USD");
  const [timezone, setTimezone] = useState(deviceTimeZone);
  const [zones] = useState(() => [
    ...new Set([deviceTimeZone(), "UTC", ...Intl.supportedValuesOf("timeZone")]),
  ]);
  const hasOthers = (me.data?.organizations.length ?? 0) > 0;

  function submit(event: FormEvent) {
    event.preventDefault();
    create.mutate(
      { name: name.trim(), base_currency: currency, timezone },
      {
        onSuccess: (organization) => {
          chosenOrganization.write(organization.id);
          router.replace("/");
        },
      },
    );
  }

  return (
    <>
      <PageHead title="Set up your organization." detail="Projects, clients and costs all belong to it." />
      <form onSubmit={submit} className="grid gap-4">
        <TextField
          label="Organization name"
          value={name}
          onChange={(event) => setName(event.target.value)}
          autoComplete="organization"
          required
          maxLength={120}
        />
        <SelectField
          label="Reporting currency"
          hint="Budgets and totals use this. Your bank accounts can use others."
          value={currency}
          onChange={(event) => setCurrency(event.target.value as Currency)}
        >
          {Object.entries(CURRENCIES).map(([code, { name: label }]) => (
            <option key={code} value={code}>
              {code}, {label}
            </option>
          ))}
        </SelectField>
        <SelectField
          label="Time zone"
          hint="Decides when a month starts and ends."
          value={timezone}
          onChange={(event) => setTimezone(event.target.value)}
        >
          {zones.map((zone) => (
            <option key={zone} value={zone}>
              {zone.replaceAll("_", " ")}
            </option>
          ))}
        </SelectField>
        {create.isError && <FormError>{messageOf(create.error)}</FormError>}
        <Button type="submit" look="primary" busy={create.isPending || create.isSuccess}>
          Create organization
        </Button>
      </form>
      {me.data && !me.data.organizations.some((item) => item.is_sample) && (
        <div className="mt-6 border-t border-line pt-5">
          <p className="text-ink-2">
            Not ready yet? Look around a sample company first. Its data is made up, and it stays apart from
            yours.
          </p>
          {openSample.isError && <FormError>{messageOf(openSample.error)}</FormError>}
          <div className="mt-3 flex flex-wrap gap-2">
            {SAMPLE_COMPANIES.map(({ scenario, name }) => (
              <Button
                key={scenario}
                disabled={openSample.isPending || openSample.isSuccess}
                busy={(openSample.isPending || openSample.isSuccess) && openSample.variables === scenario}
                onClick={() => openSample.mutate(scenario)}
              >
                {name}
              </Button>
            ))}
          </div>
        </div>
      )}
      <p className="mt-6 text-ink-2">
        {hasOthers ? (
          <Link href="/receipts" className="text-accent underline-offset-3 hover:underline">
            Back to projects
          </Link>
        ) : (
          <>
            {me.data && <>Signed in as {me.data.email}. </>}
            <button
              type="button"
              onClick={signOut}
              className="text-accent underline-offset-3 hover:underline"
            >
              Sign out
            </button>
          </>
        )}
      </p>
    </>
  );
}
