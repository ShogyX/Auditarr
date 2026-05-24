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

import { AvatarMenu } from "@/components/shell/AvatarMenu";
import { Mascot } from "@/components/shell/Mascot";
import { IconI, type IconName as IconIName } from "@/components/ui/IconI";
import { useSystemVersion } from "@/hooks/useSystem";
import { useUpdaterStatus } from "@/hooks/useUpdater";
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
  // Selecting the action (``setOpen``) rather than the ``open`` flag —
  // we want the function the button invokes, not the boolean state.
  const openCommandPalette = useCommandPaletteStore((state) => state.setOpen);
  const systemVersion = useSystemVersion();
  // Sweep follow-up — pull the updater status so the Settings nav
  // entry can show the "new commit available" dot the SidebarLink
  // already supports via its ``dot`` prop. The hook polls every
  // 30 s so the rail picks up new commits without a reload.
  const updaterStatus = useUpdaterStatus();
  const hasUpdate = updaterStatus.data?.has_update === true;
  const liveVersion =
    systemVersion.data?.app_version ?? systemVersion.data?.sdk_version;
  // Sweep follow-up — render ``v1.9.0 (a1b2c3d)`` so the sidebar
  // identity matches the Updates panel's CardHead subtitle. The
  // short SHA disambiguates two boots from the same release tag
  // (e.g. ``0.0.0-dev`` rebuilt twice in a row).
  const commitShort = systemVersion.data?.app_commit_sha
    ? systemVersion.data.app_commit_sha.slice(0, 7)
    : null;
  // While the version probe is in flight, render an em-dash so the
  // chip never reads a fake version Auditarr never shipped (the
  // old "v2.1.0" hardcoded fallback was misleading on slow boots).
  const baseVersion = liveVersion
    ? liveVersion.startsWith("v")
      ? liveVersion
      : `v${liveVersion}`
    : "—";
  const versionLabel =
    commitShort && liveVersion
      ? `${baseVersion} (${commitShort})`
      : baseVersion;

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
                  // Sweep follow-up — Updates lives under
                  // /settings?section=updates, so the Settings rail
                  // entry carries the "new commit available" dot.
                  dot={hasUpdate && item.key === "settings"}
                  end={item.path === "/"}
                />
              ))}
            </SidebarSection>
          );
        })}
      </nav>

      <div className="sb-foot">
        {/* AvatarMenu hosts theme/accent/density/nav-layout/Account/
            Sign-out. Without it mounted here those preferences are
            only reachable via ⌘K → palette which operators don't
            necessarily discover. The "stacked" variant matches the
            sidebar's footer rhythm; the ⌘K hint pill remains the
            second-row affordance. */}
        <AvatarMenu variant="stacked" align="top" />
        <button
          type="button"
          className="sb-foot-cmd"
          onClick={() => openCommandPalette(true)}
          aria-label="Open command palette"
          title="Command palette (⌘K)"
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
  // ``NavLink``'s default active match ignores the search string, so
  // ``/settings?tab=libraries`` matches the same pathname as
  // ``/settings`` and we'd light up both rail entries at once. The
  // fix: when the ``to`` carries a query, only treat the entry as
  // active when the live URL carries the exact same query.
  const parts = to.split("?");
  const path = parts[0] ?? to;
  const query = parts[1] ?? "";
  const requiresQuery = Boolean(query);
  return (
    <NavLink
      to={to}
      end={end}
      className={({ isActive }) =>
        isActive && requiresQuery
          ? // Defer the check to the inner render below; mark this
            // class as "candidate-active" only when the pathname
            // matches. The actual ``aria-current`` is set inside.
            "candidate-active"
          : ""
      }
    >
      {({ isActive }) => {
        let effectiveActive = isActive;
        if (requiresQuery && typeof window !== "undefined") {
          const params = new URLSearchParams(window.location.search);
          const expected = new URLSearchParams(query ?? "");
          let matched = window.location.pathname.startsWith(path);
          for (const [k, v] of expected.entries()) {
            if (params.get(k) !== v) {
              matched = false;
              break;
            }
          }
          effectiveActive = matched;
        } else if (isActive && typeof window !== "undefined") {
          // Plain-path entries (no query): de-activate when the URL
          // is the path-param-deeper match of a sibling rail entry
          // that owns the active query. E.g. the bare ``/settings``
          // entry should NOT light up while the URL is
          // ``/settings?tab=libraries`` — that's the Libraries rail
          // entry's territory.
          const search = window.location.search;
          if (path === "/settings" && /[?&]tab=libraries\b/.test(search)) {
            effectiveActive = false;
          }
        }
        return (
          <span
            className="sb-link"
            aria-current={effectiveActive ? "page" : undefined}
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
            ) : typeof count === "number" && count > 0 ? (
              // Hide zero-count badges — they're visual noise
              // (visual-audit finding #22).
              <span className={cn("count", countSev)}>
                {count.toLocaleString()}
              </span>
            ) : null}
          </span>
        );
      }}
    </NavLink>
  );
}
