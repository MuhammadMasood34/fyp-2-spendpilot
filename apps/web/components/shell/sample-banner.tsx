"use client";

import { useState } from "react";
import { Button, LinkButton } from "@/components/ui/button";
import { FormError } from "@/components/ui/field";
import { Dialog } from "@/components/ui/overlay";
import { messageOf } from "@/lib/api/errors";
import { useOrganization } from "@/lib/organization";
import { useResetSample } from "@/lib/sample";

/** Always on top of a sample company, so nobody mistakes it for their own books. */
export function SampleBanner() {
  const { is_sample: isSample, role } = useOrganization();
  const [asking, setAsking] = useState(false);
  const reset = useResetSample();
  if (!isSample) return null;
  return (
    <div className="mb-6 flex flex-wrap items-center gap-x-3 gap-y-1 rounded-card border border-line-strong bg-sheet px-3.5 py-2.5 text-small">
      <span className="flex-1">
        <span className="font-medium">This is a sample company.</span>{" "}
        <span className="text-ink-2">Its data is made up, and nothing here touches your own company.</span>
      </span>
      {role === "owner" && <LinkButton onClick={() => setAsking(true)}>Reset the sample</LinkButton>}
      <Dialog
        open={asking}
        onClose={() => !reset.isPending && setAsking(false)}
        title="Reset the sample company?"
        detail="Everything you changed here is set aside, and the sample starts again as it was. Your own company is not touched."
      >
        {reset.isPending && (
          <p role="status" className="mb-2 text-ink-2">
            Setting up the sample again. This can take up to a minute.
          </p>
        )}
        {reset.isError && <FormError>{messageOf(reset.error)}</FormError>}
        <div className="mt-2 flex flex-wrap justify-end gap-2">
          <Button disabled={reset.isPending} onClick={() => setAsking(false)}>
            Keep it as it is
          </Button>
          <Button
            look="primary"
            busy={reset.isPending}
            onClick={() => reset.mutate(undefined, { onSuccess: () => setAsking(false) })}
          >
            Reset
          </Button>
        </div>
      </Dialog>
    </div>
  );
}
