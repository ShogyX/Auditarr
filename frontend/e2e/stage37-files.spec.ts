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

test.describe.configure({ mode: "serial" });

test("Stage 37 — Files page screenshot", async ({ page }) => {
  await page.setViewportSize({ width: 1600, height: 1000 });
  await loginAndSeed(page);
  await page.goto(`${LIVE_BASE}/files`);
  await expect(page.locator(".sidebar")).toBeVisible({ timeout: 10_000 });
  await page
    .waitForLoadState("networkidle", { timeout: 10_000 })
    .catch(() => {});
  await page.screenshot({
    path: "/tmp/auditarr-shots/stage37-files.png",
    fullPage: true,
  });
});

test("Stage 37 — column filter popover opens with Sort + Filter sections", async ({
  page,
}) => {
  await loginAndSeed(page);
  await page.goto(`${LIVE_BASE}/files`);
  await expect(page.locator(".sidebar")).toBeVisible({ timeout: 10_000 });
  await page
    .waitForLoadState("networkidle", { timeout: 10_000 })
    .catch(() => {});

  // Open the Severity column filter — a sortable column, so the
  // popover must show the SORT (Ascending/Descending) section
  // above the FILTER BY values list.
  const trigger = page
    .locator('button[aria-label^="Filter Severity"]')
    .first();
  await expect(trigger).toBeVisible({ timeout: 10_000 });
  await trigger.click();

  const dialog = page.getByRole("dialog", { name: /Filter Severity/i });
  await expect(dialog).toBeVisible({ timeout: 5_000 });

  // SORT section must appear.
  await expect(dialog.getByText("Sort", { exact: true })).toBeVisible();
  await expect(dialog.getByText(/Ascending/i)).toBeVisible();
  await expect(dialog.getByText(/Descending/i)).toBeVisible();

  // FILTER BY section must appear.
  await expect(dialog.getByText(/Filter by Severity/i)).toBeVisible();
  // Apply + Clear footer is always present.
  await expect(dialog.getByRole("button", { name: /Apply/i })).toBeVisible();

  await page.screenshot({
    path: "/tmp/auditarr-shots/stage37-files-popover.png",
    fullPage: false,
  });
});
