/**
 * Stage 2+ — authenticated live screenshots.
 *
 * Logs into the running ``/opt/auditarr/`` backend with the
 * ``visual_test`` admin (seeded once by the test runner), then
 * navigates each redesigned page and captures a full-page
 * screenshot. The screenshots land in /tmp/auditarr-shots/ so we
 * can sanity-check the visual diff against the design package
 * without committing binary blobs.
 *
 * Gated behind PLAYWRIGHT_LIVE=1 so it doesn't run in the unit
 * preview suite.
 */
import { test, expect, request, type Page } from "@playwright/test";

const LIVE = process.env.PLAYWRIGHT_LIVE === "1";

test.skip(!LIVE, "set PLAYWRIGHT_LIVE=1 to exercise the live backend");

const LIVE_BASE = "http://localhost:8000";
const USERNAME = "visual_test";
const PASSWORD = "visual-test-pw-1!";

test.describe.configure({ mode: "serial" });

let cachedAuth: { user: unknown; tokens: { access_token: string; refresh_token: string } } | null = null;

async function loginAndSeed(page: Page) {
  if (!cachedAuth) {
    const ctx = await request.newContext();
    const loginRes = await ctx.post(`${LIVE_BASE}/api/v1/auth/login`, {
      data: { login: USERNAME, password: PASSWORD },
      headers: { "content-type": "application/json" },
    });
    expect(loginRes.ok()).toBeTruthy();
    const tokens = await loginRes.json();
    const meRes = await ctx.get(`${LIVE_BASE}/api/v1/auth/me`, {
      headers: { authorization: `Bearer ${tokens.access_token}` },
    });
    expect(meRes.ok()).toBeTruthy();
    const user = await meRes.json();
    cachedAuth = { user, tokens };
    await ctx.dispose();
  }
  const { user, tokens } = cachedAuth;

  await page.addInitScript(
    ({ user, tokens }: { user: unknown; tokens: { access_token: string; refresh_token: string } }) => {
      window.localStorage.setItem(
        "auditarr.auth",
        JSON.stringify({
          state: {
            user,
            tokens: {
              accessToken: tokens.access_token,
              refreshToken: tokens.refresh_token,
              expiresAt: Date.now() + 60 * 60 * 1000,
            },
          },
          version: 0,
        }),
      );
      // Force dark theme so the screenshots match the design's
      // dark mockups.
      window.localStorage.setItem(
        "auditarr.ui",
        JSON.stringify({
          state: { theme: "dark", accent: "#6052ff", nav: "side" },
          version: 0,
        }),
      );
    },
    { user, tokens },
  );
}

test("dashboard renders with redesigned layout", async ({ page }) => {
  await loginAndSeed(page);
  await page.goto(`${LIVE_BASE}/`);
  await expect(page.locator(".sidebar")).toBeVisible({ timeout: 10_000 });
  await expect(page.locator(".topbar")).toBeVisible();
  await expect(page.locator(".pulse-strip")).toBeVisible();
  await page.waitForLoadState("networkidle", { timeout: 15_000 }).catch(() => {});
  await page.screenshot({
    path: "/tmp/auditarr-shots/dashboard.png",
    fullPage: true,
  });
});

test("files page renders", async ({ page }) => {
  await loginAndSeed(page);
  await page.goto(`${LIVE_BASE}/files`);
  await expect(page.locator(".sidebar")).toBeVisible({ timeout: 10_000 });
  await page.waitForLoadState("networkidle", { timeout: 15_000 }).catch(() => {});
  await page.screenshot({
    path: "/tmp/auditarr-shots/files.png",
    fullPage: true,
  });
});

test("rules page renders", async ({ page }) => {
  await loginAndSeed(page);
  await page.goto(`${LIVE_BASE}/rules`);
  await expect(page.locator(".sidebar")).toBeVisible({ timeout: 10_000 });
  await page.waitForLoadState("networkidle", { timeout: 15_000 }).catch(() => {});
  await page.screenshot({
    path: "/tmp/auditarr-shots/rules.png",
    fullPage: true,
  });
});

test("optimization page renders", async ({ page }) => {
  await loginAndSeed(page);
  await page.goto(`${LIVE_BASE}/optimization`);
  await expect(page.locator(".sidebar")).toBeVisible({ timeout: 10_000 });
  await page.waitForLoadState("networkidle", { timeout: 15_000 }).catch(() => {});
  await page.screenshot({
    path: "/tmp/auditarr-shots/optimization.png",
    fullPage: true,
  });
});

test("integrations page renders", async ({ page }) => {
  await loginAndSeed(page);
  await page.goto(`${LIVE_BASE}/integrations`);
  await expect(page.locator(".sidebar")).toBeVisible({ timeout: 10_000 });
  await page.waitForLoadState("networkidle", { timeout: 15_000 }).catch(() => {});
  await page.screenshot({
    path: "/tmp/auditarr-shots/integrations.png",
    fullPage: true,
  });
});

test("settings page renders", async ({ page }) => {
  await loginAndSeed(page);
  await page.goto(`${LIVE_BASE}/settings`);
  await expect(page.locator(".sidebar")).toBeVisible({ timeout: 10_000 });
  await page.waitForLoadState("networkidle", { timeout: 15_000 }).catch(() => {});
  await page.screenshot({
    path: "/tmp/auditarr-shots/settings.png",
    fullPage: true,
  });
});

test("playback page renders", async ({ page }) => {
  await loginAndSeed(page);
  await page.goto(`${LIVE_BASE}/playback`);
  await expect(page.locator(".sidebar")).toBeVisible({ timeout: 10_000 });
  await page.waitForLoadState("networkidle", { timeout: 15_000 }).catch(() => {});
  await page.screenshot({
    path: "/tmp/auditarr-shots/playback.png",
    fullPage: true,
  });
});

test("settings → proactive panel renders", async ({ page }) => {
  await loginAndSeed(page);
  await page.goto(`${LIVE_BASE}/settings?section=proactive`);
  await expect(page.locator(".sidebar")).toBeVisible({ timeout: 10_000 });
  await page.waitForLoadState("networkidle", { timeout: 15_000 }).catch(() => {});
  await page.screenshot({
    path: "/tmp/auditarr-shots/settings-proactive.png",
    fullPage: true,
  });
});
