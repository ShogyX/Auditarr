import { test, expect, type Page, request } from "@playwright/test";
const LIVE_BASE = "http://localhost:8000";
test.describe.configure({ mode: "serial" });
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
    window.localStorage.setItem("auditarr.ui", JSON.stringify({ state: { theme: "dark", accent: "#6052ff", nav: "side" }, version: 0 }));
  }, cachedAuth);
}
const pages = [
  { name: "plugins", url: "/plugins" },
  { name: "logs", url: "/system/logs" },
  { name: "help", url: "/help" },
  { name: "changelog", url: "/changelog" },
  { name: "account", url: "/account" },
  { name: "audit-log", url: "/settings/audit" },
  { name: "rules-new", url: "/rules/new" },
];
for (const p of pages) {
  test(`aux page ${p.name}`, async ({ page }) => {
    await loginAndSeed(page);
    await page.goto(`${LIVE_BASE}${p.url}`);
    await expect(page.locator(".sidebar")).toBeVisible({ timeout: 10_000 });
    await page.waitForLoadState("networkidle", { timeout: 10_000 }).catch(() => {});
    await page.screenshot({ path: `/tmp/auditarr-shots/aux-${p.name}.png`, fullPage: true });
  });
}
test("auth login (unauth'd)", async ({ page }) => {
  await page.goto(`${LIVE_BASE}/login`);
  await expect(page.getByRole("heading", { name: /sign in/i })).toBeVisible();
  await page.screenshot({ path: "/tmp/auditarr-shots/aux-login.png", fullPage: true });
});
