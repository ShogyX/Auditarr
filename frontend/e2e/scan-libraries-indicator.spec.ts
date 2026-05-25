import { test, expect, type Page, request } from "@playwright/test";

const LIVE_BASE = "http://localhost:8000";

async function login(page: Page) {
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
    window.localStorage.setItem("auditarr.auth", JSON.stringify({
      state: { user, tokens: { accessToken: tokens.access_token, refreshToken: tokens.refresh_token, expiresAt: Date.now() + 3600_000 } },
      version: 0,
    }));
  }, { user, tokens });
  return tokens.access_token as string;
}

test("Libraries page shows a Scanning indicator on the active library row", async ({ page }) => {
  await page.setViewportSize({ width: 1600, height: 900 });
  const token = await login(page);

  const libsRes = await page.request.get(`${LIVE_BASE}/api/v1/libraries`, {
    headers: { authorization: `Bearer ${token}` },
  });
  const libs = await libsRes.json();
  // Pick TV — large enough (~73k files) that the scan stays running
  // long enough for the indicator to be observable. Small libraries
  // (AnimeMovies ~189 files) complete in ~7s, often before the
  // page's WS connection has finished establishing.
  const target = libs.find((l: { name: string }) => l.name === "TV") ?? libs[0];

  await page.goto(`${LIVE_BASE}/libraries`);
  await page.waitForLoadState("networkidle", { timeout: 10_000 }).catch(() => {});
  // Let the WS connection settle before we trigger the scan.
  await page.waitForTimeout(1500);

  await page.request.post(`${LIVE_BASE}/api/v1/scans/libraries/${target.id}`, {
    headers: { authorization: `Bearer ${token}`, "content-type": "application/json" },
    data: { mode: "incremental" },
  });

  // The indicator should appear within a few seconds (scan.started
  // arrives via the WS bus → Redis bridge → scanProgressStore →
  // LibrariesPage row re-render).
  const scanningRow = page.locator(`tr[data-scanning="true"]`);
  await expect(scanningRow).toBeVisible({ timeout: 20_000 });
  await expect(scanningRow.locator(".lib-scanning")).toContainText(/Scanning/);
  await page.screenshot({
    path: "/tmp/lib-scanning-indicator.png",
    clip: { x: 220, y: 100, width: 1100, height: 400 },
  });
});
