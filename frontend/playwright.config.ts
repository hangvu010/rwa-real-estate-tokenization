import { defineConfig, devices } from "@playwright/test";

/**
 * UI end-to-end tests against a running lab: Anvil + FastAPI backend + Next dev server
 * (`make demo-up`, then `make e2e`, or `bash scripts/e2e.sh` which does both).
 * URLs come from the environment so the suite can target any port set.
 */
export default defineConfig({
  testDir: "./e2e",
  timeout: 180_000,
  expect: { timeout: 30_000 },
  fullyParallel: false,
  workers: 1,
  retries: 0,
  reporter: [["list"], ["html", { open: "never", outputFolder: "playwright-report" }]],
  use: {
    baseURL: process.env.E2E_WEB_URL ?? "http://127.0.0.1:3000",
    headless: true,
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
    actionTimeout: 30_000,
    navigationTimeout: 60_000,
  },
  projects: [
    {
      name: "chromium",
      use: {
        ...devices["Desktop Chrome"],
        viewport: { width: 1280, height: 900 },
        launchOptions: {
          args: ["--disable-dev-shm-usage"],
        },
      },
    },
  ],
});
