/**
 * Topbar — v1.10 redesign.
 *
 * Slim horizontal strip across the top of the main column. Hosts:
 *   • Breadcrumbs derived from the current route (Library / Files).
 *   • Centre-right command palette trigger that opens the ⌘K modal.
 *   • Right-side action cluster: Run scan, notifications, settings.
 *
 * The visual contract is owned by the design package's ``.topbar``
 * + ``.tb-*`` CSS classes (see ``src/styles/design/shell.css``).
 */
import { useMemo } from "react";
import { useLocation, useNavigate } from "react-router-dom";

import { AvatarMenu } from "@/components/shell/AvatarMenu";
import { IconI } from "@/components/ui/IconI";
import { useTriggerScanAll } from "@/hooks/useMedia";
import { toast } from "@/lib/toast";
import { useAuthStore } from "@/stores/authStore";
import { useCommandPaletteStore } from "@/stores/commandPaletteStore";
import { useHelpStore } from "@/stores/helpStore";
import { useScanProgressStore } from "@/stores/scanProgressStore";

import { NotifDropdown } from "./NotifDropdown";
import { useNotifDropdown } from "./useNotifDropdown";

/** Per-route breadcrumbs. Each entry is the label + the target the
 *  ancestor jumps to when clicked. The final crumb is non-clickable
 *  (it's the current page). */
const ROUTE_CRUMBS: Record<string, { label: string; to?: string }[]> = {
  "/": [{ label: "Dashboard" }],
  "/files": [{ label: "Library" }, { label: "Files" }],
  "/rules": [{ label: "Audit" }, { label: "Rules" }],
  "/rules/new": [{ label: "Audit" }, { label: "Rules", to: "/rules" }, { label: "New" }],
  "/optimization": [{ label: "Pipeline" }, { label: "Optimization" }],
  "/automation": [{ label: "Pipeline" }, { label: "Automation" }],
  "/notifications": [{ label: "Pipeline" }, { label: "Notifications" }],
  "/integrations": [{ label: "Stack" }, { label: "Integrations" }],
  "/playback": [{ label: "Stack" }, { label: "Playback" }],
  "/plugins": [{ label: "Admin" }, { label: "Plugins" }],
  "/settings": [{ label: "Admin" }, { label: "Settings" }],
  "/settings/audit": [{ label: "Admin" }, { label: "Settings", to: "/settings" }, { label: "Audit log" }],
  "/system/logs": [{ label: "Admin" }, { label: "Logs" }],
  "/help": [{ label: "Admin" }, { label: "Help & docs" }],
  "/changelog": [{ label: "Admin" }, { label: "Changelog" }],
  "/account": [{ label: "Admin" }, { label: "Account" }],
};

function resolveCrumbs(pathname: string): { label: string; to?: string }[] {
  if (ROUTE_CRUMBS[pathname]) return ROUTE_CRUMBS[pathname];
  // Walk progressively shorter prefixes so /rules/:ruleId/edit still
  // lands on something sensible (the /rules/new entry above covers
  // the create flow; this fallback handles the edit slug).
  for (const candidate of Object.keys(ROUTE_CRUMBS).sort(
    (a, b) => b.length - a.length,
  )) {
    if (pathname.startsWith(candidate + "/")) {
      const crumbs = ROUTE_CRUMBS[candidate];
      if (crumbs) return crumbs;
    }
  }
  return [{ label: pathname }];
}

export function Topbar() {
  const location = useLocation();
  const navigate = useNavigate();
  const crumbs = useMemo(() => resolveCrumbs(location.pathname), [location.pathname]);

  const openCommandPalette = useCommandPaletteStore((state) => state.setOpen);
  const openHelp = useHelpStore((state) => state.open);
  const user = useAuthStore((state) => state.user);
  const isAdmin = user?.role === "admin";
  const triggerScanAll = useTriggerScanAll();
  // Subscribe to individual fields rather than constructing a new object
  // inside the selector — Zustand's default ``Object.is`` equality
  // would otherwise see a fresh reference on every store mutation and
  // re-render us in a loop (React error #185).
  const scanRunId = useScanProgressStore((state) => state.runId);
  const scanning = scanRunId !== null;

  const notif = useNotifDropdown();

  function handleRunScan() {
    if (scanning) {
      // A scan is already running — jump to the live progress page.
      navigate(`/scans/${scanRunId ?? ""}`);
      return;
    }
    if (!isAdmin) {
      // Non-admins can't trigger scan-all; route them to /files where
      // a per-library scan affordance might be available.
      navigate("/files");
      return;
    }
    triggerScanAll.mutate(
      {},
      {
        onSuccess: (runs) =>
          toast(
            `Queued scan for ${runs.length} ${
              runs.length === 1 ? "library" : "libraries"
            }`,
            "ok",
          ),
        onError: (err) =>
          toast(`Scan-all failed: ${(err as Error).message}`, "error"),
      },
    );
  }

  return (
    <header className="topbar">
      <div className="tb-title">
        {crumbs.map((c, idx) => {
          const isLast = idx === crumbs.length - 1;
          return (
            <span key={`${c.label}-${idx}`} style={{ display: "contents" }}>
              {idx > 0 && <span className="crumb-sep">/</span>}
              {!isLast && c.to ? (
                <button
                  type="button"
                  className="crumb crumb-link"
                  onClick={() => navigate(c.to!)}
                >
                  {c.label}
                </button>
              ) : (
                <span className={isLast ? "" : "crumb"}>{c.label}</span>
              )}
            </span>
          );
        })}
      </div>

      <button
        type="button"
        className="tb-cmd"
        onClick={() => openCommandPalette(true)}
        aria-label="Open command palette"
      >
        <IconI name="search" size={14} />
        <span>Search files, rules, or jump to a page…</span>
        <span className="kbd">⌘K</span>
      </button>

      <div className="tb-actions">
        <button
          type="button"
          className={`btn btn-ghost btn-sm ${scanning ? "is-scanning" : ""}`}
          onClick={handleRunScan}
        >
          <span className="ico">
            <IconI name={scanning ? "pause" : "refresh"} size={14} />
          </span>
          {scanning ? "Scanning…" : "Run scan"}
        </button>
        <button
          type="button"
          className="tb-icon-btn"
          onClick={notif.toggle}
          aria-label="Notifications"
          aria-expanded={notif.open}
        >
          <IconI name="bell" />
          {notif.unread > 0 && <span className="dot" />}
        </button>
        <button
          type="button"
          className="tb-icon-btn"
          onClick={() => openHelp()}
          aria-label="Help (⌘/)"
          title="Help (⌘/)"
        >
          <IconI name="info" />
        </button>
        <AvatarMenu variant="compact" align="bottom" />
      </div>

      {notif.open && (
        <NotifDropdown onClose={notif.close} entries={notif.entries} />
      )}
    </header>
  );
}
