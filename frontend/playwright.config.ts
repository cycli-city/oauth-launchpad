import { defineConfig, devices } from "@playwright/test";

const DATABASE =
  process.env.E2E_DATABASE_URL ??
  "postgresql://launchpad:launchpad@localhost:5432/launchpad_e2e";
const API = "http://127.0.0.1:8010";
const WEB = "http://127.0.0.1:3010";
/** Set to test a deployed site instead of starting one here. */
const DEPLOYED = process.env.E2E_BASE_URL;

/**
 * Real browser, real API, real Postgres, curated library. Live research is off, so a test run
 * costs nothing and never depends on a model or on a provider's website.
 */
export default defineConfig({
  testDir: "e2e",
  fullyParallel: true,
  reporter: "list",
  timeout: 30_000,
  // Reduced motion: a colour caught halfway through a transition is not what a reader sees.
  use: { baseURL: DEPLOYED ?? WEB, trace: "retain-on-failure", contextOptions: { reducedMotion: "reduce" } },
  projects: [
    { name: "desktop", use: { ...devices["Desktop Chrome"] } },
    { name: "phone", use: { ...devices["Pixel 7"] } },
  ],
  webServer: DEPLOYED
    ? undefined
    : [
    {
      command:
        "uv run alembic upgrade head && uv run launchpad seed && uv run launchpad serve --port 8010",
      cwd: "../backend",
      url: `${API}/api/health`,
      env: { DATABASE_URL: DATABASE, LAUNCHPAD_GATEWAY: "off" },
      timeout: 90_000,
    },
    {
      command: "npm run build && npm run start -- -p 3010",
      url: WEB,
      env: { API_URL: API },
      timeout: 180_000,
    },
  ],
});
