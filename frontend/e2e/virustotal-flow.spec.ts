/**
 * VirusTotal end-to-end smoke — open the integration tile drill-in,
 * open the queue drawer, confirm the new "Run drain now" button is
 * present, click it, confirm a success toast appears.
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

test("VT queue drawer opens with Run drain now button", async ({ page }) => {
  await page.setViewportSize({ width: 1600, height: 1000 });
  await loginAndSeed(page);
  await page.goto(`${LIVE_BASE}/integrations`);
  await expect(page.locator(".sidebar")).toBeVisible({ timeout: 10_000 });
  await page
    .waitForLoadState("networkidle", { timeout: 10_000 })
    .catch(() => {});

  // Find the VT tile by its "VirusTotal" name and click the
  // queue-summary button inside it. There may be multiple
  // buttons; the queue trigger says "Files awaiting lookup".
  const vtTile = page
    .locator(".card")
    .filter({ hasText: "VirusTotal" })
    .first();
  await expect(vtTile).toBeVisible({ timeout: 10_000 });

  // Click the "Files awaiting lookup" row to open the drawer.
  const queueBtn = vtTile.getByText(/Files awaiting lookup/i);
  await queueBtn.click();

  // Drawer opens with role=dialog + the VT lookup queue title.
  const drawer = page.getByRole("dialog", {
    name: /VirusTotal lookup queue/i,
  });
  await expect(drawer).toBeVisible({ timeout: 5_000 });

  // The new "Run drain now" button must be in the footer.
  const drainBtn = drawer.getByRole("button", { name: /Run drain now/i });
  await expect(drainBtn).toBeVisible({ timeout: 5_000 });
  await page.screenshot({
    path: "/tmp/auditarr-shots/virustotal-drawer-with-drain.png",
    fullPage: false,
  });
});

test("Run drain now button triggers the drain", async ({ page }) => {
  await page.setViewportSize({ width: 1600, height: 1000 });
  await loginAndSeed(page);
  await page.goto(`${LIVE_BASE}/integrations`);
  await expect(page.locator(".sidebar")).toBeVisible({ timeout: 10_000 });
  await page
    .waitForLoadState("networkidle", { timeout: 10_000 })
    .catch(() => {});

  const vtTile = page
    .locator(".card")
    .filter({ hasText: "VirusTotal" })
    .first();
  const queueBtn = vtTile.getByText(/Files awaiting lookup/i);
  await queueBtn.click();

  const drawer = page.getByRole("dialog", {
    name: /VirusTotal lookup queue/i,
  });
  await expect(drawer).toBeVisible({ timeout: 5_000 });

  const drainBtn = drawer.getByRole("button", { name: /Run drain now/i });
  await drainBtn.click();

  // The button enters "Draining…" state, then we expect a toast
  // (success or info). Use a permissive matcher for the toast
  // text since the counters vary.
  await expect(
    page.locator("text=/Drain ran|verdicts recorded|examined|No enabled/i"),
  ).toBeVisible({ timeout: 10_000 });
});
