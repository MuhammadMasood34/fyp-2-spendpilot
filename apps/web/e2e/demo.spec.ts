import fs from "node:fs";
import path from "node:path";
import type { Page } from "@playwright/test";
import { Clock, expect, SAMPLES, sampleIsRead, signUp, test } from "./helpers";

/**
 * The demo path in docs/ROADMAP.md, run twice in a row on the sample company, with a reset
 * between. The two photos are read live by the real models, as in the demo: a few tenths of a cent.
 */
test("the demo path, twice in a row", async ({ page }) => {
  await signUp(page);
  await page.getByRole("button", { name: "Open a sample company" }).click();
  await expect(page.getByRole("heading", { level: 1 })).toContainText("Northstar Labs (sample) has spent", {
    timeout: 180_000,
  });

  const runs: Clock[] = [];
  for (const run of [1, 2]) {
    if (run === 2) await reset(page);
    // As a presenter would: start once the Inbox has settled.
    await sampleIsRead(page);
    runs.push(await demo(page));
  }

  const report = runs.map((clock, index) => ({ run: index + 1, steps: clock.steps }));
  const file = path.join(test.info().outputDir, "demo-timings.json");
  fs.mkdirSync(path.dirname(file), { recursive: true });
  fs.writeFileSync(file, JSON.stringify(report, null, 1));
  await test.info().attach("demo-timings", { path: file, contentType: "application/json" });
  for (const { run, steps } of report) {
    console.log(`Run ${run}: ${steps.map(({ step, seconds }) => `${step} ${seconds}s`).join(" | ")}`);
  }
});

async function demo(page: Page): Promise<Clock> {
  const clock = new Clock();

  await clock.step("1. Open the Overview", async () => {
    await page.goto("/");
    const sentence = page.getByRole("heading", { level: 1 });
    await expect(sentence).toContainText("has spent");
    await expect(sentence).toContainText(/need you before December can close|Everything is matched/);
  });

  await clock.step("2. Drop in the restaurant photo", async () => {
    await page.locator('input[aria-label="Receipt files"]').setInputFiles(path.join(SAMPLES, "03-clifton-grill.jpg"));
    await page.getByRole("link", { name: "Added. Open the Inbox" }).click({ timeout: 60_000 });
    // The receipt's row, not the bank charge of the same name, which can come first.
    await page.locator('a[href*="receipt="]').filter({ hasText: /clifton/i }).first().click();
    await expect(page.getByText(/^Read 03-clifton-grill\.jpg/)).toBeVisible({ timeout: 180_000 });
  });

  await clock.step("3. The sums are checked", async () => {
    await expect(page.getByText(/Checked the sums: (they add up to the total|they come to)/)).toBeVisible({
      timeout: 180_000,
    });
  });

  await clock.step("4. Open the dollar invoice", async () => {
    await page.goto("/inbox");
    await page.getByRole("link", { name: /Modelyard AI/ }).first().click({ timeout: 120_000 });
    await expect(page.getByText(/card fee/).first()).toBeVisible();
    await expect(page.getByText(/Sample data/).first()).toBeVisible();
  });

  await clock.step("5. Split by API key, always, and approve", async () => {
    await expect(page.getByText("From the receipt's lines").first()).toBeVisible();
    await page.getByLabel("Always split Modelyard AI this way").check();
    await page.getByRole("button", { name: "Approve", exact: true }).click();
    await expect(page.getByRole("heading", { name: "Approved" })).toBeVisible({ timeout: 60_000 });
  });

  await clock.step("6. The cost on the client project, and its statement", async () => {
    await page.goto("/projects");
    await page.getByRole("link", { name: /^Harbor/ }).first().click();
    await expect(page.getByText(/MODELYARD/i).first()).toBeVisible();
    await page.getByRole("button", { name: "Client statement" }).click();
    await expect(page.getByRole("dialog")).toContainText("Expenses for Harbor");
    await expect(page.getByRole("dialog")).toContainText(/MODELYARD/i);
    await page.getByRole("dialog").getByRole("button", { name: "Close", exact: true }).first().click();
  });

  await clock.step("7. The second ride receipt is caught", async () => {
    await page.goto("/inbox");
    await page.getByRole("button", { name: "Add receipt" }).click();
    await page
      .getByRole("dialog")
      .locator('input[aria-label="Receipt files"]')
      .setInputFiles(path.join(SAMPLES, "05-zipway-ride-photo.jpg"));
    await expect(page.getByRole("dialog").getByText(/05-zipway-ride-photo/)).toBeVisible();
    await page.keyboard.press("Escape");
    // The new upload's row: while it is read it shows its file name, then that it may be a copy.
    await page
      .locator('a[href*="receipt="]')
      .filter({ hasText: /zipway-ride-photo|Possible duplicate/ })
      .first()
      .click({ timeout: 120_000 });
    await expect(
      page.getByText(/same picture as a receipt|Same vendor, date and amount as a receipt/),
    ).toBeVisible({ timeout: 180_000 });
  });

  return clock;
}

async function reset(page: Page) {
  await page.goto("/");
  await page.getByRole("button", { name: "Reset the sample" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Reset", exact: true }).click();
  await expect(page.getByRole("dialog")).toBeHidden({ timeout: 180_000 });
  await expect(page.getByRole("heading", { level: 1 })).toContainText("Northstar Labs (sample) has spent");
}
