import { NavLink } from "react-router-dom";

import { ScanProgressBar } from "@/components/ui/ScanProgressBar";
import { cn } from "@/lib/cn";

import { AvatarMenu } from "./AvatarMenu";
import { BrandMark } from "./BrandMark";
import { CORE_NAV } from "./nav";

interface TopNavProps {
  /** Currently unused — TopNav is compact and doesn't render badges. */
  stats?: Partial<Record<"issuesOpen" | "rulesEnabled" | "activeOptimizations", number>>;
}

export function TopNav(_props: TopNavProps = {}) {
  return (
    <div
      className={cn(
        "fixed top-0 inset-x-0 z-30 flex flex-col",
        "bg-surface border-b border-border",
      )}
    >
      <div className="flex items-center gap-3 h-header px-4">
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
      {/* Always-on scan progress strip pinned to the bottom edge of
          the navbar so the operator sees scan state regardless of
          which page they're on. */}
      <div className="tb-scan">
        <ScanProgressBar hideWhenIdle={false} />
      </div>
    </div>
  );
}
