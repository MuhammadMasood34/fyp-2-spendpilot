"use client";

import { useRouter } from "next/navigation";
import { useEffect, type ReactNode } from "react";
import { useSession } from "@/lib/session";

type Props = { next: string; waiting: ReactNode; children: ReactNode };

/** Sends signed-out people to sign in, then brings them back. */
export function SignedInOnly({ next, waiting, children }: Props) {
  const session = useSession();
  const router = useRouter();
  const signedOut = session.status === "signed-out";
  useEffect(() => {
    if (signedOut) router.replace(`/sign-in?next=${encodeURIComponent(next)}`);
  }, [signedOut, next, router]);
  return session.status === "signed-in" ? children : waiting;
}
