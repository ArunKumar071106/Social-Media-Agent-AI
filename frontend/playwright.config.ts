import { defineConfig } from "@playwright/test";

// Expects the whole stack to be running with LLM_MODE=fake. See the README.
export default defineConfig({
  testDir: "e2e",
  timeout: 60_000,
  expect: { timeout: 15_000 },
  use: {
    baseURL: process.env.BASE_URL ?? "http://localhost:3000",
    trace: "retain-on-failure",
    actionTimeout: 10_000,
    launchOptions: { executablePath: process.env.CHROMIUM_PATH || undefined },
  },
});
