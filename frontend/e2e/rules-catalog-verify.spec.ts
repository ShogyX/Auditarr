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

test("rules page tab strip shows the 137-builtin count", async ({ page }) => {
  await page.setViewportSize({ width: 1600, height: 1400 });
  await loginAndSeed(page);
  await page.goto(`${LIVE_BASE}/rules`);
  await expect(page.locator(".sidebar")).toBeVisible({ timeout: 10_000 });
  await page.waitForLoadState("networkidle", { timeout: 15_000 }).catch(() => {});

  // Tab labels render as "Built-in 137" — match anywhere in the page.
  await expect(page.getByText(/Built-in\s+137/)).toBeVisible({ timeout: 10_000 });

  await page.getByText(/Built-in\s+137/).first().click();
  await page.waitForTimeout(1500);

  // 7 legacy keepers — names unchanged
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

  // Catalog rules now use Excel canonical names
  for (const re of [
    /AVI container/,
    /DV Profile 5 \(no HDR10 fallback\)/,
    /H\.264 High 10 \(Hi10P\)/,
    /HEVC Main 10 \(10-bit\)/,
    /Dolby TrueHD \(lossless\)/,
    /HDR10\+/,
    /Apple ProRes \(any variant\)/,
    /Variable frame rate/,
  ]) {
    await expect(page.getByText(re).first()).toBeVisible({ timeout: 5_000 });
  }

  // Old descriptive names must be gone
  for (const re of [
    /^Container: AVI \(legacy\)$/,
    /^Catalog: video\./,
    /^Dolby Vision: Profile 5$/,
    /^Video: H\.264 Hi10P/,
    /^Plex incompatible video codec$/,
    /^Likely transcode trigger/,
  ]) {
    await expect(page.getByText(re)).toHaveCount(0);
  }

  await page.screenshot({ path: "/tmp/rules-builtin-tab.png", fullPage: true });
});
