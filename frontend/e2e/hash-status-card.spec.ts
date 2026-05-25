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
}

test("Libraries page renders the Hash status card with all four tiles", async ({ page }) => {
  await page.setViewportSize({ width: 1600, height: 1400 });
  await login(page);
  await page.goto(`${LIVE_BASE}/libraries`);
  await page.waitForLoadState("networkidle", { timeout: 10_000 }).catch(() => {});
  await expect(page.getByText("Hash status")).toBeVisible({ timeout: 10_000 });
  for (const tile of ["Hashed", "Pending", "Omitted by policy", "Orphaned"]) {
    await expect(page.getByText(tile, { exact: true })).toBeVisible();
  }
  // Progress bar carries an aria-valuenow between 0 and 100
  const bar = page.getByRole("progressbar");
  await expect(bar).toBeVisible();
  const v = await bar.getAttribute("aria-valuenow");
  expect(Number(v)).toBeGreaterThanOrEqual(0);
  expect(Number(v)).toBeLessThanOrEqual(100);
  await page.screenshot({
    path: "/tmp/hash-status-card.png",
    clip: { x: 220, y: 100, width: 1100, height: 600 },
  });
});
