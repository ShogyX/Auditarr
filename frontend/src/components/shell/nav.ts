import type { IconName } from "@/components/ui/Icon";

/**
 * v1.9 UI/UX Sprint 1 (5c): groups let the sidebar chunk 10+ entries
 * into 3 visual buckets without changing the underlying nav. Top-nav
 * layout ignores groups (a horizontal strip with mid-line dividers
 * would compete with the brand + actions; flat is better there).
 */
export type NavGroup = "workspace" | "library" | "system";

export interface CoreNavItem {
  key: string;
  label: string;
  icon: IconName;
  path: string;
  /** Stat key to read from a future stats endpoint. */
  badgeKey?: "issuesOpen" | "rulesEnabled" | "activeOptimizations";
  /** Sidebar grouping. Omitted = default "workspace". */
  group?: NavGroup;
}

export const NAV_GROUP_LABELS: Record<NavGroup, string> = {
  workspace: "Workspace",
  library: "Library",
  system: "System",
};

export const CORE_NAV: readonly CoreNavItem[] = [
  { key: "dashboard", label: "Dashboard", icon: "dashboard", path: "/", group: "workspace" },
  { key: "files", label: "Files", icon: "files", path: "/files", badgeKey: "issuesOpen", group: "workspace" },
  { key: "rules", label: "Rules", icon: "rules", path: "/rules", badgeKey: "rulesEnabled", group: "workspace" },
  // Stage 10 audit fix (Issue 15): Automation merged into the
  // Rules page as a tab. Its previous nav entry is gone; the
  // ``/automation`` route still works (AppRoutes redirects it to
  // ``/rules?tab=automation``) so bookmarks and prior deep-links
  // continue to land in the right place.
  {
    key: "optimization",
    label: "Optimization",
    icon: "optimize",
    path: "/optimization",
    badgeKey: "activeOptimizations",
    group: "workspace",
  },
  { key: "integrations", label: "Integrations", icon: "integrations", path: "/integrations", group: "library" },
  { key: "notifications", label: "Notifications", icon: "notifications", path: "/notifications", group: "library" },
  { key: "plugins", label: "Plugins", icon: "folder", path: "/plugins", group: "library" },
  // v1.9 audit fix (OP-12): expose the Logs page so admins can
  // find it. Stage 8.1 added the page but no nav entry surfaced
  // it. Admin-only at the API layer; non-admins still see the
  // entry but the page itself renders a 403 message.
  { key: "logs", label: "Logs", icon: "server", path: "/system/logs", group: "system" },
  { key: "settings", label: "Settings", icon: "settings", path: "/settings", group: "system" },
  // v1.9 UI/UX Sprint 1 (5c): "update available" dot moves from
  // Help to Changelog. Updates haven't lived on the Help page
  // since Stage 12 (Issue 17) — the dot was leaking and made
  // operators click Help expecting an updater.
  { key: "help", label: "Help", icon: "help", path: "/help", group: "system" },
  // Stage 12 audit fix (Issue 17): Changelog is now its own nav
  // entry. The Help page hosts documentation only; the Changelog
  // page hosts version-history content + the updater panel. The
  // ``clock`` icon reuses what previously labeled Automation
  // (removed in Stage 10) — a clock reads naturally as "what
  // happened over time".
  { key: "changelog", label: "Changelog", icon: "clock", path: "/changelog", group: "system" },
];
