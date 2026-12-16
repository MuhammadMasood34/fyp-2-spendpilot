import type { Metadata } from "next";
import { AccountForm } from "@/components/entry/account-form";
import { nextPage } from "@/lib/next-page";

export const metadata: Metadata = { title: "Create an account" };

export default async function SignUp({ searchParams }: PageProps<"/sign-up">) {
  return <AccountForm kind="sign-up" next={nextPage((await searchParams).next)} />;
}
