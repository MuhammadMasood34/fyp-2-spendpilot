import type { Page } from "@playwright/test";
import { expect, sampleIsRead, signUp, test } from "./helpers";

/** The two click-throughs in the Phase 4A plan, on a sample company. */

async function sample(page: Page) {
  await signUp(page);
  await page.getByRole("button", { name: "Open a sample company" }).click();
  await expect(page.getByRole("heading", { level: 1 })).toContainText("Northstar Labs (sample) has spent", {
    timeout: 180_000,
  });
  await sampleIsRead(page);
}

// Each change takes its turn behind any other in the company: seconds on the development database.
const SAVED = { timeout: 60_000 };

test("an earlier split can be used again", async ({ page }) => {
  test.slow();
  await sample(page);
  await page.goto("/transactions");
  await page.getByText("CLIFTON BOOKS KHI").first().click();
  const drawer = page.getByRole("dialog");

  await drawer.getByRole("button", { name: "Equal, clients" }).click();
  await drawer.getByRole("button", { name: "Save the split" }).click();
  await expect(page.getByText("Saved the split")).toBeVisible(SAVED);

  await drawer.getByRole("button", { name: "Change the split" }).click();
  await drawer.getByRole("button", { name: "By headcount" }).click();
  await drawer.getByRole("button", { name: "Save the split" }).click();
  await expect(drawer.getByRole("button", { name: "Change the split" })).toBeVisible(SAVED);

  await drawer.getByRole("button", { name: "Earlier versions" }).click();
  await expect(drawer.getByText(/Version 2, .*, current/)).toBeVisible();
  await drawer.getByRole("button", { name: "Use this version again" }).click();
  await expect(page.getByText("Brought back version 1")).toBeVisible(SAVED);
  await expect(drawer.getByText(/Version 3, .*, current/)).toBeVisible();
});

test("paid in cash warns when the bank has the same charge", async ({ page }) => {
  test.slow();
  await sample(page);
  await page.goto("/inbox");
  await page.locator('a[href*="receipt="]').filter({ hasText: "Zipway Rides" }).first().click({ timeout: 120_000 });
  await page.getByRole("button", { name: "Paid in cash" }).first().click();
  await expect(page.getByText(/Paid in cash\. It is booked from the receipt's own total/)).toBeVisible(SAVED);
  await expect(page.getByText(/Keeping both would count it twice/)).toBeVisible();
  await page.getByRole("button", { name: "Undo paid in cash" }).click();
  await expect(page.getByText(/Keeping both would count it twice/)).toBeHidden(SAVED);
});
