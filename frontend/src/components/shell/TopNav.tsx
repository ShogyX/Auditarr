import { NavLink } from "react-router-dom";

import { useUpdaterStatus } from "@/hooks/useUpdater";
import { cn } from "@/lib/cn";

import { AvatarMenu } from "./AvatarMenu";
import { BrandMark } from "./BrandMark";
import { CORE_NAV } from "./nav";

interface TopNavProps {
  /** Currently unused — TopNav is compact and doesn't render badges. */
  stats?: Partial<Record<"issuesOpen" | "rulesEnabled" | "activeOptimizations", number>>;
}

export function TopNav(_props: TopNavProps = {}) {
  // Stage 14: surface the update-available dot in TopNav layout too —
  // it was only wired to Sidebar in Stage 11.
  const updaterStatus = useUpdaterStatus();
  const updateAvailable = updaterStatus.data?.has_update ?? false;

  return (
    <div
      className={cn(
        "fixed top-0 inset-x-0 z-30 flex items-center gap-3 h-header px-4",
        "bg-surface border-b border-border",
      )}
    >
      <BrandMark size={24} />
      <span className="text-[14px] font-semibold tracking-tight">Auditarr</span>
      <nav className="flex items-center gap-0.5 ml-2">
        {CORE_NAV.map((item) => (
          <NavLink
            key={item.key}
            to={item.path}
            end={item.path === "/"}
            className={({ isActive }) =>
              cn(
                "relative h-8 inline-flex items-center px-3 rounded-[6px] text-[12.5px]",
                "text-text-2 hover:bg-[var(--hover)] transition-colors",
                isActive && "bg-[var(--active)] text-text font-medium",
              )
            }
          >
            {item.label}
            {/* v1.9 UI/UX Sprint 1 (5c): update-available dot moves
                from Help to Changelog. Updates live on Changelog
                since Stage 12; the Help dot was a stale leak. */}
            {item.key === "changelog" && updateAvailable ? (
              <span
                className="ml-1.5 h-1.5 w-1.5 rounded-full bg-sev-info"
                aria-label="Update available"
                title="Update available"
              />
            ) : null}
          </NavLink>
        ))}
      </nav>
      <div className="ml-auto flex items-center gap-2">
        {/* v1.9 UI/UX Sprint 1 (3b): theme/accent/nav + sign-out
            consolidated into one AvatarMenu popover. Removes
            three separate icon buttons from the top-nav action
            rail. */}
        <AvatarMenu variant="compact" align="bottom" />
      </div>
    </div>
  );
}
