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

import { IconI } from "@/components/ui/IconI";
import { ScanProgressBar } from "@/components/ui/ScanProgressBar";
import { useCancelScan, useTriggerScanAll } from "@/hooks/useMedia";
import { toast } from "@/lib/toast";
import { useAuthStore } from "@/stores/authStore";
import { useCommandPaletteStore } from "@/stores/commandPaletteStore";
import { useHelpStore } from "@/stores/helpStore";
import { useScanProgressStore } from "@/stores/scanProgressStore";

import { NotifDropdown } from "./NotifDropdown";
import { useNotifDropdown } from "./useNotifDropdown";

/** Per-route breadcrumbs. Keep keys in sync with ``nav.ts``. */
const ROUTE_CRUMBS: Record<string, string[]> = {
  "/": ["Dashboard"],
  "/files": ["Library", "Files"],
  "/rules": ["Audit", "Rules"],
  "/rules/new": ["Audit", "Rules", "New"],
  "/optimization": ["Pipeline", "Optimization"],
  "/automation": ["Pipeline", "Automation"],
  "/notifications": ["Pipeline", "Notifications"],
  "/integrations": ["Stack", "Integrations"],
  "/libraries": ["Stack", "Libraries"],
  "/playback": ["Stack", "Playback"],
  "/plugins": ["Admin", "Plugins"],
  "/settings": ["Admin", "Settings"],
  "/settings/audit": ["Admin", "Settings", "Audit log"],
  "/system/logs": ["Admin", "Logs"],
  "/help": ["Admin", "Help & docs"],
  "/account": ["Admin", "Account"],
};

function resolveCrumbs(pathname: string): string[] {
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
  return [pathname];
}

export function Topbar({ onOpenNav }: { onOpenNav?: () => void }) {
  const location = useLocation();
  const navigate = useNavigate();
  const crumbs = useMemo(() => resolveCrumbs(location.pathname), [location.pathname]);

  const openCommandPalette = useCommandPaletteStore((state) => state.setOpen);
  const openHelp = useHelpStore((state) => state.open);
  const user = useAuthStore((state) => state.user);
  const isAdmin = user?.role === "admin";
  const triggerScanAll = useTriggerScanAll();
  const cancelScan = useCancelScan();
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
    <header className="topbar topbar-with-scan">
      <div className="tb-row">
        {/* Mobile-only nav toggle. The sidebar is hidden at <=640px;
            without this the only way to navigate is the ⌘K palette,
            which is unreachable on a touch device with no keyboard. */}
        <button
          type="button"
          className="tb-icon-btn tb-burger"
          onClick={() => onOpenNav?.()}
          aria-label="Open navigation"
        >
          <IconI name="menu" />
        </button>
        <div className="tb-title">
          {crumbs.map((label, idx) => (
            <span key={`${label}-${idx}`} style={{ display: "contents" }}>
              {idx > 0 && <span className="crumb-sep">/</span>}
              <span className={idx === crumbs.length - 1 ? "" : "crumb"}>
                {label}
              </span>
            </span>
          ))}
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
          {scanning && scanRunId ? (
            <button
              type="button"
              className="btn btn-ghost btn-sm"
              onClick={() => cancelScan.mutate(scanRunId)}
              disabled={cancelScan.isPending}
              title="Stop the in-flight scan"
              aria-label="Cancel scan"
            >
              <span className="ico">
                <IconI name="x" size={14} />
              </span>
              Cancel
            </button>
          ) : null}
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
          <button
            type="button"
            className="tb-icon-btn"
            onClick={() => navigate("/settings")}
            aria-label="Settings"
            title="Settings"
          >
            <IconI name="settings" />
          </button>
        </div>

        {notif.open && (
          <NotifDropdown onClose={notif.close} entries={notif.entries} />
        )}
      </div>

      {/* Always-on scan progress strip pinned to the bottom edge of
          the navbar. ``hideWhenIdle={false}`` so the operator always
          sees the current state (idle / enumerating / scanning /
          complete) regardless of which page they're on. */}
      <div className="tb-scan">
        <ScanProgressBar hideWhenIdle={false} />
      </div>
    </header>
  );
}
