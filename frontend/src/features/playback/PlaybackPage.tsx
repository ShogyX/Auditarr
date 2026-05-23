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
import { useMemo, useRef, type ReactNode } from "react";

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

  // Stage 30 — clicking a stat tile scrolls the page to the
  // underlying explainer (the Top transcoded list / device matrix
  // / decision trend tabs inside PlaybackStatsCard) and switches
  // that card's active tab. The PlaybackStatsCard owns its own
  // tab state, so we coordinate via a tiny imperative ref.
  const statsRef = useRef<HTMLDivElement | null>(null);
  function focusStats(tab: "transcoded" | "devices" | "trend") {
    statsRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
    // Surface the requested tab on the card. Fires a CustomEvent
    // the card listens to so we don't have to lift its state up.
    window.dispatchEvent(
      new CustomEvent("playback.tab", { detail: { tab } }),
    );
  }

  // Aggregate the daily decision trend into top-level totals for the
  // pulse strip. DecisionDayPoint is ``{day, decision, count}``;
  // backend emits ``direct_play | direct_stream | transcode`` per
  // services/playback/stats.py. Sum the counts grouped by decision.
  const totals = useMemo(() => {
    let plays = 0;
    let trans = 0;
    for (const p of trend.data?.points ?? []) {
      const count = p.count ?? 0;
      if (
        p.decision === "direct_play" ||
        p.decision === "direct_stream" ||
        p.decision === "transcode"
      ) {
        plays += count;
      }
      if (p.decision === "transcode") trans += count;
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
          {/* Stage 30 review fix — each tile now drills into a
              DIFFERENT underlying reason. Playbacks → daily decision
              trend; Transcoded → top-transcoded files; Transcode
              rate → decision trend (the rate is the trend's
              transcode share); Top offenders → device matrix
              (which devices are causing the bulk of transcodes). */}
          <ClickableStat
            label="Playbacks (30d)"
            value={fmtNum(totals.plays)}
            title="Open the Decision-trend chart — every day, every decision."
            onClick={() => focusStats("trend")}
          />
          <ClickableStat
            label="Transcoded (30d)"
            value={fmtNum(totals.trans)}
            color={totals.trans > 0 ? "var(--sev-warn)" : undefined}
            title="Open the Top-transcoded list."
            onClick={() => focusStats("transcoded")}
          />
          <ClickableStat
            label="Transcode rate"
            value={
              <>
                {totals.transcodeRatePct}
                <span className="unit">%</span>
              </>
            }
            title="Open the Decision-trend chart."
            onClick={() => focusStats("trend")}
          />
          <ClickableStat
            label="Top offenders"
            value={fmtNum(offenderCount)}
            title="Open the Device matrix — which devices drive the transcode load."
            onClick={() => focusStats("devices")}
          />
        </div>
        {/* Stage 20 — main row: PlaybackStatsCard (chart + tabs) on
            the left, Top players panel on the right. Stacks on
            narrower viewports below the xl breakpoint. */}
        <div
          ref={statsRef}
          style={{
            display: "grid",
            gridTemplateColumns: "minmax(0, 1fr) minmax(0, 420px)",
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

/** Stage 30 — pulse tile rendered as a button so the operator can
 *  jump from "X transcodes in 30 days" to the explainer panel
 *  (Top transcoded / Device matrix / Decision trend) inside
 *  PlaybackStatsCard. */
function ClickableStat({
  label,
  value,
  color,
  title,
  onClick,
}: {
  label: string;
  value: ReactNode;
  color?: string;
  title: string;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      title={title}
      className="pulse-cell"
      style={{
        textAlign: "left",
        background: "var(--surface)",
        cursor: "pointer",
        border: 0,
      }}
    >
      <div className="pulse-label">{label}</div>
      <div className="pulse-value" style={color ? { color } : undefined}>
        {value}
      </div>
    </button>
  );
}
