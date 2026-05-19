import { NavLink } from "react-router-dom";

import { Icon } from "@/components/ui/Icon";
import { useSystemVersion } from "@/hooks/useSystem";
import { useUpdaterStatus } from "@/hooks/useUpdater";
import { cn } from "@/lib/cn";
import { usePluginNavEntries } from "@/plugins/registry";

import { AvatarMenu } from "./AvatarMenu";
import { BrandMark } from "./BrandMark";
import { CORE_NAV, NAV_GROUP_LABELS, type NavGroup } from "./nav";

interface SidebarProps {
  /** Optional badge stat lookup, supplied once stats endpoint exists (Stage 8). */
  stats?: Partial<Record<"issuesOpen" | "rulesEnabled" | "activeOptimizations", number>>;
}

export function Sidebar({ stats }: SidebarProps) {
  const pluginNav = usePluginNavEntries();
  // Stage 11: surface the "update available" indicator next to the
  // Help & updates nav entry. We keep the data fetch in Sidebar (not in
  // CoreNav) because nav.ts is a pure config module and this only fires
  // a single shared query that the help page reuses.
  const updaterStatus = useUpdaterStatus();
  const updateAvailable = updaterStatus.data?.has_update ?? false;

  // Stage 5 audit fix (Issue 11): show the live image-stamped
  // version rather than a hardcoded "v1.0". ``app_version`` is the
  // release version that matches the changelog; ``sdk_version`` is
  // the in-source schema version (only bumps on breaking releases).
  // If the probe hasn't returned yet or fails, we fall back to the
  // original hardcoded string so the chip never disappears mid-paint.
  const systemVersion = useSystemVersion();
  const liveVersion =
    systemVersion.data?.app_version ?? systemVersion.data?.sdk_version;
  const versionLabel = liveVersion
    ? liveVersion.startsWith("v")
      ? liveVersion
      : `v${liveVersion}`
    : "v1.0";

  return (
    <aside
      className={cn(
        "fixed inset-y-0 left-0 z-30 flex flex-col w-sidebar",
        "bg-surface border-r border-border",
      )}
    >
      <div className="flex items-center gap-2 px-4 h-header text-text">
        <BrandMark size={28} />
        <span className="text-[15px] font-semibold tracking-tight">Auditarr</span>
        <span className="ml-auto font-mono text-[10.5px] text-muted">
          {versionLabel}
        </span>
      </div>

      <nav className="flex-1 overflow-y-auto px-2 pb-3 flex flex-col gap-0.5">
        {/* v1.9 UI/UX Sprint 1 (5c): nav items chunk into three
            visual groups (Workspace / Library / System) so 10+
            entries don't read as one long unstructured list.
            Each group header reuses the same style as the
            existing Plugins divider. */}
        {(["workspace", "library", "system"] as NavGroup[]).map((group, idx) => {
          const items = CORE_NAV.filter((i) => (i.group ?? "workspace") === group);
          if (items.length === 0) return null;
          return (
            <div key={group} className="flex flex-col gap-0.5">
              <div
                className={cn(
                  "px-3 pb-1 text-[10.5px] uppercase tracking-[0.08em] text-muted-2 font-semibold",
                  idx === 0 ? "pt-3" : "pt-4",
                )}
              >
                {NAV_GROUP_LABELS[group]}
              </div>
              {items.map((item) => (
                <NavItemLink
                  key={item.key}
                  to={item.path}
                  icon={item.icon}
                  label={item.label}
                  badge={item.badgeKey ? stats?.[item.badgeKey] : undefined}
                  /* v1.9 UI/UX Sprint 1 (5c): update-available dot
                     moves from Help to Changelog. Updates have lived
                     on Changelog since Stage 12; the Help dot was a
                     stale leak. */
                  dot={item.key === "changelog" && updateAvailable}
                  end={item.path === "/"}
                />
              ))}
            </div>
          );
        })}

        {pluginNav.length > 0 && (
          <div className="flex flex-col gap-0.5">
            <div className="px-3 pt-4 pb-1 text-[10.5px] uppercase tracking-[0.08em] text-muted-2 font-semibold">
              Plugins
            </div>
            {pluginNav.map((entry) => (
              <NavItemLink
                key={entry.key}
                to={`/plugins/${entry.key}`}
                icon={entry.icon as never}
                label={entry.label}
                badge={entry.badge?.()}
              />
            ))}
          </div>
        )}
      </nav>

      {/* v1.9 UI/UX Sprint 1 (3b): footer card becomes the AvatarMenu
          trigger. Theme / accent / nav-layout — previously buried in
          Settings → Workspace → Appearance — live in the popover.
          Sign out + Account links live in the same menu so the bottom
          of the sidebar is one focusable surface instead of three. */}
      <div className="px-2 py-2 border-t border-border">
        <AvatarMenu variant="stacked" align="top" />
      </div>
    </aside>
  );
}

function NavItemLink({
  to,
  icon,
  label,
  badge,
  dot,
  end,
}: {
  to: string;
  icon: Parameters<typeof Icon>[0]["name"];
  label: string;
  badge?: number;
  /** Show a small coloured dot in the right margin (e.g. update available). */
  dot?: boolean;
  end?: boolean;
}) {
  return (
    <NavLink
      to={to}
      end={end}
      className={({ isActive }) =>
        cn(
          "flex items-center gap-2.5 px-3 h-8 rounded-[6px] text-[13px]",
          "text-text-2 hover:bg-[var(--hover)] transition-colors",
          isActive && "bg-[var(--active)] text-text font-medium",
        )
      }
    >
      <Icon name={icon} size={16} />
      <span className="flex-1 truncate">{label}</span>
      {dot ? (
        <span
          className="h-2 w-2 rounded-full bg-sev-info"
          aria-label="Update available"
          title="Update available"
        />
      ) : null}
      {typeof badge === "number" ? (
        <span
          className={cn(
            "min-w-[20px] h-[18px] inline-flex items-center justify-center px-1.5",
            "rounded-full text-[10.5px] font-mono font-semibold",
            "bg-surface-sunk text-text-2 border border-border",
          )}
        >
          {badge.toLocaleString()}
        </span>
      ) : null}
    </NavLink>
  );
}
