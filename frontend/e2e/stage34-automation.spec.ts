import { test, expect, type Page, request } from "@playwright/test";

const LIVE_BASE = "http://localhost:8000";

type Auth = {
  user: unknown;
  tokens: { access_token: string; refresh_token: string };
};

let cachedAuth: Auth | null = null;

async function loginAndSeed(page: Page) {
  if (!cachedAuth) {
    const ctx = await request.newContext();
    const loginRes = await ctx.post(`${LIVE_BASE}/api/v1/auth/login`, {
      data: { login: "visual_test", password: "visual-test-pw-1!" },
      headers: { "content-type": "application/json" },
    });
    const tokens = await loginRes.json();
    const meRes = await ctx.get(`${LIVE_BASE}/api/v1/auth/me`, {
      headers: { authorization: `Bearer ${tokens.access_token}` },
    });
    const user = await meRes.json();
    cachedAuth = { user, tokens };
    await ctx.dispose();
  }
  await page.addInitScript((auth: Auth) => {
    window.localStorage.setItem(
      "auditarr.auth",
      JSON.stringify({
        state: {
          user: auth.user,
          tokens: {
            accessToken: auth.tokens.access_token,
            refreshToken: auth.tokens.refresh_token,
            expiresAt: Date.now() + 3600_000,
          },
        },
        version: 0,
      }),
    );
    window.localStorage.setItem(
      "auditarr.ui",
      JSON.stringify({
        state: { theme: "dark", accent: "#6052ff", nav: "side" },
        version: 0,
      }),
    );
  }, cachedAuth);
}

test.describe.configure({ mode: "serial" });

test("Stage 34 — Rules automation tab screenshot", async ({ page }) => {
  await page.setViewportSize({ width: 1600, height: 1000 });
  await loginAndSeed(page);
  await page.goto(`${LIVE_BASE}/rules?tab=automation`);
  await expect(page.locator(".sidebar")).toBeVisible({ timeout: 10_000 });
  await page
    .waitForLoadState("networkidle", { timeout: 10_000 })
    .catch(() => {});
  await page.screenshot({
    path: "/tmp/auditarr-shots/stage34-automation.png",
    fullPage: true,
  });
});

test("Stage 34 — /automation redirects to /rules", async ({ page }) => {
  await loginAndSeed(page);
  await page.goto(`${LIVE_BASE}/automation`);
  // Wait for the redirect to settle.
  await page.waitForURL(/\/rules/, { timeout: 5_000 });
  expect(page.url()).toContain("/rules");
  expect(page.url()).toContain("tab=automation");
});

test("Stage 34 — Automation entry no longer in sidebar nav", async ({
  page,
}) => {
  await loginAndSeed(page);
  await page.goto(`${LIVE_BASE}/rules`);
  await expect(page.locator(".sidebar")).toBeVisible({ timeout: 10_000 });
  // The sidebar should NOT host an Automation top-level entry
  // anymore (it was removed in Stage 34 — automation is a tab
  // inside Rules now).
  const sidebarAutomation = page.locator(
    '.sidebar a[href="/automation"]',
  );
  await expect(sidebarAutomation).toHaveCount(0);
});
