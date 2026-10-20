import { defineConfig, devices } from "@playwright/test";

/**
 * The end-to-end flow runs against the in-browser mock API, so it needs no
 * Django server and no database.  The mock is the same one the app ships with,
 * which is why the contract drift between the two went unnoticed; the flow
 * below is the regression test for that.
 */
export default defineConfig({
  testDir: "./e2e",
  timeout: 60_000,
  expect: { timeout: 15_000 },
  fullyParallel: false,
  workers: 1,
  reporter: [["list"]],
  use: {
    baseURL: "http://127.0.0.1:5173",
    trace: "retain-on-failure",
    video: "off",
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
  webServer: {
    command: "npx vite --port 5173 --strictPort",
    url: "http://127.0.0.1:5173",
    reuseExistingServer: true,
    timeout: 120_000,
    env: {
      VITE_USE_MOCKS: "true",
      VITE_API_URL: "/api/v1",
    },
  },
});
