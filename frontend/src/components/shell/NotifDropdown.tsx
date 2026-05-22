/**
 * NotifDropdown — small popover anchored under the topbar's bell.
 *
 * Listed entries come from the live notifications endpoint via the
 * caller-supplied ``entries`` prop (the parent owns the data fetch so
 * the bell badge and the dropdown stay in sync). Each row links to
 * its source surface (a file detail, an integration card, etc.).
 */
import { useEffect, useRef } from "react";
import { Link } from "react-router-dom";

import { IconI } from "@/components/ui/IconI";

export type NotifSeverity = "ok" | "info" | "warn" | "high" | "error" | "crit";

export interface NotifEntry {
  id: string;
  sev: NotifSeverity;
  title: string;
  body: string;
  time: string;
  href?: string;
}

interface NotifDropdownProps {
  entries: NotifEntry[];
  onClose: () => void;
}

export function NotifDropdown({ entries, onClose }: NotifDropdownProps) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    function handle(event: MouseEvent) {
      if (!ref.current) return;
      if (ref.current.contains(event.target as Node)) return;
      // Don't auto-close on a click on the bell button itself — the
      // parent's toggle handler covers that round-trip.
      const target = event.target as HTMLElement | null;
      if (target?.closest("[aria-label='Notifications']")) return;
      onClose();
    }
    const handle2 = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    // Defer attaching so the click that opened the popover doesn't
    // immediately re-fire close handling.
    const timer = window.setTimeout(() => {
      document.addEventListener("mousedown", handle);
      document.addEventListener("keydown", handle2);
    }, 0);
    return () => {
      window.clearTimeout(timer);
      document.removeEventListener("mousedown", handle);
      document.removeEventListener("keydown", handle2);
    };
  }, [onClose]);

  return (
    <div ref={ref} className="notif" role="dialog" aria-label="Notifications">
      <div className="notif-h">
        <span>Notifications</span>
        <span className="mute mono xs">last 24h</span>
      </div>
      {entries.length === 0 ? (
        <div style={{ padding: "20px 16px", color: "var(--muted)", fontSize: 13 }}>
          You're all caught up.
        </div>
      ) : (
        entries.map((entry) => (
          <NotifRow key={entry.id} entry={entry} onSelect={onClose} />
        ))
      )}
      <div
        style={{
          padding: "10px 14px",
          display: "flex",
          justifyContent: "space-between",
          gap: 8,
        }}
      >
        <Link
          to="/notifications"
          className="btn btn-ghost btn-sm"
          onClick={onClose}
        >
          See all
        </Link>
        <Link
          to="/notifications?tab=channels"
          className="btn btn-ghost btn-sm"
          onClick={onClose}
        >
          Channel settings
        </Link>
      </div>
    </div>
  );
}

function NotifRow({
  entry,
  onSelect,
}: {
  entry: NotifEntry;
  onSelect: () => void;
}) {
  const inner = (
    <>
      <span className={`pill pill-${entry.sev}`}>
        <span className="d" />
      </span>
      <div>
        <div className="t">{entry.title}</div>
        <div className="s">{entry.body}</div>
      </div>
      <span className="time">{entry.time}</span>
    </>
  );
  if (entry.href) {
    return (
      <Link
        to={entry.href}
        className="notif-i"
        onClick={onSelect}
        style={{ textDecoration: "none", color: "inherit" }}
      >
        {inner}
      </Link>
    );
  }
  return <div className="notif-i">{inner}</div>;
}

NotifDropdown.IconI = IconI; // re-export to ensure tree-shake keeps the icon set on this surface
