/**
 * Stage 18 — Playback report.
 *
 * Renamed from "Playback" → "Playback report" to match the new
 * design's title vocabulary. A pulse-strip of derived totals
 * (PLAYBACKS 30D / TRANSCODES 30D / AVG MBPS / TRANSCODE RATE)
 * sits above the existing PlaybackStatsCard, which already hosts
 * the top-transcoded / device-matrix / decision-trend tabs.
 *
 * The new design's "Top players" sidebar panel will land when the
 * backend exposes per-device aggregates as a first-class endpoint.
 * The Device matrix tab inside PlaybackStatsCard already shows the
 * same data set in a different layout.
 */
import { useMemo } from "react";

import { PageHeader } from "@/components/shell/PageHeader";
import { useHelpKey } from "@/hooks/useHelpKey";
import {
  useDecisionTrend,
  useTopTranscoded,
} from "@/hooks/usePlayback";
import { fmtNum } from "@/lib/format";

import { PlaybackStatsCard } from "./PlaybackStatsCard";
import { TopPlayersPanel } from "./TopPlayersPanel";

export function PlaybackPage() {
  useHelpKey("playback.overview");

  const transcoded = useTopTranscoded({ days: 30, limit: 20 });
  const trend = useDecisionTrend({ days: 30 });

  // Aggregate the daily decision trend into top-level totals for the
  // pulse strip. Each point carries direct/transcode counts per day;
  // sum them across the 30d window.
  const totals = useMemo(() => {
    const points = trend.data?.points ?? [];
    let plays = 0;
    let trans = 0;
    for (const p of points) {
      // The decision trend exposes per-day decision counts; sum
      // ``direct + transcode`` for total plays and isolate the
      // transcoded portion for the second tile.
      const direct = (p as { direct?: number }).direct ?? 0;
      const transcode = (p as { transcode?: number }).transcode ?? 0;
      plays += direct + transcode;
      trans += transcode;
    }
    const transcodeRatePct = plays > 0 ? Math.round((trans / plays) * 100) : 0;
    return { plays, trans, transcodeRatePct };
  }, [trend.data]);

  const offenderCount = transcoded.data?.items?.length ?? 0;

  return (
    <>
      <PageHeader
        title="Playback report"
        sub="What's actually being watched — and what your hardware is sweating about."
      />
      <div className="p-6 flex flex-col gap-6">
        <div
          className="pulse-strip"
          style={{ marginBottom: 0, gridTemplateColumns: "repeat(4, 1fr)" }}
        >
          <div className="pulse-cell">
            <div className="pulse-label">Playbacks (30d)</div>
            <div className="pulse-value">{fmtNum(totals.plays)}</div>
          </div>
          <div className="pulse-cell">
            <div className="pulse-label">Transcoded (30d)</div>
            <div
              className="pulse-value"
              style={{
                color: totals.trans > 0 ? "var(--sev-warn)" : undefined,
              }}
            >
              {fmtNum(totals.trans)}
            </div>
          </div>
          <div className="pulse-cell">
            <div className="pulse-label">Transcode rate</div>
            <div className="pulse-value">
              {totals.transcodeRatePct}
              <span className="unit">%</span>
            </div>
          </div>
          <div className="pulse-cell">
            <div className="pulse-label">Top offenders</div>
            <div className="pulse-value">{fmtNum(offenderCount)}</div>
          </div>
        </div>
        {/* Stage 20 — main row: PlaybackStatsCard (chart + tabs) on
            the left, Top players panel on the right. Stacks on
            narrower viewports below the xl breakpoint. */}
        <div
          style={{
            display: "grid",
            gridTemplateColumns: "minmax(0, 1fr) minmax(0, 360px)",
            gap: 16,
            alignItems: "start",
          }}
          className="playback-grid"
        >
          <PlaybackStatsCard />
          <TopPlayersPanel />
        </div>
      </div>
    </>
  );
}
