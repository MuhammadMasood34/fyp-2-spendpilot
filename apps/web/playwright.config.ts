import { defineConfig, devices } from "@playwright/test";

/**
 * Runs against the app as it really is: `make dev` with the development Supabase project and the
 * real models. Nothing is mocked, except where a test forces a slow or failing answer on purpose
 * to see a loading or error state. Start the stack first, then `make e2e`.
 */
export default defineConfig({
  testDir: "e2e",
  // One at a time: the tests share one API, one worker and one database.
  workers: 1,
  fullyParallel: false,
  timeout: 10 * 60_000,
  expect: { timeout: 15_000 },
  reporter: [["list"]],
  use: {
    baseURL: process.env.E2E_URL ?? "http://localhost:3000",
    ...devices["Desktop Chrome"],
    viewport: { width: 1440, height: 900 },
    trace: "retain-on-failure",
  },
});
