"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useEffect } from "react";
import { useOrganization } from "@/lib/organization";
import { useMe } from "@/lib/queries";
import { simpleKey, useEmailAddress } from "@/lib/simple";
import { copyText, useSay } from "./kit";

const LOOK_AGAIN_MS = 20_000;

/** Where to email receipts. Shows nothing when receipts by email are off. */
export function EmailReceipts() {
  const address = useEmailAddress().data?.address ?? null;
  const email = useMe().data?.email;
  const queries = useQueryClient();
  const { id } = useOrganization();
  const say = useSay();

  // An emailed receipt arrives by itself, so look for it while this screen is open.
  useEffect(() => {
    if (!address) return;
    const timer = setInterval(() => void queries.invalidateQueries({ queryKey: [...simpleKey(id), "receipts"] }), LOOK_AGAIN_MS);
    return () => clearInterval(timer);
  }, [address, id, queries]);

  if (!address) return null;
  return (
    <div className="nt o">
      Or email it to <b style={{ fontWeight: 500, overflowWrap: "anywhere" }}>{address}</b>
      <p className="g" style={{ fontSize: 15 }}>
        Attach the PDF or photo{email ? `, and send it from ${email}` : ""}. It shows below in about a minute.
      </p>
      <button className="btn" onClick={() => void copyText(address, say, "Address copied")}>
        Copy address
      </button>
    </div>
  );
}
