import { defineConfig } from "@playwright/test";

const API = "http://127.0.0.1:8091";
const SITE = "http://localhost:3100";

// Every run starts its own API, database and site, so the real data and the
// site on port 3000 are never touched.
export default defineConfig({
  testDir: "tests",
  fullyParallel: true,
  workers: 4,
  timeout: 60_000,
  expect: { timeout: 6_000 },
  reporter: "list",
  use: {
    baseURL: SITE,
    channel: "chrome",
    viewport: { width: 1360, height: 900 },
    actionTimeout: 7_000,
    screenshot: "only-on-failure",
  },
  webServer: [
    {
      command: `../.venv/bin/python tests/api.py ${API} ${SITE}`,
      url: `${API}/api/health`,
      gracefulShutdown: { signal: "SIGTERM", timeout: 10_000 },
    },
    {
      command: "npx next build && npx next start -p 3100",
      url: `${SITE}/login`,
      env: { BACKEND_ORIGIN: API },
      timeout: 180_000,
    },
  ],
});
