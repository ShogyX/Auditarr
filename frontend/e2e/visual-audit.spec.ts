/**
 * Visual audit spec — captures additional screenshots beyond
 * redesign-full.spec.ts to inspect specific interactions reported
 * in the v1.10 redesign QA pass.
 */
import { test, expect, type Page, request } from "@playwright/test";

const LIVE = process.env.PLAYWRIGHT_LIVE === "1";

test.skip(!LIVE, "set PLAYWRIGHT_LIVE=1 to exercise the live backend");

const LIVE_BASE = "http://localhost:8000";
const USERNAME = "visual_test";
const PASSWORD = "visual-test-pw-1!";

test.describe.configure({ mode: "serial" });

let cachedAuth: { user: unknown; tokens: { access_token: string; refresh_token: string } } | null = null;

async function loginAndSeed(page: Page, theme: "dark" | "light" = "dark"): Promise<void> {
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
    ({ user, tokens, theme }: { user: unknown; tokens: { access_token: string; refresh_token: string }; theme: string }) => {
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
          state: { theme, accent: "#6052ff", nav: "side" },
          version: 0,
        }),
      );
    },
    { ...cachedAuth!, theme },
  );
}

const LIGHT_ROUTES: readonly { label: string; path: string }[] = [
  { label: "dashboard", path: "/" },
  { label: "files", path: "/files" },
  { label: "rules", path: "/rules" },
  { label: "settings", path: "/settings" },
];

for (const r of LIGHT_ROUTES) {
  test(`light theme — ${r.label}`, async ({ page }) => {
    await loginAndSeed(page, "light");
    await page.goto(`${LIVE_BASE}${r.path}`);
    await expect(page.locator(".sidebar")).toBeVisible({ timeout: 10_000 });
    await page.waitForLoadState("networkidle", { timeout: 15_000 }).catch(() => {});
    await page.screenshot({
      path: `/tmp/auditarr-shots/light-${r.label}.png`,
      fullPage: true,
    });
  });
}

test("narrow viewport (768x900) — sidebar/dashboard responsive", async ({ page }) => {
  await loginAndSeed(page, "dark");
  await page.setViewportSize({ width: 768, height: 900 });
  await page.goto(`${LIVE_BASE}/`);
  await expect(page.locator(".sidebar")).toBeVisible({ timeout: 10_000 });
  await page.waitForLoadState("networkidle", { timeout: 15_000 }).catch(() => {});
  await page.screenshot({
    path: "/tmp/auditarr-shots/narrow-dashboard.png",
    fullPage: true,
  });
});

test("narrow viewport (768x900) — files page", async ({ page }) => {
  await loginAndSeed(page, "dark");
  await page.setViewportSize({ width: 768, height: 900 });
  await page.goto(`${LIVE_BASE}/files`);
  await expect(page.locator(".sidebar")).toBeVisible({ timeout: 10_000 });
  await page.waitForLoadState("networkidle", { timeout: 15_000 }).catch(() => {});
  await page.screenshot({
    path: "/tmp/auditarr-shots/narrow-files.png",
    fullPage: true,
  });
});

test("narrow viewport (768x900) — rules page", async ({ page }) => {
  await loginAndSeed(page, "dark");
  await page.setViewportSize({ width: 768, height: 900 });
  await page.goto(`${LIVE_BASE}/rules`);
  await expect(page.locator(".sidebar")).toBeVisible({ timeout: 10_000 });
  await page.waitForLoadState("networkidle", { timeout: 15_000 }).catch(() => {});
  await page.screenshot({
    path: "/tmp/auditarr-shots/narrow-rules.png",
    fullPage: true,
  });
});

test("files page row drawer opens", async ({ page }) => {
  await loginAndSeed(page);
  await page.goto(`${LIVE_BASE}/files`);
  await expect(page.locator(".sidebar")).toBeVisible({ timeout: 10_000 });
  await page.waitForLoadState("networkidle", { timeout: 15_000 }).catch(() => {});
  // click the first file row
  const row = page.locator("tbody tr").first();
  await row.click({ timeout: 5000 }).catch(() => {});
  await page.waitForTimeout(700);
  await page.screenshot({
    path: "/tmp/auditarr-shots/files-row-drawer.png",
    fullPage: false,
  });
});

test("rules: New rule editor opens", async ({ page }) => {
  await loginAndSeed(page);
  await page.goto(`${LIVE_BASE}/rules`);
  await expect(page.locator(".sidebar")).toBeVisible({ timeout: 10_000 });
  await page.waitForLoadState("networkidle", { timeout: 15_000 }).catch(() => {});
  await page.getByRole("button", { name: /new rule/i }).first().click({ timeout: 5000 }).catch(() => {});
  await page.waitForTimeout(700);
  await page.screenshot({
    path: "/tmp/auditarr-shots/rules-new-rule.png",
    fullPage: false,
  });
});

test("optimization: New profile dialog opens", async ({ page }) => {
  await loginAndSeed(page);
  await page.goto(`${LIVE_BASE}/optimization`);
  await expect(page.locator(".sidebar")).toBeVisible({ timeout: 10_000 });
  await page.waitForLoadState("networkidle", { timeout: 15_000 }).catch(() => {});
  await page.getByRole("button", { name: /new profile/i }).first().click({ timeout: 5000 }).catch(() => {});
  await page.waitForTimeout(700);
  await page.screenshot({
    path: "/tmp/auditarr-shots/optimization-new-profile.png",
    fullPage: false,
  });
});

test("notifications: New channel (Add) opens", async ({ page }) => {
  await loginAndSeed(page);
  await page.goto(`${LIVE_BASE}/notifications`);
  await expect(page.locator(".sidebar")).toBeVisible({ timeout: 10_000 });
  await page.waitForLoadState("networkidle", { timeout: 15_000 }).catch(() => {});
  // The Add button approach
  await page.getByRole("button", { name: /^add$/i }).first().click({ timeout: 5000 }).catch(() => {});
  await page.waitForTimeout(700);
  await page.screenshot({
    path: "/tmp/auditarr-shots/notif-add-channel.png",
    fullPage: false,
  });
});

test("settings: libraries add library dialog opens", async ({ page }) => {
  await loginAndSeed(page);
  await page.goto(`${LIVE_BASE}/settings?section=libraries`);
  await expect(page.locator(".sidebar")).toBeVisible({ timeout: 10_000 });
  await page.waitForLoadState("networkidle", { timeout: 15_000 }).catch(() => {});
  await page.getByRole("button", { name: /add library/i }).first().click({ timeout: 5000 }).catch(() => {});
  await page.waitForTimeout(700);
  await page.screenshot({
    path: "/tmp/auditarr-shots/settings-add-library.png",
    fullPage: false,
  });
});

test("command palette filters on 'files'", async ({ page }) => {
  await loginAndSeed(page);
  await page.goto(`${LIVE_BASE}/`);
  await expect(page.locator(".sidebar")).toBeVisible({ timeout: 10_000 });
  await page.keyboard.press("Control+k");
  await page.waitForTimeout(400);
  await page.keyboard.type("files");
  await page.waitForTimeout(500);
  await page.screenshot({
    path: "/tmp/auditarr-shots/cmd-palette-files.png",
    fullPage: false,
  });
});

test("dashboard hero: click Queue optimization", async ({ page }) => {
  await loginAndSeed(page);
  await page.goto(`${LIVE_BASE}/`);
  await expect(page.locator(".sidebar")).toBeVisible({ timeout: 10_000 });
  await page.waitForLoadState("networkidle", { timeout: 15_000 }).catch(() => {});
  // Capture initial state, then click
  const queueBtn = page.getByRole("button", { name: /queue .* optimization/i }).first();
  await queueBtn.click({ timeout: 5000 }).catch(() => {});
  await page.waitForTimeout(900);
  await page.screenshot({
    path: "/tmp/auditarr-shots/dashboard-queue-clicked.png",
    fullPage: false,
  });
});

test("settings — appearance light toggle screenshot", async ({ page }) => {
  await loginAndSeed(page, "light");
  await page.goto(`${LIVE_BASE}/settings?section=runtime`);
  await expect(page.locator(".sidebar")).toBeVisible({ timeout: 10_000 });
  await page.waitForLoadState("networkidle", { timeout: 15_000 }).catch(() => {});
  await page.screenshot({
    path: "/tmp/auditarr-shots/light-settings-runtime.png",
    fullPage: true,
  });
});

test("logs page wide content", async ({ page }) => {
  await loginAndSeed(page);
  await page.goto(`${LIVE_BASE}/system/logs`);
  await expect(page.locator(".sidebar")).toBeVisible({ timeout: 10_000 });
  await page.waitForLoadState("networkidle", { timeout: 15_000 }).catch(() => {});
  await page.screenshot({
    path: "/tmp/auditarr-shots/logs-fullpage.png",
    fullPage: true,
  });
});

test("plugins page wide content", async ({ page }) => {
  await loginAndSeed(page);
  await page.goto(`${LIVE_BASE}/plugins`);
  await expect(page.locator(".sidebar")).toBeVisible({ timeout: 10_000 });
  await page.waitForLoadState("networkidle", { timeout: 15_000 }).catch(() => {});
  await page.screenshot({
    path: "/tmp/auditarr-shots/plugins-fullpage.png",
    fullPage: true,
  });
});

test("changelog fullpage", async ({ page }) => {
  await loginAndSeed(page);
  await page.goto(`${LIVE_BASE}/changelog`);
  await expect(page.locator(".sidebar")).toBeVisible({ timeout: 10_000 });
  await page.waitForLoadState("networkidle", { timeout: 15_000 }).catch(() => {});
  await page.screenshot({
    path: "/tmp/auditarr-shots/changelog-fullpage.png",
    fullPage: true,
  });
});
