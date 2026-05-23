/**
 * Review fix verification — the Files column-header popover must
 * stay open when the operator clicks a value row inside it. The
 * earlier Stage 37 implementation closed on inside click; this
 * spec is the regression guard against the new pointerdown-with-
 * capture listener.
 */
import { test, expect, type Page, request } from "@playwright/test";

const LIVE_BASE = "http://localhost:8000";

type Auth = {
  user: unknown;
  tokens: { access_token: string; refresh_token: string };
};

let cachedAuth: Auth | null = null;

async function loginAndSeed(page: Page) {
  if (!cachedAuth) {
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
    cachedAuth = { user, tokens };
    await ctx.dispose();
  }
  await page.addInitScript((auth: Auth) => {
    window.localStorage.setItem(
      "auditarr.auth",
      JSON.stringify({
        state: {
          user: auth.user,
          tokens: {
            accessToken: auth.tokens.access_token,
            refreshToken: auth.tokens.refresh_token,
            expiresAt: Date.now() + 3600_000,
          },
        },
        version: 0,
      }),
    );
    window.localStorage.setItem(
      "auditarr.ui",
      JSON.stringify({
        state: { theme: "dark", accent: "#6052ff", nav: "side" },
        version: 0,
      }),
    );
  }, cachedAuth);
}

test("Files severity-column popover stays open when a value is clicked", async ({
  page,
}) => {
  await loginAndSeed(page);
  await page.goto(`${LIVE_BASE}/files`);
  await expect(page.locator(".sidebar")).toBeVisible({ timeout: 10_000 });
  await page
    .waitForLoadState("networkidle", { timeout: 10_000 })
    .catch(() => {});

  const trigger = page
    .locator('button[aria-label^="Filter Severity"]')
    .first();
  await expect(trigger).toBeVisible({ timeout: 10_000 });
  await trigger.click();

  const dialog = page.getByRole("dialog", { name: /Filter Severity/i });
  await expect(dialog).toBeVisible({ timeout: 5_000 });

  // Click a value row — the aria-label may be "Include OK",
  // "Exclude OK" or "Clear OK" depending on previous state.
  const row = dialog.getByRole("button", {
    name: /(Include|Exclude|Clear) OK$/,
  });
  await row.click();
  await page.waitForTimeout(200);

  // The popover MUST still be visible — spec bullet:
  // "the column sort disappears... this should not happen, it
  // should not disappear unless the user clicks out of it or
  // clicks apply".
  await expect(dialog).toBeVisible({ timeout: 2_000 });

  // Click a SECOND value row to confirm the guard survives
  // multiple consecutive inside clicks.
  const row2 = dialog.getByRole("button", {
    name: /(Include|Exclude|Clear) Warning$/,
  });
  await row2.click();
  await page.waitForTimeout(200);
  await expect(dialog).toBeVisible({ timeout: 2_000 });

  // Click Apply → popover closes.
  await dialog.getByRole("button", { name: /^Apply$/ }).click();
  await expect(dialog).not.toBeVisible({ timeout: 2_000 });
});

test("Files severity-column popover closes on outside click", async ({
  page,
}) => {
  await loginAndSeed(page);
  await page.goto(`${LIVE_BASE}/files`);
  await expect(page.locator(".sidebar")).toBeVisible({ timeout: 10_000 });
  await page
    .waitForLoadState("networkidle", { timeout: 10_000 })
    .catch(() => {});

  const trigger = page
    .locator('button[aria-label^="Filter Severity"]')
    .first();
  await trigger.click();
  const dialog = page.getByRole("dialog", { name: /Filter Severity/i });
  await expect(dialog).toBeVisible({ timeout: 5_000 });

  // Click the page header — outside the popover.
  await page.getByRole("heading", { name: /Files/i }).first().click();
  await expect(dialog).not.toBeVisible({ timeout: 2_000 });
});
