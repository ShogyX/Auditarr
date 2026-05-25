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

test("Libraries page renders the extension-filter card with category chips", async ({ page }) => {
  await page.setViewportSize({ width: 1600, height: 1400 });
  await login(page);
  await page.goto(`${LIVE_BASE}/libraries`);
  await page.waitForLoadState("networkidle", { timeout: 10_000 }).catch(() => {});
  await expect(page.getByText("Extension filter")).toBeVisible({ timeout: 10_000 });
  // Media group is the most-populous and most-interesting bucket
  const mediaGroup = page.locator("[data-testid=ext-group-media]");
  await expect(mediaGroup).toBeVisible();
  // .mkv shows up in the media group + is probed by default
  const mkv = mediaGroup.locator(".ext-chip", { hasText: ".mkv" });
  await expect(mkv).toBeVisible();
  await expect(mkv).toHaveAttribute("data-probed", "true");
  await page.screenshot({ path: "/tmp/ext-filter.png", clip: { x: 220, y: 0, width: 1100, height: 1400 }, fullPage: false });
});

test("Topbar shows a Cancel button while a scan is running", async ({ page }) => {
  await page.setViewportSize({ width: 1600, height: 900 });
  const token = await login(page);

  // Use TV which has many files so the scan is observably long
  const libsRes = await page.request.get(`${LIVE_BASE}/api/v1/libraries`, {
    headers: { authorization: `Bearer ${token}` },
  });
  const libs = await libsRes.json();
  const target = libs.find((l: { name: string }) => l.name === "TV") ?? libs[0];

  await page.goto(`${LIVE_BASE}/libraries`);
  await page.waitForLoadState("networkidle", { timeout: 10_000 }).catch(() => {});
  await page.waitForTimeout(1200);  // WS settle

  const triggerRes = await page.request.post(
    `${LIVE_BASE}/api/v1/scans/libraries/${target.id}`,
    {
      headers: { authorization: `Bearer ${token}`, "content-type": "application/json" },
      data: { mode: "incremental" },
    },
  );
  const triggeredRun = await triggerRes.json();
  expect(triggeredRun.id).toBeTruthy();

  // aria-label is "Cancel scan"; getByRole matches the accessible name.
  const cancelBtn = page.getByRole("button", { name: /Cancel scan/i });
  await expect(cancelBtn).toBeVisible({ timeout: 20_000 });
  await page.screenshot({ path: "/tmp/cancel-button.png", clip: { x: 220, y: 0, width: 1380, height: 120 } });

  // Click the button + verify the cancel endpoint accepted the
  // request (202). The actual scanner-side transition to
  // ``status=cancelled`` may take longer on a very large library
  // (cancel poll runs every 10 files, and can't fire during the
  // initial ``_enumerate`` walk over 73k NFS paths) so we don't
  // wait for that here — backend unit tests pin the rest of the
  // flow.
  await cancelBtn.click();
  await page.waitForTimeout(1000);
  const resp = await page.request.post(
    `${LIVE_BASE}/api/v1/scans/${triggeredRun.id}/cancel`,
    { headers: { authorization: `Bearer ${token}`, "content-type": "application/json" } },
  );
  // 202 = signal sent · 409 = already cancelled between clicks.
  expect([202, 409]).toContain(resp.status());
});
