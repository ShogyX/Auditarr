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
  // Automation merged into the Rules page as a tab (Stage 10
  // audit). The route still exists and AppRoutes redirects it
  // to ``/rules?tab=automation``; we keep the nav entry so
  // operators reach it via the design's expected grouping.
  { key: "automation", label: "Automation", icon: "audit", path: "/automation", group: "pipeline" },
  { key: "notifications", label: "Notifications", icon: "bell", path: "/notifications", group: "pipeline" },

  // ── Stack ──
  { key: "integrations", label: "Integrations", icon: "plug", path: "/integrations", group: "stack" },
  // Libraries lives inside Settings as a tab (v1.9). The
  // design lifts it to a top-level nav entry; we link via the
  // libraries tab anchor and let SettingsPage's tab-router land
  // the operator there. Same pattern as Playback below.
  { key: "libraries", label: "Libraries", icon: "folder", path: "/settings?tab=libraries", group: "stack" },
  { key: "playback", label: "Playback", icon: "play", path: "/playback", group: "stack" },

  // ── Admin ──
  { key: "plugins", label: "Plugins", icon: "ext", path: "/plugins", group: "admin" },
  { key: "logs", label: "Logs", icon: "code", path: "/system/logs", group: "admin" },
  { key: "settings", label: "Settings", icon: "settings", path: "/settings", group: "admin" },
  { key: "help", label: "Help & docs", icon: "doc", path: "/help", group: "admin" },
  // Changelog stays available but tucked under Admin so the
  // sidebar matches the design's 4-section split.
  { key: "changelog", label: "Changelog", icon: "info", path: "/changelog", group: "admin" },
];
