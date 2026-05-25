import { test, expect, type Page, request } from "@playwright/test";

const LIVE_BASE = "http://localhost:8000";

async function loginAndSeed(page: Page) {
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
  await ctx.dispose();
  await page.addInitScript(({ user, tokens }) => {
    window.localStorage.setItem(
      "auditarr.auth",
      JSON.stringify({
        state: {
          user,
          tokens: {
            accessToken: tokens.access_token,
            refreshToken: tokens.refresh_token,
            expiresAt: Date.now() + 3600_000,
          },
        },
        version: 0,
      }),
    );
  }, { user, tokens });
}

test("scan progress strip is always visible in the topbar", async ({ page }) => {
  await page.setViewportSize({ width: 1600, height: 900 });
  await loginAndSeed(page);
  for (const route of ["/", "/files", "/rules", "/integrations", "/settings"]) {
    await page.goto(`${LIVE_BASE}${route}`);
    await page.waitForLoadState("networkidle", { timeout: 10_000 }).catch(() => {});
    // The persistent strip lives inside the topbar (with .tb-scan).
    const strip = page.locator("header.topbar .tb-scan, .fixed .tb-scan");
    await expect(strip).toBeVisible({ timeout: 5_000 });
    // Idle state: pill reads "No scan running" + counter is "—".
    const status = page.locator(".tb-scan [role='status']");
    await expect(status).toHaveAttribute("data-scan-state", /idle|scanning|enumerating|complete/);
    console.log(`${route}: data-scan-state =`, await status.getAttribute("data-scan-state"));
  }
  await page.goto(`${LIVE_BASE}/files`);
  await page.screenshot({ path: "/tmp/scan-strip-files.png", clip: { x: 220, y: 0, width: 1380, height: 120 } });
});
