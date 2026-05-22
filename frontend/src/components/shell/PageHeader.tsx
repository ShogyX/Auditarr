/**
 * PageHeader — v1.10 redesign.
 *
 * Adopted the design package's title-row pattern: a 24px-h1
 * on the left with an optional subtitle, action cluster on the
 * right, wrapped in a ``.page page-wide`` container so the header
 * sits flush with the body that pages render below it.
 *
 * Pages that already paint their own ``.page page-wide`` wrapper
 * (e.g. the refactored Dashboard, Files, Rules) should NOT mount
 * PageHeader — the Topbar now carries the breadcrumb and the page
 * owns the big title. This component remains for the pages that
 * haven't been hand-refit yet; once every page is migrated it
 * gets retired entirely.
 *
 * The ⌘K palette chip and the per-page help button continue to
 * appear in the right cluster so the discovery affordances the v1.9
 * design surfaced don't regress.
 */
import type { ReactNode } from "react";

import { IconI } from "@/components/ui/IconI";
import { useCommandPaletteStore } from "@/stores/commandPaletteStore";
import { useHelpStore } from "@/stores/helpStore";

interface PageHeaderProps {
  title: ReactNode;
  sub?: ReactNode;
  actions?: ReactNode;
  /** When set, renders a help button in the header that opens this key. */
  helpKey?: string;
  className?: string;
}

export function PageHeader({
  title,
  sub,
  actions,
  helpKey,
  className,
}: PageHeaderProps) {
  const open = useHelpStore((s) => s.open);
  const openPalette = useCommandPaletteStore((s) => s.setOpen);

  return (
    <div
      className={`page page-wide ${className ?? ""}`.trim()}
      style={{ paddingBottom: 0 }}
    >
      <div
        style={{
          display: "flex",
          alignItems: "end",
          justifyContent: "space-between",
          marginBottom: 16,
          gap: 16,
          flexWrap: "wrap",
        }}
      >
        <div style={{ minWidth: 0 }}>
          <h1
            style={{
              margin: 0,
              fontSize: 24,
              fontWeight: 500,
              letterSpacing: "-0.02em",
            }}
          >
            {title}
          </h1>
          {sub ? (
            <div
              className="mute"
              style={{ marginTop: 6, fontSize: 13.5, color: "var(--muted)" }}
            >
              {sub}
            </div>
          ) : null}
        </div>
        <div
          style={{
            display: "flex",
            alignItems: "center",
            gap: 8,
            flexShrink: 0,
            flexWrap: "wrap",
          }}
        >
          {actions}
          <button
            type="button"
            onClick={() => openPalette(true)}
            aria-label="Open command palette"
            title="Command palette (⌘K)"
            className="btn btn-ghost btn-sm"
          >
            <span className="ico">
              <IconI name="search" size={12} />
            </span>
            <span style={{ fontFamily: "var(--font-mono)", fontSize: 11 }}>
              ⌘K
            </span>
          </button>
          {helpKey ? (
            <button
              type="button"
              onClick={() => open(helpKey)}
              aria-label="Help for this screen"
              title="Help (⌘/)"
              className="tb-icon-btn"
              style={{ width: 28, height: 28 }}
            >
              <IconI name="info" size={14} />
            </button>
          ) : null}
        </div>
      </div>
    </div>
  );
}
