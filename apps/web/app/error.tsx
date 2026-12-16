"use client";

import { Button } from "@/components/ui/button";
import { Message } from "@/components/ui/states";

export default function ErrorPage({ reset }: { reset: () => void }) {
  return (
    <main className="mx-auto max-w-[1120px] px-10 max-[760px]:px-4">
      <Message
        alert
        title="This page stopped working."
        detail="Nothing you saved is lost. Load it again to carry on."
        action={
          <Button look="primary" onClick={reset}>
            Load it again
          </Button>
        }
      />
    </main>
  );
}
