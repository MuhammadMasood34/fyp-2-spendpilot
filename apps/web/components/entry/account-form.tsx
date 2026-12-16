"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState, type FormEvent } from "react";
import { Button } from "@/components/ui/button";
import { FormError, TextField } from "@/components/ui/field";
import { Message, PageHead } from "@/components/ui/states";
import type { nextPage } from "@/lib/next-page";
import { useSession } from "@/lib/session";
import { signInMessage } from "@/lib/sign-in-errors";
import { supabase } from "@/lib/supabase";

const MIN_PASSWORD = 8;

const WORDS = {
  "sign-in": {
    title: "Sign in.",
    detail: "See what your client projects really cost.",
    action: "Sign in",
    other: "New here?",
    otherAction: "Create an account",
    otherPage: "/sign-up",
  },
  "sign-up": {
    title: "Create your account.",
    detail: "Then set up your organization.",
    action: "Create account",
    other: "Already have an account?",
    otherAction: "Sign in",
    otherPage: "/sign-in",
  },
} as const;

type Props = { kind: keyof typeof WORDS; next: ReturnType<typeof nextPage> };

export function AccountForm({ kind, next }: Props) {
  const router = useRouter();
  const session = useSession();
  const words = WORDS[kind];
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [confirmAt, setConfirmAt] = useState("");

  // Covers signing in here, signing in from another tab, and opening this page when signed in.
  useEffect(() => {
    if (session.status === "signed-in") router.replace(next);
  }, [session.status, next, router]);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const email = String(form.get("email")).trim();
    const password = String(form.get("password"));
    setBusy(true);
    setError("");
    const { data, error: problem } =
      kind === "sign-in"
        ? await supabase().auth.signInWithPassword({ email, password })
        : await supabase().auth.signUp({
            email,
            password,
            options: { data: { name: String(form.get("name")).trim() } },
          });
    if (problem) {
      setError(signInMessage(problem));
      setBusy(false);
    } else if (!data.session) {
      setConfirmAt(email);
      setBusy(false);
    }
    // Otherwise stay busy: the effect above is about to leave this page.
  }

  if (confirmAt) {
    return (
      <Message
        title="Check your email."
        detail={`We sent a link to ${confirmAt}. Open it, then come back and sign in.`}
        action={<Link className="text-accent underline-offset-3 hover:underline" href="/sign-in">Go to sign in</Link>}
      />
    );
  }

  return (
    <>
      <PageHead title={words.title} detail={words.detail} />
      <form onSubmit={submit} className="grid gap-4">
        {kind === "sign-up" && (
          <TextField label="Your name" name="name" autoComplete="name" required maxLength={120} />
        )}
        <TextField label="Email" name="email" type="email" autoComplete="email" required />
        <TextField
          label="Password"
          name="password"
          type="password"
          required
          {...(kind === "sign-up"
            ? {
                autoComplete: "new-password",
                minLength: MIN_PASSWORD,
                hint: `At least ${MIN_PASSWORD} characters.`,
              }
            : { autoComplete: "current-password" })}
        />
        {error && <FormError>{error}</FormError>}
        <Button type="submit" look="primary" busy={busy || session.status === "signed-in"}>
          {words.action}
        </Button>
      </form>
      <p className="mt-6 text-ink-2">
        {words.other}{" "}
        <Link
          href={{ pathname: words.otherPage, query: next === "/projects" ? {} : { next } }}
          className="text-accent underline-offset-3 hover:underline"
        >
          {words.otherAction}
        </Link>
      </p>
    </>
  );
}
