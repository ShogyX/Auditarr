/**
 * Playback — top-level page hosting the v1.10 redesign's "Stack /
 * Playback" sidebar entry.
 *
 * Pre-redesign Playback insights only existed inside the Dashboard's
 * drill-in Drawer (``PlaybackStatsCard``). The design promotes it
 * to its own page so operators can land here directly from the
 * sidebar. The page wraps the existing ``PlaybackStatsCard`` (which
 * already renders the top-transcoded / device-matrix / decision-
 * trend tabs) inside the design's title-row + ``.page page-wide``
 * container.
 */
import { useHelpKey } from "@/hooks/useHelpKey";

import { PlaybackStatsCard } from "./PlaybackStatsCard";

export function PlaybackPage() {
  useHelpKey("playback.overview");

  return (
    <div className="page page-wide" style={{ paddingBottom: 24 }}>
      <div
        style={{
          display: "flex",
          alignItems: "end",
          justifyContent: "space-between",
          marginBottom: 16,
          gap: 16,
        }}
      >
        <div>
          <h1
            style={{
              margin: 0,
              fontSize: 24,
              fontWeight: 500,
              letterSpacing: "-0.02em",
            }}
          >
            Playback
          </h1>
          <div
            style={{ marginTop: 6, fontSize: 13.5, color: "var(--muted)" }}
          >
            Top transcodes, devices, and decision trends over the last
            30 days
          </div>
        </div>
      </div>
      <PlaybackStatsCard />
    </div>
  );
}
