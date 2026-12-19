"use client";

import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { DropdownMenu } from "radix-ui";
import { Suspense, type ReactNode } from "react";
import { Logo } from "@/components/logo";
import { cn } from "@/components/ui/cn";
import { ProjectDot } from "@/components/ui/project-color";
import type { Me } from "@/lib/api/client";
import { useInbox } from "@/lib/inbox";
import { useOrganization } from "@/lib/organization";
import { useProjects } from "@/lib/queries";
import { useOpenSample } from "@/lib/sample";
import { signOut } from "@/lib/sign-out";
import { chosenOrganization } from "@/lib/stored";
import { ROLES } from "@/lib/words";

/** A column on a laptop, a scrolling bar along the top on a phone. */
export function SidebarFrame({ children }: { children?: ReactNode }) {
  return (
    <nav
      aria-label="Main"
      className={cn(
        "sticky top-0 flex border-line bg-panel",
        "min-[761px]:h-dvh min-[761px]:flex-col min-[761px]:gap-0.5 min-[761px]:border-r min-[761px]:px-2.5 min-[761px]:py-4",
        "max-[760px]:z-5 max-[760px]:items-center max-[760px]:overflow-x-auto max-[760px]:border-b max-[760px]:px-2.5 max-[760px]:py-2",
      )}
    >
      <div className="flex flex-none items-center gap-[9px] px-2 pt-0.5 pb-[18px] text-heading font-medium tracking-[-0.01em] max-[760px]:px-1.5 max-[760px]:py-0">
        <Logo />
        <span className="max-[760px]:sr-only">SpendPilot</span>
      </div>
      {children}
    </nav>
  );
}

const item = (on: boolean) =>
  cn(
    "flex min-h-8 w-full items-center gap-2 rounded-card px-2 py-1.5 hover:text-ink",
    "max-[760px]:min-h-10 max-[760px]:w-auto max-[760px]:flex-none",
    on ? "bg-selected text-ink" : "text-ink-2",
  );

export function Sidebar({ me }: { me: Me }) {
  const { role } = useOrganization();
  const path = usePathname();
  return (
    <SidebarFrame>
      <Link href="/" className={item(path === "/")} aria-current={path === "/" ? "page" : undefined}>
        Overview
      </Link>
      <InboxItem on={path === "/inbox"} />
      <Suspense>
        {role === "owner" && (
          <>
            <TransactionsItem on={path === "/transactions"} />
            <ProjectsItem onProjects={path === "/projects"} />
            <Link
              href="/rules"
              className={item(path === "/rules")}
              aria-current={path === "/rules" ? "page" : undefined}
            >
              Rules
            </Link>
            <Link
              href="/money-finder"
              className={item(path === "/money-finder")}
              aria-current={path === "/money-finder" ? "page" : undefined}
            >
              Money Finder
            </Link>
            <ProjectList />
          </>
        )}
      </Suspense>
      <OrganizationMenu me={me} />
    </SidebarFrame>
  );
}

/** With how many receipts are waiting for a person. */
function InboxItem({ on }: { on: boolean }) {
  const waiting = useInbox({ done: false }).data?.waiting ?? 0;
  return (
    <Link href="/inbox" className={item(on)} aria-current={on ? "page" : undefined}>
      Inbox
      {waiting > 0 && (
        <span className="ml-auto text-small text-ink-3 tabular-nums">
          {waiting}
          <span className="sr-only"> waiting</span>
        </span>
      )}
    </Link>
  );
}

const TransactionsItem = ({ on }: { on: boolean }) => (
  <Link href="/transactions" className={item(on)} aria-current={on ? "page" : undefined}>
    Transactions
  </Link>
);

function ProjectsItem({ onProjects }: { onProjects: boolean }) {
  const open = useSearchParams().get("project");
  const on = onProjects && !open;
  return (
    <Link href="/projects" className={item(on)} aria-current={on ? "page" : undefined}>
      Projects
    </Link>
  );
}

/** The project names, as in the prototype. Left out on phones, where the bar is short. */
function ProjectList() {
  const projects = useProjects();
  const path = usePathname();
  const open = useSearchParams().get("project") ?? path.match(/^\/projects\/([^/]+)/)?.[1] ?? null;
  if (!projects.data?.items.length) return null;
  return (
    <div className="min-h-0 overflow-y-auto max-[760px]:hidden">
      <h2 className="px-2 pt-4 pb-1 text-small text-ink-3">Projects</h2>
      {projects.data.items.map((project) => (
        <Link
          key={project.id}
          href={`/projects/${project.id}`}
          className={item(open === project.id)}
          aria-current={open === project.id ? "page" : undefined}
        >
          <ProjectDot slot={project.color_slot} />
          <span className="truncate">{project.name}</span>
        </Link>
      ))}
    </div>
  );
}

const menuItem = cn(
  "flex min-h-9 w-full items-center gap-2 rounded-card px-2.5 outline-none select-none",
  "data-highlighted:bg-hover max-[760px]:min-h-11",
);

function OrganizationMenu({ me }: { me: Me }) {
  const router = useRouter();
  const organization = useOrganization();
  const openSample = useOpenSample();
  return (
    <DropdownMenu.Root>
      <DropdownMenu.Trigger className="flex w-full items-center justify-between gap-2 rounded-card px-2 py-2 text-left hover:bg-hover data-[state=open]:bg-hover min-[761px]:mt-auto max-[760px]:ml-auto max-[760px]:min-h-10 max-[760px]:w-auto max-[760px]:max-w-[55%] max-[760px]:flex-none">
        <span className="min-w-0">
          <span className="block truncate">{organization.name}</span>
          <span className="block truncate text-small text-ink-3 max-[760px]:hidden">{me.name}</span>
        </span>
        <svg width="10" height="14" viewBox="0 0 10 14" aria-hidden className="flex-none text-ink-3">
          <path d="m2 5 3-3 3 3M2 9l3 3 3-3" fill="none" stroke="currentColor" strokeWidth="1.3" />
        </svg>
      </DropdownMenu.Trigger>
      <DropdownMenu.Portal>
        <DropdownMenu.Content
          align="start"
          sideOffset={6}
          collisionPadding={10}
          className="z-10 w-60 animate-fade rounded-box border border-line-strong bg-sheet p-1.5 shadow-dialog"
        >
          <div className="px-2.5 py-1.5 text-small text-ink-2">
            <span className="block truncate">{me.email}</span>
            {ROLES[organization.role]} of {organization.name}
          </div>
          <DropdownMenu.Separator className="mx-2.5 my-1.5 h-px bg-line" />
          {organization.role === "owner" && (
            <DropdownMenu.Item className={menuItem} onSelect={() => router.push("/team")}>
              Invite people
            </DropdownMenu.Item>
          )}
          {me.organizations.length > 1 && (
            <DropdownMenu.RadioGroup
              value={organization.id}
              onValueChange={(id) => {
                chosenOrganization.write(id);
                router.push("/");
              }}
            >
              <DropdownMenu.Label className="px-2.5 pt-1.5 pb-0.5 text-small text-ink-3">
                Switch organization
              </DropdownMenu.Label>
              {me.organizations.map(({ id, name }) => (
                <DropdownMenu.RadioItem key={id} value={id} className={cn(menuItem, "justify-between")}>
                  <span className="truncate">{name}</span>
                  <DropdownMenu.ItemIndicator>
                    <svg width="12" height="12" viewBox="0 0 12 12" aria-hidden>
                      <path d="m2 6.5 2.6 2.6L10 3.4" fill="none" stroke="currentColor" strokeWidth="1.5" />
                    </svg>
                  </DropdownMenu.ItemIndicator>
                </DropdownMenu.RadioItem>
              ))}
            </DropdownMenu.RadioGroup>
          )}
          <DropdownMenu.Item className={menuItem} onSelect={() => router.push("/new-organization")}>
            New organization
          </DropdownMenu.Item>
          {!me.organizations.some((item) => item.is_sample) && (
            <DropdownMenu.Item
              className={menuItem}
              disabled={openSample.isPending}
              onSelect={() => openSample.mutate()}
            >
              {openSample.isPending ? "Opening the sample company…" : "Open a sample company"}
            </DropdownMenu.Item>
          )}
          <DropdownMenu.Separator className="mx-2.5 my-1.5 h-px bg-line" />
          <DropdownMenu.Item className={menuItem} onSelect={() => void signOut()}>
            Sign out
          </DropdownMenu.Item>
        </DropdownMenu.Content>
      </DropdownMenu.Portal>
    </DropdownMenu.Root>
  );
}
