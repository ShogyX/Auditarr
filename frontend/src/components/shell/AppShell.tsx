import { useEffect, useState } from "react";
import { Outlet, useLocation } from "react-router-dom";

import { useSidebarBadges } from "@/hooks/useDashboard";
import { useScanProgressWs } from "@/hooks/useScanProgress";
import { applyAccent, applyTheme } from "@/lib/accent";
import { useCommandPaletteStore } from "@/stores/commandPaletteStore";
import { useHelpStore } from "@/stores/helpStore";
import { useUiStore } from "@/stores/uiStore";

import { CommandPalette } from "./CommandPalette";
import { HelpDrawer } from "./HelpDrawer";
import { Sidebar } from "./Sidebar";
import { Topbar } from "./Topbar";
import { TopNav } from "./TopNav";

export function AppShell() {
  // Stage 13 (plan §605, §616) — subscribe to the scan WS
  // bus ONCE at shell level so progress survives navigation.
  // Pre-Stage-13 the subscription lived inside ``useScanProgress``
  // which was mounted per-component — navigating away unmounted
  // the badge and reset state. With the subscription up here
  // and state in the central ``scanProgressStore``, the bar
  // stays consistent across all routes.
  useScanProgressWs();

  const nav = useUiStore((s) => s.nav);
  // Stage 20: subscribe to theme + accent so the DOM is always in sync
  // with the store. Without this effect, the persist middleware can
  // rehydrate AFTER bootstrapUi() ran with stale defaults — the store
  // value flips on click but the DOM attribute never gets re-applied
  // because applyTheme only runs inside the action, not on rehydrate.
  const theme = useUiStore((s) => s.theme);
  const accent = useUiStore((s) => s.accent);
  useEffect(() => {
    applyTheme(theme);
    applyAccent(accent, theme);
  }, [theme, accent]);

  const toggleHelp = useHelpStore((s) => s.toggle);
  const badges = useSidebarBadges();

  // Mobile nav drawer (sidebar layout). The rail is ``display:none`` at
  // <=640px; this drawer + the Topbar hamburger restore navigation on
  // touch devices. Close it on any route change so a tapped link
  // doesn't leave the drawer covering the page.
  const location = useLocation();
  const [mobileNavOpen, setMobileNavOpen] = useState(false);
  useEffect(() => {
    setMobileNavOpen(false);
  }, [location.pathname, location.search]);

  // v1.9 UI/UX Sprint 1 (5a): Cmd/Ctrl + K toggles the command
  // palette from anywhere in the app. Coexists with Cmd/Ctrl + /
  // (help drawer) — different surfaces, different shortcuts.
  const paletteOpen = useCommandPaletteStore((s) => s.open);
  const setPaletteOpen = useCommandPaletteStore((s) => s.setOpen);
  const togglePalette = useCommandPaletteStore((s) => s.toggle);

  // Cmd/Ctrl + / opens the contextual help drawer from anywhere in the app.
  // Cmd/Ctrl + K opens the command palette.
  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if ((e.metaKey || e.ctrlKey) && e.key === "/") {
        e.preventDefault();
        toggleHelp();
        return;
      }
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        togglePalette();
      }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [toggleHelp, togglePalette]);


  if (nav === "top") {
    return (
      <div className="min-h-screen bg-bg text-text">
        <TopNav stats={badges.data} />
        {/* Stage 2: .app-main-top encodes the header offset + overflow-x
            in static CSS so the layout is stable on first paint and
            wide content can't push the page into horizontal scroll. */}
        <main className="app-main-top pt-header min-h-screen">
          {/* v1.10 — the global scan progress strip now lives
              inside ``TopNav`` itself (anchored to the bottom edge
              of the navbar). The mount here was dropped to avoid
              duplication. */}
          <Outlet />
        </main>
        <HelpDrawer />
        <CommandPalette
          open={paletteOpen}
          onOpenChange={setPaletteOpen}
        />
      </div>
    );
  }

  // v1.10 redesign — the design package's ``.app`` grid (sidebar
  // column + main column) replaces the prior fixed-position sidebar
  // overlay. The two columns share the same height so the sidebar
  // scrolls independently of page content and never overlaps.
  return (
    <div className="app" data-screen-label="auditarr">
      <Sidebar stats={badges.data} mobileOpen={mobileNavOpen} />
      {mobileNavOpen ? (
        <div
          className="mobile-nav-backdrop"
          onClick={() => setMobileNavOpen(false)}
          aria-hidden="true"
        />
      ) : null}
      <div className="main">
        <Topbar onOpenNav={() => setMobileNavOpen(true)} />
        <div className="content">
          <Outlet />
        </div>
      </div>
      <HelpDrawer />
      <CommandPalette
        open={paletteOpen}
        onOpenChange={setPaletteOpen}
      />
    </div>
  );
}
