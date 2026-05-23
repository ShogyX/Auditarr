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

test("Stage 33 — notifications page screenshot", async ({ page }) => {
  await page.setViewportSize({ width: 1600, height: 1000 });
  await loginAndSeed(page);
  await page.goto(`${LIVE_BASE}/notifications`);
  await expect(page.locator(".sidebar")).toBeVisible({ timeout: 10_000 });
  await page
    .waitForLoadState("networkidle", { timeout: 10_000 })
    .catch(() => {});
  await page.screenshot({
    path: "/tmp/auditarr-shots/stage33-notifications-1600.png",
    fullPage: true,
  });
});

test("Stage 33 — Add channel popover opens", async ({ page }) => {
  await loginAndSeed(page);
  await page.goto(`${LIVE_BASE}/notifications`);
  await expect(page.locator(".sidebar")).toBeVisible({ timeout: 10_000 });
  await page
    .waitForLoadState("networkidle", { timeout: 10_000 })
    .catch(() => {});
  const headerBtn = page.getByRole("button", { name: /add channel/i });
  await expect(headerBtn).toBeVisible({ timeout: 10_000 });
  await headerBtn.click();
  // The popover renders with role=menu and an aria-label
  await expect(
    page.getByRole("menu", { name: /available channels/i }),
  ).toBeVisible({ timeout: 5_000 });
  await page.screenshot({
    path: "/tmp/auditarr-shots/stage33-notifications-popover.png",
    fullPage: true,
  });
});

test("Stage 33 — recent deliveries tile opens drawer when channels exist", async ({
  page,
}) => {
  await loginAndSeed(page);
  await page.goto(`${LIVE_BASE}/notifications`);
  await expect(page.locator(".sidebar")).toBeVisible({ timeout: 10_000 });
  await page
    .waitForLoadState("networkidle", { timeout: 10_000 })
    .catch(() => {});
  // Pulse strip only renders when channels are configured. If
  // the fixture user has none, just confirm the page loaded.
  const tile = page.getByRole("button", { name: /recent deliveries/i });
  const visible = await tile.isVisible().catch(() => false);
  if (visible) {
    await tile.click();
    await expect(page.locator(".ui-drawer")).toBeVisible({ timeout: 5_000 });
    await page.screenshot({
      path: "/tmp/auditarr-shots/stage33-notifications-drawer.png",
      fullPage: true,
    });
  } else {
    // No channels — verify the empty-state card renders.
    await expect(
      page.getByText(/no channels configured/i),
    ).toBeVisible({ timeout: 5_000 });
  }
});
