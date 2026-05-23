import type { IconName as IconIName } from "@/components/ui/IconI";

/**
 * v1.10 frontend redesign — sidebar nav matches the design's
 * four-group layout (Audit / Pipeline / Stack / Admin).
 *
 * Routes themselves are unchanged from the v1.9 layout; only the
 * groupings + icon glyphs are updated to match the design package.
 * The ``key`` field is what page-level breadcrumbs and the command
 * palette consume — keep these stable across redesigns so deep-links
 * and stored prefs (column widths, filter state) survive.
 */
export type NavGroup = "audit" | "pipeline" | "stack" | "admin";

export interface CoreNavItem {
  key: string;
  label: string;
  icon: IconIName;
  path: string;
  /** Stat key to read from a future stats endpoint. */
  badgeKey?: "issuesOpen" | "rulesEnabled" | "activeOptimizations";
  group: NavGroup;
}

export const NAV_GROUP_LABELS: Record<NavGroup, string> = {
  audit: "Audit",
  pipeline: "Pipeline",
  stack: "Stack",
  admin: "Admin",
};

export const NAV_GROUP_ORDER: readonly NavGroup[] = [
  "audit",
  "pipeline",
  "stack",
  "admin",
];

export const CORE_NAV: readonly CoreNavItem[] = [
  // ── Audit ──
  { key: "dashboard", label: "Dashboard", icon: "gauge", path: "/", group: "audit" },
  { key: "files", label: "Files", icon: "folder", path: "/files", badgeKey: "issuesOpen", group: "audit" },
  { key: "rules", label: "Rules", icon: "ruler", path: "/rules", badgeKey: "rulesEnabled", group: "audit" },

  // ── Pipeline ──
  {
    key: "optimization",
    label: "Optimization",
    icon: "spark",
    path: "/optimization",
    badgeKey: "activeOptimizations",
    group: "pipeline",
  },
  // Stage 34 — Automation no longer has its own sidebar entry.
  // The standalone /automation route still redirects to
  // /rules?tab=automation so existing bookmarks keep working,
  // but operators discover automation from inside Rules now.
  { key: "notifications", label: "Notifications", icon: "bell", path: "/notifications", group: "pipeline" },

  // ── Stack ──
  { key: "integrations", label: "Integrations", icon: "plug", path: "/integrations", group: "stack" },
  // Stage 18 — Libraries got promoted to its own /libraries route
  // (table + storage-by-library chart), matching the new design.
  // The Settings → Libraries sub-tab still works for deep links.
  { key: "libraries", label: "Libraries", icon: "folder", path: "/libraries", group: "stack" },
  { key: "playback", label: "Playback", icon: "play", path: "/playback", group: "stack" },

  // ── Admin ──
  { key: "plugins", label: "Plugins", icon: "ext", path: "/plugins", group: "admin" },
  { key: "logs", label: "Logs", icon: "code", path: "/system/logs", group: "admin" },
  { key: "settings", label: "Settings", icon: "settings", path: "/settings", group: "admin" },
  { key: "help", label: "Help & docs", icon: "doc", path: "/help", group: "admin" },
  // Stage 27 — Changelog page removed. Updater moved to
  // /settings?section=updates; CHANGELOG.md surfaces as a doc
  // inside /help.
];
