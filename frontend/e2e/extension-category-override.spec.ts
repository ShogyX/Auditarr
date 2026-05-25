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

test("operator can add a new extension to the Subtitles category", async ({ page }) => {
  await page.setViewportSize({ width: 1600, height: 1400 });
  const token = await login(page);

  // Pre-clean: drop any existing .ttml rule from previous runs so the
  // add form doesn't 409 on a duplicate extension.
  const existing = await page.request.get(
    `${LIVE_BASE}/api/v1/system/extension-rules`,
    { headers: { authorization: `Bearer ${token}` } },
  );
  const rules = await existing.json();
  for (const r of rules) {
    if (r.extension === "ttml" || r.extension === "lrc") {
      await page.request.delete(
        `${LIVE_BASE}/api/v1/system/extension-rules/${r.id}`,
        { headers: { authorization: `Bearer ${token}` } },
      );
    }
  }

  await page.goto(`${LIVE_BASE}/libraries`);
  await page.waitForLoadState("networkidle", { timeout: 10_000 }).catch(() => {});
  await expect(page.getByText("Extension filter")).toBeVisible({ timeout: 10_000 });

  // Type a new subtitle extension into the Subtitles add-form
  const subtitleAdd = page.locator("[data-testid=ext-add-subtitle]");
  await expect(subtitleAdd).toBeVisible();
  await subtitleAdd.locator("input").fill(".ttml");
  await subtitleAdd.locator("button[type=submit]").click();

  // Wait for the new chip to land in the subtitle group
  const subtitleGroup = page.locator("[data-testid=ext-group-subtitle]");
  await expect(subtitleGroup.locator(".ext-chip", { hasText: ".ttml" })).toBeVisible({
    timeout: 10_000,
  });

  // The customised-dot indicator should be present (it's a user-added rule)
  const chip = subtitleGroup.locator(".ext-chip", { hasText: ".ttml" });
  await expect(chip).toHaveAttribute("data-customised", "true");

  await page.screenshot({
    path: "/tmp/ext-add-subtitle.png",
    clip: { x: 220, y: 100, width: 1100, height: 800 },
  });

  // Cleanup so reruns are deterministic
  const after = await page.request.get(
    `${LIVE_BASE}/api/v1/system/extension-rules`,
    { headers: { authorization: `Bearer ${token}` } },
  );
  const all = await after.json();
  for (const r of all) {
    if (r.extension === "ttml") {
      await page.request.delete(
        `${LIVE_BASE}/api/v1/system/extension-rules/${r.id}`,
        { headers: { authorization: `Bearer ${token}` } },
      );
    }
  }
});

test("classifier endpoint returns all six categories with effective_category", async ({ page }) => {
  const token = await login(page);
  const res = await page.request.get(
    `${LIVE_BASE}/api/v1/system/extension-rules/classifier`,
    { headers: { authorization: `Bearer ${token}` } },
  );
  expect(res.status()).toBe(200);
  const body = await res.json();
  const cats = body.groups.map((g: { category: string }) => g.category);
  expect(cats).toEqual([
    "media",
    "subtitle",
    "image",
    "metadata",
    "junk",
    "unknown",
  ]);
  // Every row carries an effective_category, even when no user
  // override is set — confirms the backend payload shape the
  // frontend depends on.
  for (const group of body.groups) {
    for (const row of group.extensions) {
      expect(row.effective_category).toBeTruthy();
      expect(typeof row.effective_probed).toBe("boolean");
    }
  }
});
