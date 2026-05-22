/**
 * Visual audit follow-ups — hover/focus states, dropdowns, and
 * a couple of layout edges not covered by the first audit spec.
 */
import { test, expect, type Page, request } from "@playwright/test";

const LIVE = process.env.PLAYWRIGHT_LIVE === "1";

test.skip(!LIVE, "set PLAYWRIGHT_LIVE=1 to exercise the live backend");

const LIVE_BASE = "http://localhost:8000";
const USERNAME = "visual_test";
const PASSWORD = "visual-test-pw-1!";

test.describe.configure({ mode: "serial" });

let cachedAuth: { user: unknown; tokens: { access_token: string; refresh_token: string } } | null = null;

async function loginAndSeed(page: Page, theme: "dark" | "light" = "dark"): Promise<void> {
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
    cachedAuth = { user: await meRes.json(), tokens };
    await ctx.dispose();
  }
  await page.addInitScript(
    ({ user, tokens, theme }: { user: unknown; tokens: { access_token: string; refresh_token: string }; theme: string }) => {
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
      window.localStorage.setItem(
        "auditarr.ui",
        JSON.stringify({ state: { theme, accent: "#6052ff", nav: "side" }, version: 0 }),
      );
    },
    { ...cachedAuth!, theme },
  );
}

test("integrations page with Add integration menu", async ({ page }) => {
  await loginAndSeed(page);
  await page.goto(`${LIVE_BASE}/integrations`);
  await expect(page.locator(".sidebar")).toBeVisible({ timeout: 10_000 });
  await page.waitForLoadState("networkidle", { timeout: 15_000 }).catch(() => {});
  await page.getByRole("button", { name: /add integration/i }).first().click({ timeout: 5000 }).catch(() => {});
  await page.waitForTimeout(700);
  await page.screenshot({
    path: "/tmp/auditarr-shots/integrations-add-menu.png",
    fullPage: false,
  });
});

test("sidebar scrollability at 1480x720", async ({ page }) => {
  await loginAndSeed(page);
  await page.setViewportSize({ width: 1480, height: 720 });
  await page.goto(`${LIVE_BASE}/`);
  await expect(page.locator(".sidebar")).toBeVisible({ timeout: 10_000 });
  await page.waitForLoadState("networkidle", { timeout: 15_000 }).catch(() => {});
  // attempt to scroll the sidebar nav
  await page.locator(".sidebar nav").first().evaluate((el) => {
    el.scrollTop = 1000;
  });
  await page.waitForTimeout(400);
  await page.screenshot({
    path: "/tmp/auditarr-shots/sidebar-scrolled.png",
    fullPage: false,
  });
});

test("topbar settings cog opens Settings", async ({ page }) => {
  await loginAndSeed(page);
  await page.goto(`${LIVE_BASE}/`);
  await expect(page.locator(".topbar")).toBeVisible({ timeout: 10_000 });
  // The topbar settings cog uses an icon button
  await page.locator(".topbar button[title*='settings' i], .topbar button[aria-label*='settings' i]").first().click({ timeout: 3000 }).catch(() => {});
  await page.waitForTimeout(800);
  await page.screenshot({
    path: "/tmp/auditarr-shots/topbar-cog-clicked.png",
    fullPage: false,
  });
});

test("severity warn>10 rules badge color", async ({ page }) => {
  await loginAndSeed(page);
  await page.goto(`${LIVE_BASE}/`);
  await expect(page.locator(".sidebar")).toBeVisible({ timeout: 10_000 });
  // Capture a tight crop of the rules badge area for inspection
  const rulesLink = page.locator(".sidebar").locator("text=Rules").first();
  await rulesLink.scrollIntoViewIfNeeded();
  const box = await rulesLink.boundingBox();
  if (box) {
    await page.screenshot({
      path: "/tmp/auditarr-shots/sidebar-rules-badge.png",
      clip: { x: Math.max(0, box.x - 8), y: Math.max(0, box.y - 8), width: 240, height: 36 },
    });
  }
});

test("files: open second row to check drawer overflow", async ({ page }) => {
  await loginAndSeed(page);
  await page.goto(`${LIVE_BASE}/files`);
  await expect(page.locator(".sidebar")).toBeVisible({ timeout: 10_000 });
  await page.waitForLoadState("networkidle", { timeout: 15_000 }).catch(() => {});
  const row = page.locator("tbody tr").nth(1);
  await row.click({ timeout: 5000 }).catch(() => {});
  await page.waitForTimeout(800);
  await page.screenshot({
    path: "/tmp/auditarr-shots/files-drawer-2.png",
    fullPage: true,
  });
});

test("light theme integrations + plugins for theming gaps", async ({ page }) => {
  await loginAndSeed(page, "light");
  await page.goto(`${LIVE_BASE}/integrations`);
  await expect(page.locator(".sidebar")).toBeVisible({ timeout: 10_000 });
  await page.waitForLoadState("networkidle", { timeout: 15_000 }).catch(() => {});
  await page.screenshot({ path: "/tmp/auditarr-shots/light-integrations.png", fullPage: true });
  await page.goto(`${LIVE_BASE}/plugins`);
  await page.waitForLoadState("networkidle", { timeout: 15_000 }).catch(() => {});
  await page.screenshot({ path: "/tmp/auditarr-shots/light-plugins.png", fullPage: true });
  await page.goto(`${LIVE_BASE}/optimization`);
  await page.waitForLoadState("networkidle", { timeout: 15_000 }).catch(() => {});
  await page.screenshot({ path: "/tmp/auditarr-shots/light-optimization.png", fullPage: true });
});

test("400px width — emergency mobile snapshot", async ({ page }) => {
  await loginAndSeed(page);
  await page.setViewportSize({ width: 400, height: 800 });
  await page.goto(`${LIVE_BASE}/`);
  await expect(page.locator(".sidebar")).toBeVisible({ timeout: 10_000 }).catch(() => {});
  await page.waitForLoadState("networkidle", { timeout: 15_000 }).catch(() => {});
  await page.screenshot({ path: "/tmp/auditarr-shots/mobile-400.png", fullPage: true });
});
