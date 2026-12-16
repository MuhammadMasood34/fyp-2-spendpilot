import type { Metadata } from "next";
import { AccountForm } from "@/components/entry/account-form";
import { nextPage } from "@/lib/next-page";

export const metadata: Metadata = { title: "Sign in" };

export default async function SignIn({ searchParams }: PageProps<"/sign-in">) {
  return <AccountForm kind="sign-in" next={nextPage((await searchParams).next)} />;
}
