import { test, expect, type Page, request } from "@playwright/test";
const LIVE_BASE = "http://localhost:8000";
const USERNAME = "visual_test";
const PASSWORD = "visual-test-pw-1!";
test.describe.configure({ mode: "serial" });
type Auth = { user: unknown; tokens: { access_token: string; refresh_token: string } };
let cachedAuth: Auth | null = null;
async function loginAndSeed(page: Page) {
  if (!cachedAuth) {
    const ctx = await request.newContext();
    const loginRes = await ctx.post(`${LIVE_BASE}/api/v1/auth/login`, { data: { login: USERNAME, password: PASSWORD }, headers: { "content-type": "application/json" } });
    const tokens = await loginRes.json();
    const meRes = await ctx.get(`${LIVE_BASE}/api/v1/auth/me`, { headers: { authorization: `Bearer ${tokens.access_token}` } });
    const user = await meRes.json();
    cachedAuth = { user, tokens };
    await ctx.dispose();
  }
  await page.addInitScript((auth: Auth) => {
    window.localStorage.setItem("auditarr.auth", JSON.stringify({ state: { user: auth.user, tokens: { accessToken: auth.tokens.access_token, refreshToken: auth.tokens.refresh_token, expiresAt: Date.now() + 3600_000 } }, version: 0 }));
    window.localStorage.setItem("auditarr.ui", JSON.stringify({ state: { theme: "dark", accent: "#6052ff", nav: "side" }, version: 0 }));
  }, cachedAuth);
}
for (const section of ["libraries","path-mappings","proactive","runtime","secrets","system-info","housekeeping","tags","account-security","virustotal"]) {
  test(`settings section ${section}`, async ({ page }) => {
    await loginAndSeed(page);
    await page.goto(`${LIVE_BASE}/settings?section=${section}`);
    await expect(page.locator(".sidebar")).toBeVisible({ timeout: 10_000 });
    await page.waitForLoadState("networkidle", { timeout: 10_000 }).catch(() => {});
    await page.screenshot({ path: `/tmp/auditarr-shots/settings-${section}.png`, fullPage: true });
  });
}
