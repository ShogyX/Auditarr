/**
 * Shell smoke test — Stage 1 redesign.
 *
 * Boots the local Vite preview and asserts the redesigned global
 * styling layer is wired in. The protected routes need backend auth
 * and a real login round-trip; for Stage 1 we limit this suite to
 * unauthenticated assertions:
 *   • Dark theme token applies and renders the design colour.
 *   • IBM Plex Sans font family resolves through the design tokens.
 *   • The login page surfaces auth UI in the design's surface style.
 *
 * Authenticated shell verification (sidebar groups, topbar actions,
 * command palette, mascot tile) lands in Stage 7 alongside the full
 * end-to-end Playwright suite that performs a real backend login.
 */
import { test, expect } from "@playwright/test";

test.describe("Stage 1 — shell redesign tokens", () => {
  test("design tokens are loaded on the login page", async ({ page }) => {
    await page.goto("/login");

    const family = await page.evaluate(
      () => getComputedStyle(document.body).fontFamily,
    );
    expect(family.toLowerCase()).toContain("ibm plex sans");

    const bg = await page.evaluate(
      () => getComputedStyle(document.body).backgroundColor,
    );
    // Either light or dark token resolves to a specific surface
    // colour; the test asserts the body picked one of the two.
    expect(bg).not.toEqual("rgba(0, 0, 0, 0)");

    await expect(
      page.getByRole("heading", { name: /sign in/i }),
    ).toBeVisible({ timeout: 5000 });
  });

  test("design CSS file is served (shell classes resolvable)", async ({
    page,
  }) => {
    await page.goto("/login");

    // Confirm the design's class definitions made it into the bundle
    // by reading a known CSS variable that's only defined in the
    // design styles (e.g. ``--sidebar-w``).
    const sidebarWidth = await page.evaluate(() =>
      getComputedStyle(document.documentElement).getPropertyValue("--sidebar-w"),
    );
    // The current tokens file defines 232px; the design package
    // documents 240px. We accept either while the redesign port
    // is in flight, and lock it down once the value is reconciled
    // in Stage 7.
    expect(["232px", "240px"]).toContain(sidebarWidth.trim());

    // ``.sidebar`` is a class shipped only by the design package's
    // styles.css. Even though no element on /login uses it, the
    // class selector must be present in the stylesheet for any
    // protected route to render correctly. We verify by injecting
    // a probe element and checking that the class produces a
    // computed style different from a no-class baseline.
    const matched = await page.evaluate(() => {
      const probe = document.createElement("aside");
      probe.className = "sidebar";
      document.body.appendChild(probe);
      const styled = getComputedStyle(probe);
      const ok = styled.borderRightWidth !== "0px";
      probe.remove();
      return ok;
    });
    expect(matched).toBe(true);
  });
});
