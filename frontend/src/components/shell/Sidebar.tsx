/**
 * Sidebar — v1.10 redesign.
 *
 * Switches to the design package's ``.sidebar / .sb-*`` markup so the
 * left rail visually matches the design tokens (mascot tile, mono
 * version sub-line, section labels, severity-coloured count badges,
 * left-edge accent rail on the active item, footer avatar + ⌘K hint).
 *
 * Routes are unchanged. The internal NavLink component bridges the
 * design's plain ``<button class="sb-link" aria-current="page">``
 * shape to React Router's active-route detection — we keep the
 * existing semantics (deep-link, browser history) but render the
 * classes the design's CSS targets.
 */
import type { ReactNode } from "react";
import { NavLink } from "react-router-dom";

import { Mascot } from "@/components/shell/Mascot";
import { IconI, type IconName as IconIName } from "@/components/ui/IconI";
import { useSystemVersion } from "@/hooks/useSystem";
import { useUpdaterStatus } from "@/hooks/useUpdater";
import { useAuthStore } from "@/stores/authStore";
import { useCommandPaletteStore } from "@/stores/commandPaletteStore";
import { cn } from "@/lib/cn";

import { CORE_NAV, NAV_GROUP_LABELS, NAV_GROUP_ORDER } from "./nav";

interface SidebarProps {
  /** Optional badge stat lookup, supplied once stats endpoint exists (Stage 8). */
  stats?: Partial<
    Record<"issuesOpen" | "rulesEnabled" | "activeOptimizations", number>
  >;
}

function severityForBadge(value: number, kind?: "warn" | "high"): string {
  // Design uses ``count.sev-warn`` / ``count.sev-high`` etc. We don't
  // surface specific severity per nav item yet — default badges render
  // as neutral counts; the design's coloured pill is reserved for
  // explicit warnings (e.g. integration health degraded).
  if (kind) return `sev-${kind}`;
  if (value >= 10) return "sev-warn";
  return "";
}

export function Sidebar({ stats }: SidebarProps) {
  const user = useAuthStore((state) => state.user);
  // Selecting the action (``setOpen``) rather than the ``open`` flag —
  // we want the function the button invokes, not the boolean state.
  const openCommandPalette = useCommandPaletteStore((state) => state.setOpen);
  const updaterStatus = useUpdaterStatus();
  const updateAvailable = updaterStatus.data?.has_update ?? false;
  const systemVersion = useSystemVersion();
  const liveVersion =
    systemVersion.data?.app_version ?? systemVersion.data?.sdk_version;
  const versionLabel = liveVersion
    ? liveVersion.startsWith("v")
      ? liveVersion
      : `v${liveVersion}`
    : "v2.1.0";

  const initials = (user?.email ?? user?.username ?? "??")
    .slice(0, 2)
    .toUpperCase();
  const username = user?.username ?? user?.email ?? "operator";
  const roleLabel = user?.role ?? "user";

  return (
    <aside className="sidebar">
      <div className="sb-brand">
        <Mascot size={32} />
        <div>
          <div className="sb-brand-name">Auditarr</div>
          <div className="sb-brand-sub">{versionLabel} · home-lab</div>
        </div>
      </div>

      <nav style={{ overflow: "auto", flex: 1, padding: "6px 0 12px 0" }}>
        {NAV_GROUP_ORDER.map((group) => {
          const items = CORE_NAV.filter((entry) => entry.group === group);
          if (items.length === 0) return null;
          return (
            <SidebarSection key={group} label={NAV_GROUP_LABELS[group]}>
              {items.map((item) => (
                <SidebarLink
                  key={item.key}
                  to={item.path}
                  icon={item.icon}
                  label={item.label}
                  count={item.badgeKey ? stats?.[item.badgeKey] : undefined}
                  countSev={severityForBadge(
                    item.badgeKey ? (stats?.[item.badgeKey] ?? 0) : 0,
                  )}
                  dot={item.key === "changelog" && updateAvailable}
                  end={item.path === "/"}
                />
              ))}
            </SidebarSection>
          );
        })}
      </nav>

      <div className="sb-foot">
        <div className="sb-avatar">{initials}</div>
        <div className="sb-foot-user">
          <b>{username}</b>
          <span>{roleLabel}</span>
        </div>
        <button
          type="button"
          className="sb-foot-cmd"
          onClick={() => openCommandPalette(true)}
          aria-label="Open command palette"
        >
          ⌘K
        </button>
      </div>
    </aside>
  );
}

function SidebarSection({
  label,
  children,
}: {
  label: string;
  children: ReactNode;
}) {
  return (
    <div className="sb-section">
      <div className="sb-section-label">{label}</div>
      <div className="sb-nav">{children}</div>
    </div>
  );
}

function SidebarLink({
  to,
  icon,
  label,
  count,
  countSev,
  dot,
  end,
}: {
  to: string;
  icon: IconIName;
  label: string;
  count?: number;
  countSev?: string;
  dot?: boolean;
  end?: boolean;
}) {
  return (
    <NavLink to={to} end={end}>
      {({ isActive }) => (
        <span
          className="sb-link"
          aria-current={isActive ? "page" : undefined}
          // The NavLink wrapper handles routing; the inner <span>
          // carries the design's ``aria-current="page"`` so the
          // CSS selector ``.sb-link[aria-current="page"]`` hits.
        >
          <span className="ico">
            <IconI name={icon} />
          </span>
          {label}
          {dot ? (
            <span
              className={cn("count", "sev-info")}
              aria-label="Update available"
              title="Update available"
              style={{
                width: 8,
                height: 8,
                padding: 0,
                borderRadius: "50%",
                background: "var(--sev-info)",
              }}
            />
          ) : typeof count === "number" ? (
            <span className={cn("count", countSev)}>{count.toLocaleString()}</span>
          ) : null}
        </span>
      )}
    </NavLink>
  );
}
