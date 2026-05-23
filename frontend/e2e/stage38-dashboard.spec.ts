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

test("Stage 38 — dashboard screenshot at 1440x900", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await loginAndSeed(page);
  await page.goto(`${LIVE_BASE}/`);
  await expect(page.locator(".sidebar")).toBeVisible({ timeout: 10_000 });
  await page
    .waitForLoadState("networkidle", { timeout: 10_000 })
    .catch(() => {});
  await page.screenshot({
    path: "/tmp/auditarr-shots/stage38-dashboard-1440.png",
    fullPage: true,
  });
});

test("Stage 38 — range selector renders 24H / 7D / 30D / 90D / All", async ({
  page,
}) => {
  await loginAndSeed(page);
  await page.goto(`${LIVE_BASE}/`);
  await expect(page.locator(".sidebar")).toBeVisible({ timeout: 10_000 });
  await page
    .waitForLoadState("networkidle", { timeout: 10_000 })
    .catch(() => {});
  const rg = page.getByRole("radiogroup", { name: /Time range/i });
  await expect(rg).toBeVisible({ timeout: 10_000 });
  for (const label of ["24H", "7D", "30D", "90D", "All"]) {
    await expect(
      rg.getByRole("radio", { name: label }),
    ).toBeVisible();
  }
});

test("Stage 38 — Focus button opens chart in modal", async ({ page }) => {
  await loginAndSeed(page);
  await page.goto(`${LIVE_BASE}/`);
  await expect(page.locator(".sidebar")).toBeVisible({ timeout: 10_000 });
  await page
    .waitForLoadState("networkidle", { timeout: 10_000 })
    .catch(() => {});
  const focus = page.getByRole("button", { name: /Focus|Open chart focus/i }).first();
  await expect(focus).toBeVisible({ timeout: 10_000 });
  await focus.click();
  await expect(
    page.getByRole("dialog", { name: /Playback trend/i }),
  ).toBeVisible({ timeout: 5_000 });
  await page.screenshot({
    path: "/tmp/auditarr-shots/stage38-dashboard-focus.png",
    fullPage: true,
  });
});

test("Stage 38 — pulse cell click routes (Library → /files)", async ({
  page,
}) => {
  await loginAndSeed(page);
  await page.goto(`${LIVE_BASE}/`);
  await expect(page.locator(".sidebar")).toBeVisible({ timeout: 10_000 });
  await page
    .waitForLoadState("networkidle", { timeout: 10_000 })
    .catch(() => {});
  const cell = page.locator('button.pulse-cell', { hasText: /Library/i }).first();
  await expect(cell).toBeVisible({ timeout: 10_000 });
  await cell.click();
  await page.waitForURL(/\/files/, { timeout: 5_000 });
  expect(page.url()).toContain("/files");
});
