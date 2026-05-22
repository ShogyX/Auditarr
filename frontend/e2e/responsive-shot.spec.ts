import { test, expect, type Page, request } from "@playwright/test";
const LIVE_BASE = "http://localhost:8000";
type Auth = { user: unknown; tokens: { access_token: string; refresh_token: string } };
let cachedAuth: Auth | null = null;
async function loginAndSeed(page: Page) {
  if (!cachedAuth) {
    const ctx = await request.newContext();
    const loginRes = await ctx.post(`${LIVE_BASE}/api/v1/auth/login`, { data: { login: "visual_test", password: "visual-test-pw-1!" }, headers: { "content-type": "application/json" } });
    const tokens = await loginRes.json();
    const meRes = await ctx.get(`${LIVE_BASE}/api/v1/auth/me`, { headers: { authorization: `Bearer ${tokens.access_token}` } });
    const user = await meRes.json();
    cachedAuth = { user, tokens };
    await ctx.dispose();
  }
  await page.addInitScript((auth: Auth) => {
    window.localStorage.setItem("auditarr.auth", JSON.stringify({ state: { user: auth.user, tokens: { accessToken: auth.tokens.access_token, refreshToken: auth.tokens.refresh_token, expiresAt: Date.now() + 3600_000 } }, version: 0 }));
    window.localStorage.setItem("auditarr.ui", JSON.stringify({ state: { theme: "dark", accent: "indigo", nav: "sidebar" }, version: 3 }));
  }, cachedAuth);
}
const PAGES = ["dashboard","files","rules","integrations"] as const;
const PATHS: Record<typeof PAGES[number], string> = { dashboard: "/", files: "/files", rules: "/rules", integrations: "/integrations" };

test.describe("tablet (900px)", () => {
  test.use({ viewport: { width: 900, height: 700 } });
  for (const p of PAGES) {
    test(`tablet: ${p}`, async ({ page }) => {
      await loginAndSeed(page);
      await page.goto(`${LIVE_BASE}${PATHS[p]}`);
      await expect(page.locator(".sidebar")).toBeVisible({ timeout: 10_000 });
      await page.waitForLoadState("networkidle", { timeout: 10_000 }).catch(() => {});
      await page.screenshot({ path: `/tmp/auditarr-shots/tablet-${p}.png`, fullPage: false });
    });
  }
});

test.describe("phone (420px)", () => {
  test.use({ viewport: { width: 420, height: 800 } });
  for (const p of PAGES) {
    test(`phone: ${p}`, async ({ page }) => {
      await loginAndSeed(page);
      await page.goto(`${LIVE_BASE}${PATHS[p]}`);
      await page.waitForLoadState("networkidle", { timeout: 10_000 }).catch(() => {});
      await page.screenshot({ path: `/tmp/auditarr-shots/phone-${p}.png`, fullPage: false });
    });
  }
});
