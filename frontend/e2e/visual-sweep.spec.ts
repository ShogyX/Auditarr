/**
 * Visual sweep — capture screenshots of every page, sub-tab, and
 * settings section. Used as a one-shot QA pass; not run on CI.
 */
import { test, expect, type Page, request } from "@playwright/test";
import * as fs from "node:fs";

const LIVE_BASE = "http://localhost:8000";
const OUT = "/tmp/auditarr-shots/sweep";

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

test.beforeAll(() => {
  fs.mkdirSync(OUT, { recursive: true });
});

// Routes to sweep. Each entry produces one screenshot.
const ROUTES: { name: string; path: string }[] = [
  { name: "01-dashboard", path: "/" },
  { name: "02-files", path: "/files" },
  { name: "03-rules-custom", path: "/rules" },
  { name: "04-rules-builtin", path: "/rules?tab=builtin" },
  { name: "05-rules-templates", path: "/rules?tab=templates" },
  { name: "06-rules-suggestions", path: "/rules?tab=suggestions" },
  { name: "07-rules-automation", path: "/rules?tab=automation" },
  { name: "08-rules-new", path: "/rules/new" },
  { name: "09-optimization", path: "/optimization" },
  { name: "10-notifications", path: "/notifications" },
  { name: "11-integrations", path: "/integrations" },
  { name: "12-libraries", path: "/libraries" },
  { name: "13-playback", path: "/playback" },
  { name: "14-plugins", path: "/plugins" },
  { name: "15-logs", path: "/system/logs" },
  { name: "16-help", path: "/help" },
  { name: "17-account", path: "/account" },
  // Settings sub-tabs
  { name: "20-settings-dashboard", path: "/settings?section=dashboard" },
  { name: "21-settings-proactive", path: "/settings?section=proactive" },
  { name: "22-settings-tags", path: "/settings?section=tags" },
  { name: "23-settings-runtime", path: "/settings?section=runtime" },
  { name: "24-settings-system-info", path: "/settings?section=system-info" },
  { name: "25-settings-housekeeping", path: "/settings?section=housekeeping" },
  { name: "26-settings-updates", path: "/settings?section=updates" },
  { name: "27-settings-account-security", path: "/settings?section=account-security" },
  { name: "28-settings-audit-log", path: "/settings/audit" },
];

test.describe.configure({ mode: "serial" });

for (const route of ROUTES) {
  test(`sweep ${route.name}`, async ({ page }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    await loginAndSeed(page);
    await page.goto(`${LIVE_BASE}${route.path}`);
    await expect(page.locator(".sidebar")).toBeVisible({ timeout: 10_000 });
    await page
      .waitForLoadState("networkidle", { timeout: 10_000 })
      .catch(() => {});
    // Give animations + lazy data a beat to settle.
    await page.waitForTimeout(500);
    await page.screenshot({
      path: `${OUT}/${route.name}.png`,
      fullPage: true,
    });
  });
}

// Tablet pass — a single representative shot per page at 768px so
// we can spot the dashboard / multi-column collapses that the new
// @media (max-width: 1024px) rule should handle.
const TABLET_ROUTES = [
  "/",
  "/files",
  "/integrations",
  "/playback",
  "/settings",
];

for (const path of TABLET_ROUTES) {
  test(`sweep tablet ${path}`, async ({ page }) => {
    await page.setViewportSize({ width: 768, height: 1024 });
    await loginAndSeed(page);
    await page.goto(`${LIVE_BASE}${path}`);
    await expect(page.locator(".sidebar")).toBeVisible({ timeout: 10_000 });
    await page
      .waitForLoadState("networkidle", { timeout: 10_000 })
      .catch(() => {});
    await page.waitForTimeout(500);
    const safeName = path.replace(/\//g, "_").replace(/^_/, "") || "root";
    await page.screenshot({
      path: `${OUT}/tablet-${safeName}.png`,
      fullPage: true,
    });
  });
}
