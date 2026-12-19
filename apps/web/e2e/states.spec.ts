import type { Page } from "@playwright/test";
import { expect, newCompany, signUp, test } from "./helpers";

/**
 * Every screen in its four states: loading, empty, error and no permission. Loading and error are
 * made by holding back or failing the screen's own request; empty is a new company; no permission
 * is a member of it.
 */

type Screen = {
  path: string;
  /** The request whose answer the screen waits for. */
  request: RegExp;
  loading: string;
  empty: RegExp;
  refused: string;
};

const SCREENS: Screen[] = [
  {
    path: "/",
    request: /\/v1\/overview/,
    loading: "Loading the Overview",
    empty: /Import a statement/,
    refused: "Only owners can see the Overview.",
  },
  {
    path: "/inbox",
    request: /\/v1\/documents\?/,
    loading: "Loading receipts",
    empty: /No receipts yet\./,
    refused: "",
  },
  {
    path: "/transactions",
    request: /\/v1\/charges\?/,
    loading: "Loading charges",
    empty: /No bank charges yet\./,
    refused: "Only owners can see bank charges.",
  },
  {
    path: "/projects",
    request: /\/v1\/projects\?/,
    loading: "Loading projects",
    empty: /No projects yet\./,
    refused: "Only owners can see projects.",
  },
  {
    path: "/rules",
    request: /\/v1\/rules(\?|$)/,
    loading: "Loading rules",
    empty: /No rules yet\./,
    refused: "Only owners can see rules.",
  },
  {
    path: "/team",
    request: /\/v1\/invitations/,
    loading: "Loading invitations",
    empty: /Nobody has been invited yet\./,
    refused: "Only owners can invite people.",
  },
];

/** Hold the screen's request until the loading state has been seen. */
async function held(page: Page, request: RegExp) {
  let release = () => {};
  const gate = new Promise<void>((resolve) => (release = resolve));
  await page.route(request, async (route) => {
    await gate;
    await route.fallback();
  });
  return {
    release,
    // Only this route is set at the time. A held request that is still on its way is let go.
    done: () => page.unrouteAll({ behavior: "ignoreErrors" }),
  };
}

test.describe("every screen's states", () => {
  // A failed request is logged by the browser; that is the point of the error check.
  test.use({ quiet: ["Failed to load resource", "500 (Internal Server Error)"] });

  test("loading, empty, error and no permission", async ({ page, browser }) => {
    test.slow();
    await signUp(page);
    await newCompany(page, `States ${Date.now().toString(36)}`);

    for (const screen of SCREENS) {
      await test.step(`${screen.path}: loading, then empty`, async () => {
        const open = await held(page, screen.request);
        await page.goto(screen.path);
        await expect(page.getByRole("status", { name: screen.loading })).toBeVisible();
        open.release();
        await expect(page.getByText(screen.empty).first()).toBeVisible({ timeout: 30_000 });
        await open.done();
      });

      await test.step(`${screen.path}: error, then it recovers`, async () => {
        await page.route(screen.request, (route) =>
          route.fulfill({
            status: 500,
            contentType: "application/json",
            body: JSON.stringify({ code: "broken", message: "Something went wrong on our side." }),
          }),
        );
        await page.goto(screen.path);
        const again = page.getByRole("button", { name: "Try again" }).first();
        await expect(again).toBeVisible({ timeout: 30_000 });
        await page.unroute(screen.request);
        await again.click();
        await expect(page.getByText(screen.empty).first()).toBeVisible({ timeout: 30_000 });
      });
    }

    await test.step("a project's page: loading, empty, error", async () => {
      await page.goto("/projects");
      await page.getByRole("button", { name: "New project" }).first().click();
      await page.getByLabel("Project name").fill("Office");
      await page.getByLabel("Internal project").check();
      await page.getByRole("button", { name: "Add project" }).click();
      await page.getByRole("link", { name: /^Office/ }).first().click();
      await page.waitForURL(/\/projects\/[0-9a-f-]{36}/);
      const url = page.url();
      const request = /\/v1\/projects\/[0-9a-f-]{36}\/summary/;

      const open = await held(page, request);
      await page.reload();
      await expect(page.getByRole("status", { name: "Loading the project" })).toBeVisible();
      open.release();
      await expect(page.getByText("Nothing is split to this project this month.")).toBeVisible({
        timeout: 30_000,
      });
      await open.done();

      await page.route(request, (route) => route.fulfill({ status: 500, body: "{}" }));
      await page.goto(url);
      await expect(page.getByRole("button", { name: "Try again" }).first()).toBeVisible({ timeout: 30_000 });
      await page.unroute(request);
      return url;
    });

    await test.step("a member sees what only owners may not", async () => {
      const elsewhere = await browser.newContext();
      const other = await elsewhere.newPage();
      const email = await signUp(other, "Playwright Member");

      await page.goto("/team");
      await page.getByRole("button", { name: "Invite someone" }).first().click();
      await page.getByLabel("Email").fill(email);
      await page.getByRole("button", { name: "Create link" }).click();
      const link = await page.getByLabel(`Link for ${email}`).inputValue();
      await page.getByRole("button", { name: "Done" }).click();

      await other.goto(link);
      await other.getByRole("button", { name: /^Join / }).click();
      await other.waitForURL(/\/inbox/);
      for (const screen of SCREENS.filter((item) => item.refused)) {
        await other.goto(screen.path);
        await expect(other.getByText(screen.refused)).toBeVisible({ timeout: 30_000 });
      }
      // The Inbox is a member's own: their receipts, none yet.
      await other.goto("/inbox");
      await expect(other.getByText(/No receipts yet\./).first()).toBeVisible({ timeout: 30_000 });
      await elsewhere.close();
    });
  });
});
