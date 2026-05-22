import { test, expect, type Page, request } from "@playwright/test";
const LIVE_BASE = "http://localhost:8000";
type Auth = { user: unknown; tokens: { access_token: string; refresh_token: string } };
let cachedAuth: Auth | null = null;
async function loginAndSeed(page: Page, theme: "light" | "dark" = "light") {
  if (!cachedAuth) {
    const ctx = await request.newContext();
    const loginRes = await ctx.post(`${LIVE_BASE}/api/v1/auth/login`, { data: { login: "visual_test", password: "visual-test-pw-1!" }, headers: { "content-type": "application/json" } });
    const tokens = await loginRes.json();
    const meRes = await ctx.get(`${LIVE_BASE}/api/v1/auth/me`, { headers: { authorization: `Bearer ${tokens.access_token}` } });
    const user = await meRes.json();
    cachedAuth = { user, tokens };
    await ctx.dispose();
  }
  await page.addInitScript((args: { auth: Auth; theme: string }) => {
    window.localStorage.setItem("auditarr.auth", JSON.stringify({ state: { user: args.auth.user, tokens: { accessToken: args.auth.tokens.access_token, refreshToken: args.auth.tokens.refresh_token, expiresAt: Date.now() + 3600_000 } }, version: 0 }));
    window.localStorage.setItem("auditarr.ui", JSON.stringify({ state: { theme: args.theme, accent: "indigo", nav: "sidebar" }, version: 3 }));
  }, { auth: cachedAuth, theme });
}
const PAGES = [
  { name: "dashboard", url: "/" },
  { name: "files", url: "/files" },
  { name: "rules", url: "/rules" },
  { name: "settings", url: "/settings" },
  { name: "optimization", url: "/optimization" },
  { name: "integrations", url: "/integrations" },
];
for (const p of PAGES) {
  test(`light theme: ${p.name}`, async ({ page }) => {
    await loginAndSeed(page, "light");
    await page.goto(`${LIVE_BASE}${p.url}`);
    await expect(page.locator(".sidebar")).toBeVisible({ timeout: 10_000 });
    await page.waitForLoadState("networkidle", { timeout: 15_000 }).catch(() => {});
    await page.screenshot({ path: `/tmp/auditarr-shots/light-${p.name}.png`, fullPage: false });
  });
}
