import { defineConfig } from "@playwright/test";

// E2E runs against a running stack: browser → Next server (proxy) → FastAPI → PostgreSQL.
// Start it first (docker compose up, or the API in demo mode + `npm start`), then: npx playwright test -c e2e
export default defineConfig({
  testDir: ".",
  timeout: 60_000,
  retries: 0,
  workers: 2,
  use: { baseURL: process.env.E2E_BASE_URL ?? "http://127.0.0.1:3000", trace: "retain-on-failure" },
  reporter: [["list"]],
});
