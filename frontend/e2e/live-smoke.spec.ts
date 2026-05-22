/**
 * Live install smoke — points Playwright at the running backend at
 * localhost:8000 to capture screenshots of the redesigned shell as
 * served from ``/opt/auditarr/``. Skips by default; opt in with
 * ``PLAYWRIGHT_LIVE=1`` so we don't accidentally couple the unit
 * preview tests to a deployed backend.
 */
import { test, expect } from "@playwright/test";

const LIVE = process.env.PLAYWRIGHT_LIVE === "1";

test.describe.configure({ mode: "serial" });

test.skip(!LIVE, "set PLAYWRIGHT_LIVE=1 to exercise the live backend");

test("login page renders new shell tokens (dark)", async ({ page }) => {
  await page.goto("http://localhost:8000/");
  // The app boots in light mode by default. Flip to dark to verify
  // the redesigned token cascade.
  await page.evaluate(() =>
    document.documentElement.setAttribute("data-theme", "dark"),
  );
  await expect(
    page.getByRole("heading", { name: /sign in/i }),
  ).toBeVisible({ timeout: 10_000 });

  const bg = await page.evaluate(
    () => getComputedStyle(document.body).backgroundColor,
  );
  expect(bg).not.toEqual("rgba(0, 0, 0, 0)");
  await page.screenshot({
    path: "/tmp/live-login-dark.png",
    fullPage: true,
  });
});
