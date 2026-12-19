import { expect, test as base, type Page } from "@playwright/test";
import path from "node:path";

export const SAMPLES = path.resolve(import.meta.dirname, "../../../sample-data/receipts");

/** Every page fails its test on a console error or an uncaught exception. */
export const test = base.extend<{ quiet: string[] }>({
  quiet: [[], { option: true }],
  page: async ({ page, quiet }, provide) => {
    const problems: string[] = [];
    page.on("console", (message) => {
      if (message.type() !== "error") return;
      const text = message.text();
      if (!quiet.some((allowed) => text.includes(allowed))) problems.push(text);
    });
    page.on("pageerror", (error) => problems.push(String(error)));
    await provide(page);
    expect(problems, "console errors").toEqual([]);
  },
});

export { expect };

const stamp = () => `${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}`;

/** A new account. Email confirmation is off in the development project. */
export async function signUp(page: Page, name = "Playwright Owner") {
  const email = `e2e-${stamp()}@example.com`;
  await page.goto("/sign-up");
  await page.getByLabel("Your name").fill(name);
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(`Pw-${stamp()}-${stamp()}`);
  await page.getByRole("button", { name: /create/i }).click();
  await page.waitForURL(/new-organization|inbox|\/$/, { timeout: 60_000 });
  return email;
}

/** A company of one's own, with nothing in it. */
export async function newCompany(page: Page, name: string) {
  await page.goto("/new-organization");
  await page.getByLabel("Organization name").fill(name);
  await page.getByRole("button", { name: "Create organization" }).click();
  await page.waitForURL(/\/inbox/, { timeout: 60_000 });
}

/** Time each step, so a slow one shows in the report. */
export class Clock {
  readonly steps: { step: string; seconds: number }[] = [];
  async step<T>(name: string, work: () => Promise<T>): Promise<T> {
    const started = Date.now();
    const result = await test.step(name, work);
    this.steps.push({ step: name, seconds: Math.round((Date.now() - started) / 100) / 10 });
    return result;
  }
}

/**
 * Wait until a new sample company's ten receipts are read. Changes in a company take turns with
 * the saving of each one, which on the development database, far from this computer, takes about
 * a minute in all: see Known problems in docs/PROGRESS.md.
 */
export async function sampleIsRead(page: Page) {
  await page.goto("/inbox");
  const rows = page.locator('a[href*="receipt="]');
  await expect(rows).toHaveCount(10, { timeout: 60_000 });
  await expect(rows.filter({ hasText: /Reading|Waiting/ })).toHaveCount(0, { timeout: 240_000 });
}
