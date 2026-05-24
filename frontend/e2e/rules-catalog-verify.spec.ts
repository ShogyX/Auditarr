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

test("rules page tab strip shows the 144-builtin count", async ({ page }) => {
  await page.setViewportSize({ width: 1600, height: 1400 });
  await loginAndSeed(page);
  await page.goto(`${LIVE_BASE}/rules`);
  await expect(page.locator(".sidebar")).toBeVisible({ timeout: 10_000 });
  await page.waitForLoadState("networkidle", { timeout: 15_000 }).catch(() => {});

  // Tab labels render as "Built-in 144" — match anywhere in the page.
  await expect(page.getByText(/Built-in\s+144/)).toBeVisible({ timeout: 10_000 });
  await expect(page.getByText(/149\s+rules/)).toBeVisible();

  // Click the Built-in label by its surrounding container so the
  // Built-in rules show.
  await page.getByText(/Built-in\s+144/).first().click();
  await page.waitForTimeout(1500);

  // Spot-check kept rules are present
  for (const re of [
    /Orphaned files/,
    /Unknown video codec/,
    /VirusTotal non-clean/,
    /Executable file in library/,
    /Very high bitrate/,
    /Missing subtitles \(English audio\)/,
    /Very small media file/,
  ]) {
    await expect(page.getByText(re).first()).toBeVisible({ timeout: 5_000 });
  }

  // Removed rules must NOT be present
  for (const re of [
    /Likely transcode trigger \(4K HEVC 10-bit\)$/,
    /^Plex incompatible video codec$/,
    /^Jellyfin incompatible video codec$/,
    /^Non-media file extension$/,
  ]) {
    await expect(page.getByText(re)).toHaveCount(0);
  }

  // Spot-check catalog rules
  await expect(page.getByText(/Container: AVI/).first()).toBeVisible();
  await expect(page.getByText(/Dolby Vision: Profile 5/).first()).toBeVisible();

  await page.screenshot({ path: "/tmp/rules-builtin-tab.png", fullPage: true });
});
