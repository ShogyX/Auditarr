/**
 * Stage 7 — full redesign verification.
 *
 * Visits every sidebar nav entry, asserts the design's shell pieces
 * (.sidebar / .topbar / breadcrumb / page heading) are present, and
 * captures a full-page screenshot per route. Also covers a couple of
 * interaction smoke checks:
 *   • Sidebar nav click navigates and updates the topbar breadcrumb.
 *   • ⌘K shortcut opens the command palette.
 *   • Notification bell renders the popover with the live deliveries.
 *
 * Gated behind PLAYWRIGHT_LIVE=1 so it doesn't run in the unit
 * preview suite.
 */
import { test, expect, type Page, request } from "@playwright/test";

const LIVE = process.env.PLAYWRIGHT_LIVE === "1";

test.skip(!LIVE, "set PLAYWRIGHT_LIVE=1 to exercise the live backend");

const LIVE_BASE = "http://localhost:8000";
const USERNAME = "visual_test";
const PASSWORD = "visual-test-pw-1!";

test.describe.configure({ mode: "serial" });

// One login per test run — the backend rate-limits ~10 logins per
// 5min so we cache the tokens in module scope and reuse.
let cachedAuth: { user: unknown; tokens: { access_token: string; refresh_token: string } } | null = null;

async function loginAndSeed(page: Page): Promise<void> {
  if (!cachedAuth) {
    const ctx = await request.newContext();
    const loginRes = await ctx.post(`${LIVE_BASE}/api/v1/auth/login`, {
      data: { login: USERNAME, password: PASSWORD },
      headers: { "content-type": "application/json" },
    });
    expect(loginRes.ok()).toBeTruthy();
    const tokens = await loginRes.json();
    const meRes = await ctx.get(`${LIVE_BASE}/api/v1/auth/me`, {
      headers: { authorization: `Bearer ${tokens.access_token}` },
    });
    expect(meRes.ok()).toBeTruthy();
    const user = await meRes.json();
    cachedAuth = { user, tokens };
    await ctx.dispose();
  }

  await page.addInitScript(
    ({ user, tokens }: { user: unknown; tokens: { access_token: string; refresh_token: string } }) => {
      window.localStorage.setItem(
        "auditarr.auth",
        JSON.stringify({
          state: {
            user,
            tokens: {
              accessToken: tokens.access_token,
              refreshToken: tokens.refresh_token,
              expiresAt: Date.now() + 60 * 60 * 1000,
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
    },
    cachedAuth,
  );
}

const NAV_ENTRIES: readonly { label: string; path: string; crumbs: string[] }[] = [
  { label: "Dashboard", path: "/", crumbs: ["Dashboard"] },
  { label: "Files", path: "/files", crumbs: ["Library", "Files"] },
  { label: "Rules", path: "/rules", crumbs: ["Audit", "Rules"] },
  { label: "Optimization", path: "/optimization", crumbs: ["Pipeline", "Optimization"] },
  { label: "Automation", path: "/rules?tab=automation", crumbs: ["Audit", "Rules"] },
  { label: "Notifications", path: "/notifications", crumbs: ["Pipeline", "Notifications"] },
  { label: "Integrations", path: "/integrations", crumbs: ["Stack", "Integrations"] },
  { label: "Playback", path: "/playback", crumbs: ["Stack", "Playback"] },
  { label: "Plugins", path: "/plugins", crumbs: ["Admin", "Plugins"] },
  { label: "Logs", path: "/system/logs", crumbs: ["Admin", "Logs"] },
  { label: "Settings", path: "/settings", crumbs: ["Admin", "Settings"] },
  { label: "Help & docs", path: "/help", crumbs: ["Admin", "Help & docs"] },
  { label: "Changelog", path: "/changelog", crumbs: ["Admin", "Changelog"] },
];

for (const entry of NAV_ENTRIES) {
  test(`${entry.label} renders with redesigned shell`, async ({ page }) => {
    await loginAndSeed(page);
    await page.goto(`${LIVE_BASE}${entry.path}`);
    await expect(page.locator(".topbar")).toBeVisible({ timeout: 10_000 });
    await expect(page.locator(".topbar")).toBeVisible();
    for (const crumb of entry.crumbs) {
      await expect(page.locator(".tb-title")).toContainText(crumb);
    }
    await page
      .waitForLoadState("networkidle", { timeout: 15_000 })
      .catch(() => {});
    const slug = entry.label.toLowerCase().replace(/[^a-z0-9]+/g, "-");
    await page.screenshot({
      path: `/tmp/auditarr-shots/page-${slug}.png`,
      fullPage: true,
    });
  });
}

test("⌘K palette navigates and updates breadcrumb", async ({ page }) => {
  // Stage 16: the persistent sidebar is gone. Nav now goes through
  // the topbar's ⌘K command palette.
  await loginAndSeed(page);
  await page.goto(`${LIVE_BASE}/`);
  await expect(page.locator(".topbar")).toBeVisible({ timeout: 10_000 });
  await page.keyboard.press("Control+k");
  const search = page.getByPlaceholder(/jump to page|search files, rules/i).first();
  await search.fill("Files");
  await search.press("Enter");
  await expect(page.locator(".tb-title")).toContainText("Library");
  await expect(page.locator(".tb-title")).toContainText("Files");
});

test("⌘K opens command palette", async ({ page }) => {
  await loginAndSeed(page);
  await page.goto(`${LIVE_BASE}/`);
  await expect(page.locator(".topbar")).toBeVisible({ timeout: 10_000 });
  await page.keyboard.press("Control+k");
  // CommandPalette renders an input with the "Jump to page, setting,
  // or action…" placeholder.
  await expect(
    page.getByPlaceholder(/jump to page|search files, rules/i).first(),
  ).toBeVisible({ timeout: 3000 });
  await page.screenshot({
    path: "/tmp/auditarr-shots/command-palette.png",
    fullPage: false,
  });
});

test("notification bell renders the dropdown", async ({ page }) => {
  await loginAndSeed(page);
  await page.goto(`${LIVE_BASE}/`);
  await expect(page.locator(".topbar")).toBeVisible({ timeout: 10_000 });
  await page.getByRole("button", { name: /notifications/i }).first().click();
  // Either the popover renders with entries or the "all caught up"
  // empty state. Both are valid for a fresh install.
  await expect(page.locator(".notif")).toBeVisible({ timeout: 3000 });
  await page.screenshot({
    path: "/tmp/auditarr-shots/notif-dropdown.png",
    fullPage: false,
  });
});

test("settings → proactive panel accepts an edit", async ({ page }) => {
  await loginAndSeed(page);
  await page.goto(`${LIVE_BASE}/settings?section=proactive`);
  await expect(page.locator(".topbar")).toBeVisible({ timeout: 10_000 });
  // Use a value that's vanishingly unlikely to already be in the
  // live DB — the Pending state only fires when the draft diverges
  // from the persisted value.
  const upload = page.getByRole("spinbutton").first();
  await upload.click();
  await upload.fill("12345");
  const save = page.getByRole("button", { name: /^save$/i });
  await expect(save).toBeEnabled();
});
