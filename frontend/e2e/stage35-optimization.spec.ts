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

test("Stage 35 — Optimization queue title + Pause worker button", async ({
  page,
}) => {
  await loginAndSeed(page);
  await page.goto(`${LIVE_BASE}/optimization`);
  await expect(page.locator(".sidebar")).toBeVisible({ timeout: 10_000 });
  await page
    .waitForLoadState("networkidle", { timeout: 10_000 })
    .catch(() => {});
  await expect(
    page.getByRole("heading", { name: /Optimization queue/i }),
  ).toBeVisible({ timeout: 10_000 });
  await expect(
    page.getByRole("button", { name: /Pause worker|Resume worker/i }),
  ).toBeVisible();
});

test("Stage 35 — Suggested candidates card renders", async ({ page }) => {
  await loginAndSeed(page);
  await page.goto(`${LIVE_BASE}/optimization`);
  await expect(page.locator(".sidebar")).toBeVisible({ timeout: 10_000 });
  await page
    .waitForLoadState("networkidle", { timeout: 10_000 })
    .catch(() => {});
  await expect(
    page.getByText(/Suggested candidates/i).first(),
  ).toBeVisible({ timeout: 10_000 });
});

test("Stage 35 — Optimization full-page screenshot", async ({ page }) => {
  await page.setViewportSize({ width: 1600, height: 1000 });
  await loginAndSeed(page);
  await page.goto(`${LIVE_BASE}/optimization`);
  await expect(page.locator(".sidebar")).toBeVisible({ timeout: 10_000 });
  await page
    .waitForLoadState("networkidle", { timeout: 10_000 })
    .catch(() => {});
  await page.screenshot({
    path: "/tmp/auditarr-shots/stage35-optimization.png",
    fullPage: true,
  });
});
