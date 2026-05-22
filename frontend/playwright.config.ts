/**
 * Playwright config — v1.10 frontend redesign verification.
 *
 * Each stage of the redesign runs this suite to catch shell regressions
 * (sidebar/topbar mounting, route reachability, dark/light contrast)
 * before merging. We deliberately point at the LOCAL Vite preview build
 * rather than the live ``/opt/auditarr`` install so the tests exercise
 * the artifacts we're about to ship, not whatever happened to be
 * deployed when the test runner started.
 *
 * Tests are run headless in Chromium only; multi-browser coverage is a
 * future stage. The Vite preview server boots on a fresh port for each
 * test session to avoid colliding with the dev server.
 */
import { defineConfig, devices } from "@playwright/test";

const PORT = 4173;

export default defineConfig({
  testDir: "./e2e",
  fullyParallel: false, // shell-level tests; serial is fine
  forbidOnly: !!process.env.CI,
  retries: process.env.CI ? 1 : 0,
  workers: 1,
  reporter: [["list"], ["html", { outputFolder: "playwright-report", open: "never" }]],
  use: {
    baseURL: `http://localhost:${PORT}`,
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
    viewport: { width: 1480, height: 960 },
    colorScheme: "dark",
  },
  projects: [
    {
      name: "chromium",
      use: { ...devices["Desktop Chrome"] },
    },
  ],
  webServer: {
    // ``vite preview`` serves the production bundle. Build must have
    // run first; the test runner is fine assuming the dev wrapper
    // either built explicitly or uses ``--build``.
    command: `npm run preview -- --port ${PORT} --strictPort`,
    port: PORT,
    reuseExistingServer: !process.env.CI,
    timeout: 60_000,
  },
});
