/**
 * Playback insights card (Stage 12 audit follow-up).
 *
 * Dashboard card with three tabs:
 *   - Top transcoded files (table)
 *   - Device matrix (per-(device_kind, decision) cell grid)
 *   - Decision trend (stacked daily bars)
 *
 * Honours the existing ``dashboardHidden`` collapse state with
 * key ``playback`` so the chevron in the card header collapses it
 * like every other dashboard card.
 *
 * Empty state surfaces when ALL three queries return zero rows —
 * a fresh install or one with no Plex/Jellyfin integrations yet.
 * Individual tab emptiness still renders the tab strip so the
 * operator can compare across tabs.
 */

import { useEffect, useMemo, useState, type ReactNode } from "react";

import { Card, CardHead } from "@/components/ui/Card";
import { Icon } from "@/components/ui/Icon";
import {
  EmptyState,
  ErrorState,
  LoadingState,
} from "@/components/ui/States";
import { cn } from "@/lib/cn";
import { fmtNum } from "@/lib/format";
import {
  useDecisionTrend,
  useDeviceMatrix,
  useTopTranscoded,
  type DeviceMatrixCell,
  type DecisionDayPoint,
  type TopTranscodedFile,
} from "@/hooks/usePlayback";
import { useUiStore } from "@/stores/uiStore";

type PlaybackTab = "transcoded" | "devices" | "trend";

export function PlaybackStatsCard() {
  const hidden = useUiStore((s) => s.dashboardHidden.includes("playback"));
  const toggle = useUiStore((s) => s.toggleDashboardSection);

  // Tab state. Default to the top-transcoded files — the highest-
  // signal panel for most operators ("which file keeps transcoding?").
  const [tab, setTab] = useState<PlaybackTab>("transcoded");

  // Stage 30 — PlaybackPage's pulse-strip tiles dispatch a
  // ``playback.tab`` CustomEvent to coordinate which tab is
  // active when the operator clicks "Transcoded (30d)" /
  // "Decision trend" / "Top offenders". The card owns its own
  // tab state, so we listen for the event rather than lift state.
  useEffect(() => {
    function onTab(e: Event) {
      const detail = (e as CustomEvent<{ tab?: PlaybackTab }>).detail;
      if (detail?.tab === "transcoded" || detail?.tab === "devices" || detail?.tab === "trend") {
        setTab(detail.tab);
      }
    }
    window.addEventListener("playback.tab", onTab);
    return () => window.removeEventListener("playback.tab", onTab);
  }, []);

  const transcoded = useTopTranscoded({ days: 30, limit: 20 });
  const matrix = useDeviceMatrix({ days: 30 });
  const trend = useDecisionTrend({ days: 30 });

  // Global emptiness: all three queries returned zero rows. We
  // still render the card frame + tabs when at least one tab has
  // data — the empty state only fires when there's literally no
  // playback to discuss.
  //
  // v1.9 Stage 6.5 — be defensive about the response shape. The
  // backend can occasionally return partial payloads (a 200 with
  // ``items: null`` on a transient analyzer error, or a 200 with
  // the wrong shape entirely if a downstream is misconfigured).
  // Use chained optional-chains so a missing field reads as 0
  // rows rather than crashing the panel.
  const isLoading =
    transcoded.isLoading || matrix.isLoading || trend.isLoading;
  const isError =
    transcoded.isError || matrix.isError || trend.isError;
  const transcodedCount = transcoded.data?.items?.length ?? 0;
  const matrixCount = matrix.data?.cells?.length ?? 0;
  const trendCount = trend.data?.points?.length ?? 0;
  const allEmpty =
    transcodedCount === 0 && matrixCount === 0 && trendCount === 0;

  return (
    <Card>
      <CardHead
        title="Playback insights"
        subtitle="Plex / Jellyfin playback over the last 30 days"
        actions={
          <button
            type="button"
            onClick={() => toggle("playback")}
            className="shrink-0 text-muted-2 hover:text-text"
            aria-label={
              hidden ? "Expand Playback insights" : "Collapse Playback insights"
            }
            aria-expanded={!hidden}
            title={hidden ? "Expand" : "Collapse"}
          >
            <Icon name={hidden ? "chev_right" : "chev_down"} size={14} />
          </button>
        }
      />
      {!hidden ? (
        <div className="p-4 flex flex-col gap-3">
          {isLoading && !transcoded.data ? (
            <LoadingState label="Loading playback insights…" />
          ) : isError ? (
            <ErrorState
              title="Failed to load playback insights"
              description={
                (transcoded.error || matrix.error || trend.error)?.toString()
              }
            />
          ) : allEmpty ? (
            <EmptyState
              variant="strip"
              icon="info"
              title="No playback yet"
              description="Connect Plex/Jellyfin to populate"
            />
          ) : (
            <>
              {/* Tab strip */}
              <div
                role="tablist"
                aria-label="Playback insights tabs"
                className="flex items-center gap-1 border-b border-border"
              >
                <TabButton
                  active={tab === "transcoded"}
                  onClick={() => setTab("transcoded")}
                  count={transcodedCount}
                >
                  Top transcoded
                </TabButton>
                <TabButton
                  active={tab === "devices"}
                  onClick={() => setTab("devices")}
                  count={matrixCount}
                >
                  Device matrix
                </TabButton>
                <TabButton
                  active={tab === "trend"}
                  onClick={() => setTab("trend")}
                  count={trendCount}
                >
                  Decision trend
                </TabButton>
              </div>

              {/* Active panel */}
              <div
                role="tabpanel"
                aria-labelledby={`playback-tab-${tab}`}
                className="flex flex-col gap-2"
              >
                {tab === "transcoded" ? (
                  <TopTranscodedPanel items={transcoded.data?.items ?? []} />
                ) : tab === "devices" ? (
                  <DeviceMatrixPanel cells={matrix.data?.cells ?? []} />
                ) : (
                  <DecisionTrendPanel points={trend.data?.points ?? []} />
                )}
              </div>
            </>
          )}
        </div>
      ) : null}
    </Card>
  );
}

// ── Tab button ─────────────────────────────────────────────────
function TabButton({
  active,
  onClick,
  count,
  children,
}: {
  active: boolean;
  onClick: () => void;
  count: number;
  children: ReactNode;
}) {
  return (
    <button
      type="button"
      role="tab"
      aria-selected={active}
      onClick={onClick}
      className={cn(
        // Stage 30 review fix — tab strip text bumped 12.5→14px to
        // match the row body the strip introduces (per spec
        // "bigger / clearer text" on Playback Insight Card).
        // Inactive tabs use --muted instead of --muted-2 so they
        // stay legible.
        "text-[14px] font-medium px-3 py-1.5 border-b-2 -mb-px transition-colors",
        active
          ? "border-accent text-text"
          : "border-transparent text-muted hover:text-text",
      )}
    >
      {children}
      {count > 0 ? (
        <span className="ml-2 text-[11px] text-muted-2 tabular-nums">
          {count}
        </span>
      ) : null}
    </button>
  );
}

// ── Tab panels ─────────────────────────────────────────────────
function TopTranscodedPanel({ items }: { items: TopTranscodedFile[] }) {
  // v1.9 Stage 6.5 — accept either an empty array OR a missing
  // ``items`` field (the prop site applies ``?? []`` upstream,
  // but defending here too keeps the component robust if it gets
  // mounted independently in a test or storybook).
  //
  // Sweep follow-up — hide rows whose ``media_file_id`` is null.
  // Those are upstream playback events the reconciler couldn't
  // tie to a file in the library (Tracearr pseudo-paths that
  // didn't match, sessions for items the operator since deleted,
  // etc.). They surface as "(unknown file)" + an ``unresolved``
  // pill which doesn't give the operator anything actionable;
  // dropping them keeps the panel scoped to files they can drill
  // into.
  const rawItems = Array.isArray(items) ? items : [];
  const safeItems = rawItems.filter((item) => item.media_file_id !== null);
  if (safeItems.length === 0) {
    // Review fix — distinguish "no transcodes at all" from "all
    // transcodes reference files the reconciler couldn't resolve
    // to a library row". The latter still has signal — operators
    // see telemetry was captured even though it isn't drillable.
    return (
      <div className="px-3 py-4 text-[12.5px] text-muted italic">
        {rawItems.length === 0
          ? "No transcodes in the last 30 days."
          : `${rawItems.length} transcode${rawItems.length === 1 ? "" : "s"} in the last 30 days, none resolvable to a library file.`}
      </div>
    );
  }
  // v1.9 Stage 6.5 — guard ``transcode_count`` access. A 200
  // response with a null count would produce ``Math.max(NaN, 1)``
  // which is NaN and then divide-by-NaN further down. Treat
  // null/undefined as 0.
  const max = Math.max(
    ...safeItems.map((i) => (typeof i.transcode_count === "number" ? i.transcode_count : 0)),
    1,
  );
  return (
    <ul
      className="m-0 p-0 list-none"
      data-testid="playback-top-transcoded-list"
    >
      {safeItems.map((item, idx) => {
        const count = typeof item.transcode_count === "number"
          ? item.transcode_count
          : 0;
        const key =
          item.media_file_id ?? `unresolved-${item.path ?? "?"}-${idx}`;
        const label = item.filename || item.path || "(unknown file)";

        // Stage 30 — describe what's being transcoded across each
        // dimension (codec, container, audio, resolution, subs)
        // so an operator can see why this file landed on the list
        // without drilling into it.
        const facets: { label: string; value: string }[] = [];
        if (item.source_codec || item.target_codec) {
          facets.push({
            label: "Codec",
            value: `${item.source_codec ?? "?"} → ${item.target_codec ?? "?"}`,
          });
        }
        if (item.container) {
          facets.push({ label: "Container", value: item.container });
        }
        if (item.audio_codec) {
          facets.push({ label: "Audio", value: item.audio_codec });
        }
        if (item.width != null && item.height != null) {
          facets.push({
            label: "Res",
            value: `${item.width}×${item.height}`,
          });
        }
        facets.push({
          label: "Subs",
          value: item.has_subtitles ? "yes" : "no",
        });

        return (
          <li
            key={key}
            className="grid grid-cols-[1fr_auto] gap-3 items-start py-3 border-b border-border last:border-b-0"
          >
            <div className="min-w-0">
              <div className="flex items-center gap-2">
                <span className="font-mono text-[14px] text-text truncate">
                  {label}
                </span>
              </div>
              <div className="text-[12.5px] text-text-2 mt-1 flex flex-wrap gap-x-3 gap-y-1">
                {facets.map((f) => (
                  <span key={f.label} className="inline-flex items-baseline gap-1">
                    <span className="font-mono text-[10.5px] uppercase tracking-wide text-muted">
                      {f.label}
                    </span>
                    <span className="font-mono">{f.value}</span>
                  </span>
                ))}
              </div>
            </div>
            <div className="flex items-center gap-2 self-center">
              <div
                className="h-2 rounded-full bg-accent/30 relative"
                style={{ width: 96 }}
                aria-hidden="true"
              >
                <div
                  className="h-full bg-accent rounded-full"
                  style={{
                    width: `${Math.max(4, (count / max) * 100)}%`,
                  }}
                />
              </div>
              <span className="text-[14px] font-semibold tabular-nums w-10 text-right text-text">
                {fmtNum(count)}
              </span>
            </div>
          </li>
        );
      })}
    </ul>
  );
}

function DeviceMatrixPanel({ cells }: { cells: DeviceMatrixCell[] }) {
  // v1.9 Stage 6.5 — accept either an empty array or a missing
  // cells field.
  //
  // Sweep follow-up — drop cells whose ``device_kind`` or
  // ``decision`` is null. The previous fallback bucketed those
  // into an "(unknown)" row/column that gave the operator no
  // actionable signal — those events are typically sessions
  // whose telemetry didn't carry the field, or playback rows
  // whose source file the reconciler couldn't resolve. Hiding
  // them keeps the matrix focused on what the operator can act
  // on.
  const rawCells = useMemo(
    () => (Array.isArray(cells) ? cells : []).filter(Boolean),
    [cells],
  );
  const safeCells = useMemo(
    () =>
      rawCells.filter(
        (c): c is DeviceMatrixCell =>
          c.device_kind != null && c.decision != null,
      ),
    [rawCells],
  );
  const { devices, decisions, cellMap, maxCount } = useMemo(() => {
    const devs = new Set<string>();
    const decs = new Set<string>();
    const map = new Map<string, number>();
    let max = 0;
    for (const c of safeCells) {
      const dev = c.device_kind as string;
      const dec = c.decision as string;
      const count = typeof c.count === "number" ? c.count : 0;
      devs.add(dev);
      decs.add(dec);
      map.set(`${dev}\u0001${dec}`, count);
      if (count > max) max = count;
    }
    return {
      devices: Array.from(devs).sort(),
      decisions: Array.from(decs).sort(),
      cellMap: map,
      maxCount: max || 1,
    };
  }, [safeCells]);

  if (safeCells.length === 0) {
    // Review fix — distinguish "no playback events at all" from
    // "all events lack device/decision telemetry". The latter has
    // signal even though the matrix is unrenderable.
    return (
      <div className="px-3 py-4 text-[12.5px] text-muted italic">
        {rawCells.length === 0
          ? "No playback events recorded yet for the matrix."
          : `${rawCells.length} event group${rawCells.length === 1 ? "" : "s"} captured, but none carry device/decision telemetry yet.`}
      </div>
    );
  }

  return (
    <div className="overflow-x-auto" data-testid="playback-device-matrix">
      <table className="min-w-full text-[12.5px] border-collapse">
        <thead>
          <tr className="text-muted-2 text-left">
            <th className="px-2 py-1 font-medium">Device</th>
            {decisions.map((d) => (
              <th key={d} className="px-2 py-1 font-medium">
                {d}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {devices.map((dev) => (
            <tr key={dev} className="border-t border-border">
              <td className="px-2 py-1.5 font-mono text-muted-2">{dev}</td>
              {decisions.map((dec) => {
                const count = cellMap.get(`${dev}\u0001${dec}`) ?? 0;
                const intensity = count === 0 ? 0 : count / maxCount;
                return (
                  <td
                    key={dec}
                    className="px-2 py-1.5 tabular-nums"
                    style={{
                      backgroundColor:
                        intensity > 0
                          ? `rgba(99, 102, 241, ${0.1 + intensity * 0.35})`
                          : undefined,
                    }}
                    data-cell={`${dev}:${dec}`}
                    data-count={count}
                  >
                    {count === 0 ? (
                      <span className="text-muted-2">–</span>
                    ) : (
                      count
                    )}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function DecisionTrendPanel({ points }: { points: DecisionDayPoint[] }) {
  // v1.9 Stage 6.5 — same defense pattern as the other panels.
  // A null/undefined ``points``, or individual points with
  // missing fields, must not crash. We map missing day/decision
  // to "(unknown)" buckets and missing count to 0.
  const safePoints = useMemo(
    () => (Array.isArray(points) ? points : []),
    [points],
  );
  const { days, byDay, decisions, maxTotal } = useMemo(() => {
    const dayMap = new Map<string, Record<string, number>>();
    const decSet = new Set<string>();
    for (const p of safePoints) {
      if (!p) continue;
      const day = p.day ?? "(unknown)";
      const decision = p.decision ?? "(unknown)";
      const count = typeof p.count === "number" ? p.count : 0;
      if (!dayMap.has(day)) dayMap.set(day, {});
      const row = dayMap.get(day)!;
      row[decision] = (row[decision] ?? 0) + count;
      decSet.add(decision);
    }
    const sortedDays = Array.from(dayMap.keys()).sort();
    let max = 0;
    for (const d of sortedDays) {
      const total = Object.values(dayMap.get(d)!).reduce(
        (s, n) => s + n,
        0,
      );
      if (total > max) max = total;
    }
    return {
      days: sortedDays,
      byDay: dayMap,
      decisions: Array.from(decSet).sort(),
      maxTotal: max || 1,
    };
  }, [safePoints]);

  if (safePoints.length === 0) {
    return (
      <div className="px-3 py-4 text-[12.5px] text-muted italic">
        No daily trend data yet.
      </div>
    );
  }

  // Color palette per decision. Stable order means a given decision
  // always gets the same color.
  const colors: Record<string, string> = {
    direct_play: "var(--sev-ok, #10b981)",
    direct_stream: "var(--sev-info, #38bdf8)",
    transcode: "var(--sev-warn, #f59e0b)",
    failed: "var(--sev-error, #ef4444)",
  };

  return (
    <div data-testid="playback-decision-trend">
      <div className="flex items-end gap-1 h-24 mt-2">
        {days.map((day) => {
          const row = byDay.get(day)!;
          const total = Object.values(row).reduce((s, n) => s + n, 0);
          const totalHeight = (total / maxTotal) * 100;
          return (
            <div
              key={day}
              className="flex flex-col-reverse flex-1 min-w-0"
              title={`${day}: ${total} events`}
              style={{ height: `${totalHeight}%` }}
              data-day={day}
            >
              {decisions.map((dec) => {
                const count = row[dec] ?? 0;
                if (count === 0) return null;
                const pct = (count / total) * 100;
                return (
                  <div
                    key={dec}
                    style={{
                      height: `${pct}%`,
                      backgroundColor: colors[dec] ?? "var(--muted)",
                    }}
                    title={`${dec}: ${count}`}
                  />
                );
              })}
            </div>
          );
        })}
      </div>
      {/* Legend */}
      <div className="flex items-center gap-3 mt-3 text-[11px] text-muted-2 flex-wrap">
        {decisions.map((dec) => (
          <span key={dec} className="inline-flex items-center gap-1.5">
            <span
              className="inline-block w-2.5 h-2.5 rounded-sm"
              style={{ backgroundColor: colors[dec] ?? "var(--muted)" }}
            />
            {dec}
          </span>
        ))}
        <span className="ml-auto">{days.length} days</span>
      </div>
    </div>
  );
}
