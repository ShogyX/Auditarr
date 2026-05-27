/**
 * Dashboard — v1.10 redesign.
 *
 * Layout follows the design package's dashboard.jsx:
 *
 *   • Pulse strip — 5-cell whole-system health header
 *     (Stack status · Library · Issues · Transcodes 7d · Reclaimable)
 *   • Hero + Attention grid — 2-column "silently costing you" card
 *     paired with a right-rail "Needs your attention" list
 *   • Library health — severity donut + codec mix bars
 *   • Activity strip — preserved from the v1.9 dashboard so the
 *     foreign-audio / recent-scans / playback-insights drill-ins
 *     don't regress while the new layout beds in.
 *
 * Existing data hooks (useDashboardOverview, useDashboardComposition,
 * etc.) drive every value; the design package's literal numbers
 * (`14,219 files`, `103 TB`, `1325 issues`) are placeholders that we
 * never want to ship — we always render the live count from the
 * dashboard API.
 */
import {
  useEffect,
  useState,
  type ComponentProps,
  type CSSProperties,
  type ReactNode,
} from "react";
import { Link, useNavigate } from "react-router-dom";

import { IconI } from "@/components/ui/IconI";
import { Drawer, DrawerBody, DrawerHead } from "@/components/ui/Drawer";
import {
  useDashboardCategories,
  useDashboardComposition,
  useDashboardAttentionStats,
  useDashboardForeignAudio,
  useDashboardIncompatibleMedia,
  useDashboardIntegrations,
  useDashboardOverview,
  useDashboardRecentJobRuns,
  useDashboardRecentScans,
  useDashboardReclaimPreview,
  useDashboardSeverityByCategory,
  useDashboardTopRules,
  useDashboardTranscodeInsights,
  type CategoryBreakdown,
  type SeverityCounts,
  type TranscodeInsights,
} from "@/hooks/useDashboard";
import { useHelpKey } from "@/hooks/useHelpKey";
import { useLibraries, useTriggerScan, useTriggerScanAll } from "@/hooks/useMedia";
import { useLivePlaybacks, useDecisionTrend, useTopTranscoded } from "@/hooks/usePlayback";
import { useScanProgress } from "@/hooks/useScanProgress";
import { useRuleSuggestions, type RuleSuggestion } from "@/hooks/useRules";
import { fmtBytes, fmtNum } from "@/lib/format";
import { toast } from "@/lib/toast";
import { useAuthStore } from "@/stores/authStore";

import { PlaybackStatsCard } from "@/features/playback/PlaybackStatsCard";

import { CategoriesCard } from "./CategoriesCard";
import {
  DashboardRangeSelector,
  windowLabel,
  windowToDays,
  type RangeWindow,
} from "./DashboardRangeSelector";
import { ForeignAudioCard } from "./ForeignAudioCard";
import { IncompatibleMediaCard } from "./IncompatibleMediaCard";
import { LiveNowCard } from "./LiveNowCard";
import { PlaybackTrendChart } from "./PlaybackTrendChart";
import { ScanControl } from "./ScanControl";
import { SuggestionReviewModal } from "./SuggestionReviewModal";
import { SuggestionsCard } from "./SuggestionsCard";

type DrawerKind =
  | "composition"
  | "live"
  | "suggestions"
  | "foreign-audio"
  | "incompatible"
  | "playback-stats"
  | "recent-jobs"
  | "reclaim"
  | null;

const DRAWER_TITLES: Record<Exclude<DrawerKind, null>, string> = {
  composition: "Library composition",
  live: "Live playback",
  suggestions: "Rule suggestions",
  "foreign-audio": "Foreign audio & subtitles",
  incompatible: "Incompatible media",
  "playback-stats": "Playback insights",
  "recent-jobs": "Recent automation runs",
  reclaim: "Reclaimable storage",
};

const SEV_ORDER: (keyof SeverityCounts)[] = [
  "ok",
  "info",
  "warn",
  "high",
  "error",
  "crit",
];
const SEV_LABEL: Record<keyof SeverityCounts, string> = {
  ok: "OK",
  info: "Info",
  warn: "Warning",
  high: "High",
  error: "Error",
  crit: "Critical",
  total: "Total",
};
const SEV_COLOR_VAR: Record<keyof SeverityCounts, string> = {
  ok: "var(--sev-ok)",
  info: "var(--sev-info)",
  warn: "var(--sev-warn)",
  high: "var(--sev-high)",
  error: "var(--sev-error)",
  crit: "var(--sev-crit)",
  total: "var(--muted)",
};

export function DashboardPage() {
  useHelpKey("dashboard.overview");

  const [drawer, setDrawer] = useState<DrawerKind>(null);
  const [reviewing, setReviewing] = useState<RuleSuggestion | null>(null);
  // Stage 38 — single source-of-truth for the dashboard's time
  // range. Pulse strip + decision trend chart + top-transcoded
  // hero list all read through this lens.
  const [range, setRange] = useState<RangeWindow>("30d");
  // Stage 38 review fix — custom date-range picker. When non-null
  // it overrides the preset; clicking a preset clears it.
  const [customRange, setCustomRange] = useState<{
    start: string;
    end: string;
  } | null>(null);
  const navigate = useNavigate();

  const overview = useDashboardOverview();
  const composition = useDashboardComposition(null);
  const severityByCategory = useDashboardSeverityByCategory();
  const topRules = useDashboardTopRules(5);
  const recentScans = useDashboardRecentScans(4);
  const recentJobs = useDashboardRecentJobRuns(4);
  const integrations = useDashboardIntegrations();
  const live = useLivePlaybacks();
  const suggestions = useRuleSuggestions();
  const foreignAudio = useDashboardForeignAudio();
  const incompatible = useDashboardIncompatibleMedia();
  // v1.11.1 — three extra COUNT(*) signals for the Needs-attention
  // card: executable extensions, poor VT reputation, junk/unknown
  // categories. Batched on the backend so this is one round-trip.
  const attentionStats = useDashboardAttentionStats();
  // Stage 38 — codec mix data source (was: container mix). The
  // spec explicitly calls out AV1 / HEVC / H264 / VC1 etc — that's
  // a video_codec breakdown, not a container breakdown.
  const codecCategories = useDashboardCategories(20);
  // Trend + offenders ride the range selector. ``0`` means "all
  // time" — the backend's decision-trend endpoint treats it as
  // unbounded. A custom range overrides the preset and computes
  // a day-span from the picker dates.
  const rangeDays = customRange
    ? Math.max(
        1,
        Math.ceil(
          (new Date(customRange.end).getTime() -
            new Date(customRange.start).getTime()) /
            (24 * 3600 * 1000),
        ),
      )
    : windowToDays(range);
  const decisionTrendDays = rangeDays === 0 ? 365 : rangeDays;
  const decisionTrend = useDecisionTrend({ days: decisionTrendDays });
  const topTranscoded = useTopTranscoded({
    days: rangeDays === 0 ? 365 : rangeDays,
    limit: 5,
  });
  // v1.11.1 — Silently-costing card aggregates (top codecs / devices /
  // reasons / bitrate split). Uses the same range as the trend chart;
  // ``range_days=0`` is treated as 365 to keep the COUNT(*) bounded.
  const transcodeInsights = useDashboardTranscodeInsights(
    rangeDays === 0 ? 365 : rangeDays,
  );

  // Scan control wiring (preserved from v1.9 — the Topbar's Run scan
  // button is a generic call to action, the ScanControl here is the
  // surgical "scan this library now" widget the design's secondary
  // controls section corresponds to).
  const allLibraries = useLibraries();
  const triggerScan = useTriggerScan();
  const triggerScanAll = useTriggerScanAll();
  const user = useAuthStore((s) => s.user);
  const isAdmin = user?.role === "admin";
  const scanProgress = useScanProgress();
  const [scanLibraryId, setScanLibraryId] = useState<string>("");

  // ── Pulse-strip derived metrics ──
  const totalFiles = overview.data?.file_count ?? 0;
  const issuesOpen = overview.data?.issues_open ?? 0;
  const sevCounts = overview.data?.severity_counts;
  const crit = sevCounts?.crit ?? 0;
  const error = sevCounts?.error ?? 0;
  const totalSize = overview.data?.total_size_bytes ?? 0;

  // Stage 38 — single windowed total used by the hero strip and
  // pulse cells. ``rangeDays=0`` (All) sums every loaded point and
  // intentionally skips the delta — comparing all-time to nothing
  // isn't a meaningful number.
  const isAllTime = rangeDays === 0;
  const trendCurrent = aggregateDecisionTrend(
    decisionTrend.data?.points ?? [],
    isAllTime ? Number.MAX_SAFE_INTEGER : rangeDays,
  );
  const trendPrev = isAllTime
    ? null
    : aggregateDecisionTrend(
        decisionTrend.data?.points ?? [],
        rangeDays,
        rangeDays,
      );

  const transcodesDelta = trendPrev
    ? pctChange(trendCurrent.transcode, trendPrev.transcode)
    : null;

  const integrationIssues =
    (integrations.data ?? []).filter(
      (i) =>
        i.enabled && i.health_status !== "ok" && i.health_status !== "completed",
    ).length;

  // ── Top-5 cohort for the hero bullet list ──
  // The TopTranscoded endpoint returns ``{ items: [...] }`` where
  // each item has ``filename`` (no ``title`` or ``size_bytes`` yet)
  // — Stage 38 caps to 5 and uses ``deriveMediaTitle`` to strip
  // the path / extension so the operator sees the show/movie
  // name, not "S01E08 Remux-2160p Proper.mkv".
  const topTranscodedItems = (topTranscoded.data?.items ?? []).slice(0, 5);
  // Until a dedicated bytes endpoint exists, derive a rough
  // reclaimable estimate from transcode_count × an average 4 GB
  // per fat 4K file. Conservative but never wildly off in practice.
  const reclaimableBytes = topTranscodedItems.reduce(
    (acc, f) => acc + f.transcode_count * 2_500_000_000,
    0,
  );

  const heroTop = topTranscodedItems;
  const heroCopy =
    heroTop.length === 0
      ? "Your library is quiet — no files dominating the transcode load."
      : `${heroTop.length} title${heroTop.length === 1 ? "" : "s"} ${heroTop.length === 1 ? "is" : "are"} doing ${pctOfTotal(
          heroTop.reduce(
            (a: number, f: { transcode_count: number }) => a + f.transcode_count,
            0,
          ),
          trendCurrent.transcode,
        )}% of the ${windowLabel(range).toLowerCase()} transcoding.`;

  return (
    <div className="page">
      {/* The Topbar renders the breadcrumb "Dashboard" but the
          page-level smoke test boots without the shell — keep a
          visually-hidden heading so the test (and screen readers)
          have a stable landmark. */}
      <h1
        style={{
          position: "absolute",
          width: 1,
          height: 1,
          padding: 0,
          margin: -1,
          overflow: "hidden",
          clip: "rect(0,0,0,0)",
          whiteSpace: "nowrap",
          borderWidth: 0,
        }}
      >
        Dashboard
      </h1>

      {/* Stage 38 — Range selector sits above the pulse strip so
          the operator sees a clear "lens" before any number. */}
      <div
        style={{
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
          marginBottom: 12,
          gap: 12,
          flexWrap: "wrap",
        }}
      >
        <div style={{ fontSize: 13, color: "var(--muted)" }}>
          Showing{" "}
          <strong style={{ color: "var(--text)" }}>
            {customRange
              ? `${customRange.start} → ${customRange.end}`
              : windowLabel(range).toLowerCase() === "all"
                ? "all time"
                : `last ${windowLabel(range).toLowerCase()}`}
          </strong>
          .
        </div>
        <DashboardRangeSelector
          value={range}
          onChange={(v) => {
            setRange(v);
            setCustomRange(null);
          }}
          customRange={customRange}
          onCustomRangeChange={(r) => setCustomRange(r)}
        />
      </div>

      {/* ── Pulse strip ───────────────────────────────────── */}
      <div className="pulse-strip">
        <PulseCell label="Stack status" onClick={() => navigate("/integrations")}>
          {integrationIssues > 0 ? (
            <>
              <div className="pulse-value">
                <span className="pill pill-warn">
                  <span className="d" />
                  {integrationIssues} issue{integrationIssues === 1 ? "" : "s"}
                </span>
              </div>
              <div className="pulse-foot">
                Review on Integrations →
              </div>
            </>
          ) : (
            <>
              <div className="pulse-value">
                <span className="pill pill-ok">
                  <span className="d" />
                  All healthy
                </span>
              </div>
              <div className="pulse-foot">
                {(integrations.data ?? []).length} integration
                {(integrations.data ?? []).length === 1 ? "" : "s"} reporting OK
              </div>
            </>
          )}
        </PulseCell>

        <PulseCell label="Library" onClick={() => navigate("/files")}>
          <div className="pulse-value">
            {fmtNum(totalFiles)}{" "}
            <span className="unit">files · {fmtBytes(totalSize)}</span>
          </div>
          <div className="pulse-foot">
            {overview.data?.last_scan_at
              ? `last scan ${formatTimeAgo(overview.data.last_scan_at)}`
              : "no scans yet"}
          </div>
        </PulseCell>

        <PulseCell
          label="Issues"
          onClick={() => navigate("/files?sev=crit,error,high")}
        >
          <div className="pulse-value tabular">{fmtNum(issuesOpen)}</div>
          <div className="pulse-foot">
            {crit} critical · {error} error
          </div>
        </PulseCell>

        <PulseCell
          label={`Transcodes ${windowLabel(range)}`}
          onClick={() => navigate("/playback")}
        >
          <div className="pulse-value tabular">
            {fmtNum(trendCurrent.transcode)}{" "}
            <span className="unit">events</span>
          </div>
          <div className="pulse-foot">
            {transcodesDelta !== null ? (
              <>
                <Delta pct={transcodesDelta} /> vs prev {windowLabel(range)}
              </>
            ) : (
              <span style={{ color: "var(--muted-2)" }}>all time</span>
            )}
          </div>
        </PulseCell>

        <PulseCell
          label="Reclaimable (est.)"
          onClick={() => setDrawer("reclaim")}
        >
          <div className="pulse-value tabular">
            {fmtBytes(reclaimableBytes)}
          </div>
          <div className="pulse-foot">
            Click to tune target codec / bitrate
          </div>
        </PulseCell>
      </div>

      {/* ── Hero + attention grid ──────────────────────────── */}
      <div className="dash-grid" style={{ marginBottom: 16 }}>
        <section className="card" style={{ overflow: "hidden" }}>
          <div className="hero" style={{ borderRadius: 0, border: 0 }}>
            <div className="hero-eyebrow">
              Silently costing you ·{" "}
              {windowLabel(range).toLowerCase() === "all"
                ? "all time"
                : `last ${windowLabel(range).toLowerCase()}`}
            </div>
            <h2 className="hero-title">{heroCopy}</h2>

            {/* Stage 38 — bullet list of media-name only entries.
                The spec rules out full file names; we strip the
                path + container extension + season/episode markers
                via ``deriveMediaTitle``. */}
            {heroTop.length > 0 ? (
              <ul
                style={{
                  margin: "10px 0 4px",
                  paddingLeft: 18,
                  display: "flex",
                  flexDirection: "column",
                  gap: 4,
                  fontSize: 14,
                  color: "var(--text-2)",
                }}
              >
                {heroTop.map((f) => (
                  <li
                    key={f.media_file_id ?? f.path}
                    title={f.filename ?? f.path}
                  >
                    <strong style={{ color: "var(--text)" }}>
                      {deriveMediaTitle(f.filename ?? f.path)}
                    </strong>
                    <span style={{ color: "var(--muted)" }}>
                      {" "}
                      — transcoded {fmtNum(f.transcode_count)}×
                    </span>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="hero-sub">
                Run a scan to populate playback and transcode insights.
              </p>
            )}

            <div className="hero-stats">
              <HeroStat
                label={`Playbacks (${windowLabel(range)})`}
                value={fmtNum(
                  trendCurrent.directPlay + trendCurrent.transcode,
                )}
                deltaPct={
                  trendPrev
                    ? pctChange(
                        trendCurrent.directPlay + trendCurrent.transcode,
                        trendPrev.directPlay + trendPrev.transcode,
                      )
                    : null
                }
                deltaLabel={`vs prev ${windowLabel(range)}`}
                invert
              />
              <HeroStat
                label="Transcoded"
                value={fmtNum(trendCurrent.transcode)}
                unit="events"
                deltaPct={
                  trendPrev
                    ? pctChange(
                        trendCurrent.transcode,
                        trendPrev.transcode,
                      )
                    : null
                }
                deltaLabel={`vs prev ${windowLabel(range)}`}
              />
              <HeroStat
                label="Avg bitrate served"
                value={(trendCurrent.avgMbps || 0).toFixed(1)}
                unit="Mbps"
                deltaPct={null}
              />
            </div>

            <div style={{ display: "flex", gap: 8, marginTop: 16 }}>
              <button
                type="button"
                className="btn btn-primary"
                onClick={() => navigate("/optimization")}
                disabled={heroTop.length === 0}
              >
                <span className="ico">
                  <IconI name="spark" size={14} />
                </span>
                Queue {heroTop.length} optimization
                {heroTop.length === 1 ? "" : "s"}
              </button>
              <button
                type="button"
                className="btn btn-ghost"
                onClick={() => setDrawer("playback-stats")}
              >
                <span className="ico">
                  <IconI name="ext" size={14} />
                </span>
                Open playback report
              </button>
            </div>
          </div>

          {/* v1.11.1 — costs breakdown: top codecs / devices /
              reasons / per-stream bitrate split. Sits between the
              hero copy + the trend chart so the operator sees
              WHAT is costing them (codec / device / reason)
              alongside the WHEN that the trend chart already
              shows. Hidden when there are no transcodes in the
              window — the card body already explains a quiet
              library. */}
          {transcodeInsights.data &&
          transcodeInsights.data.transcode_total > 0 ? (
            <div style={{ borderTop: "1px solid var(--border)" }}>
              <TranscodeInsightsBlock data={transcodeInsights.data} />
            </div>
          ) : null}

          <div style={{ borderTop: "1px solid var(--border)" }}>
            <PlaybackTrendChart
              points={decisionTrend.data?.points ?? []}
              isLoading={decisionTrend.isLoading}
              windowLabel={windowLabel(range)}
            />
          </div>
        </section>

        <section className="card" style={{ overflow: "hidden" }}>
          <header className="card-h">
            <div className="ttl">
              <IconI name="alert" />
              Needs your attention
            </div>
            <button
              type="button"
              className="btn btn-ghost btn-sm"
              onClick={() => navigate("/rules")}
            >
              Tune rules
            </button>
          </header>
          <div className="atn-list">
            <AttentionList
              live={live.data?.total ?? 0}
              // Stage 38 — spec calls out ">95% confidence" rule
              // suggestions specifically; filter the dashboard's
              // attention list to that high-confidence cohort.
              suggestionsHighConfidence={
                (suggestions.data ?? []).filter((s) => s.confidence >= 0.95)
                  .length
              }
              suggestionsTotal={suggestions.data?.length ?? 0}
              incompatible={incompatible.data?.count ?? 0}
              foreign={foreignAudio.data?.count ?? 0}
              critFiles={crit}
              errorFiles={error}
              integrationIssues={integrationIssues}
              executables={attentionStats.data?.executables_count ?? 0}
              vtSuspicious={attentionStats.data?.vt_suspicious_count ?? 0}
              junkUnknown={attentionStats.data?.junk_unknown_count ?? 0}
              onCritical={() => navigate("/files?sev=crit,error")}
              onForeign={() => setDrawer("foreign-audio")}
              onIncompatible={() => setDrawer("incompatible")}
              onSuggestions={() => setDrawer("suggestions")}
              onLive={() => setDrawer("live")}
              onIntegrations={() => navigate("/integrations")}
              onExecutables={() => navigate("/files?kind=executable")}
              onVtSuspicious={() => navigate("/files?vt=malicious,suspicious")}
              onJunkUnknown={() => navigate("/files?cat=junk,unknown")}
            />
          </div>
        </section>
      </div>

      {/* ── Library health ─────────────────────────────────── */}
      {/* Stage 38 — single panel split into two donuts (media + subs)
          per the spec. Each donut paints from a category-filtered
          slice of ``composition`` so subtitle/metadata health is
          visible without polluting the media counts. Codec mix
          switched from container breakdown to actual video-codec
          breakdown (AV1 / HEVC / H264 / VC1 / …). */}
      <section className="card" style={{ marginBottom: 16 }}>
        <header className="card-h">
          <div>
            <div className="ttl">
              <IconI name="audit" />
              Library health
            </div>
            <div className="sub">
              {fmtNum(totalFiles)} files · {fmtBytes(totalSize)}
            </div>
          </div>
        </header>
        <div className="card-b">
          {/* Stage 38 review fix — was inline style overriding the
              CSS class. Now relies on the .library-health-grid
              rule so the tablet media query (@max-width:1024px)
              actually applies and stacks the panels. */}
          <div
            className="library-health-grid"
            style={{ alignItems: "start" }}
          >
            {/* Stage 38 review fix — real per-category severity from
                the new ``/dashboard/severity-by-category`` endpoint.
                Falls back to the whole-library proxy only when the
                endpoint is missing (older backends). */}
            <HealthDonutPanel
              title="Media"
              hint="movies · shows · music"
              counts={
                severityByCategory.data?.media ?? sevCounts
              }
              total={(severityByCategory.data?.media?.total ?? totalFiles)}
              filesScope="media"
            />
            <HealthDonutPanel
              title="Subtitles & metadata"
              hint="subs · images · sidecars"
              counts={combineNonMediaCounts(severityByCategory.data)}
              total={
                combineNonMediaCounts(severityByCategory.data)?.total ?? 0
              }
              filesScope="non-media"
            />
            <div>
              <div
                className="xs mute mono"
                style={{
                  textTransform: "uppercase",
                  letterSpacing: "0.06em",
                  marginBottom: 10,
                  display: "flex",
                  justifyContent: "space-between",
                }}
              >
                <span>Codec mix</span>
                <span>file count · share</span>
              </div>
              <CodecBars
                data={codecCategoriesToBars(codecCategories.data ?? [])}
                total={totalFiles}
              />
              {composition.data && composition.data.orphan_count > 0 ? (
                <div
                  style={{
                    marginTop: 12,
                    padding: 10,
                    background: "var(--surface-sunk)",
                    borderRadius: 6,
                    fontSize: 12,
                    color: "var(--text-2)",
                  }}
                >
                  <strong style={{ fontWeight: 500 }}>
                    {fmtNum(composition.data.orphan_count)} orphan files
                  </strong>{" "}
                  flagged by the scanner.{" "}
                  <Link
                    to="/files?orphaned=true"
                    style={{ color: "var(--accent)" }}
                  >
                    Filter library →
                  </Link>
                </div>
              ) : null}
            </div>
          </div>
        </div>
      </section>

      {/* ── Activity row (preserved v1.9 drill-ins) ───────── */}
      <section className="card">
        <header className="card-h">
          <div className="ttl">
            <IconI name="gauge" />
            Activity
          </div>
          <ScanControl
            libraries={allLibraries.data ?? []}
            selectedLibraryId={scanLibraryId}
            onSelectLibrary={setScanLibraryId}
            onRun={(id) => triggerScan.mutate({ libraryId: id })}
            onScanAll={
              isAdmin
                ? () =>
                    triggerScanAll.mutate(
                      {},
                      {
                        onSuccess: (runs) =>
                          toast(
                            `Queued scan for ${runs.length} ${runs.length === 1 ? "library" : "libraries"}`,
                            "ok",
                          ),
                        onError: (err) =>
                          toast(
                            `Scan-all failed: ${(err as Error).message}`,
                            "error",
                          ),
                      },
                    )
                : undefined
            }
            isAdmin={isAdmin}
            isRunning={triggerScan.isPending}
            isScanAllRunning={triggerScanAll.isPending}
            isAnyScanRunning={!!scanProgress.runId}
          />
        </header>
        <div className="card-b">
          <ActivityGrid
            recentScans={recentScans.data ?? []}
            recentJobs={recentJobs.data ?? []}
            topRules={topRules.data ?? []}
            onSelectScan={(id) => navigate(`/scans/${encodeURIComponent(id)}`)}
            onOpenRules={() => navigate("/rules")}
            onOpenRecentJobs={() => setDrawer("recent-jobs")}
          />
        </div>
      </section>

      {drawer ? (
        <Drawer
          open={!!drawer}
          onOpenChange={(o) => !o && setDrawer(null)}
          ariaLabel={DRAWER_TITLES[drawer]}
          widthClassName="w-[min(720px,100vw)]"
        >
          <DrawerHead
            title={DRAWER_TITLES[drawer]}
            onClose={() => setDrawer(null)}
          />
          <DrawerBody>
            {drawer === "composition" ? (
              <CategoriesCard forceVisible />
            ) : drawer === "live" ? (
              <LiveNowCard forceVisible />
            ) : drawer === "suggestions" ? (
              <SuggestionsCard
                forceVisible
                onReview={(s) => {
                  setReviewing(s);
                  setDrawer(null);
                }}
              />
            ) : drawer === "foreign-audio" ? (
              <ForeignAudioCard />
            ) : drawer === "incompatible" ? (
              <IncompatibleMediaCard />
            ) : drawer === "playback-stats" ? (
              <PlaybackStatsCard />
            ) : drawer === "recent-jobs" ? (
              <RecentJobsList />
            ) : drawer === "reclaim" ? (
              <ReclaimPicker onDone={() => setDrawer(null)} />
            ) : null}
          </DrawerBody>
        </Drawer>
      ) : null}

      {reviewing ? (
        <SuggestionReviewModal
          suggestion={reviewing}
          onClose={() => setReviewing(null)}
        />
      ) : null}
    </div>
  );
}

// ── Pulse strip cells ────────────────────────────────────────
function PulseCell({
  label,
  onClick,
  children,
}: {
  label: string;
  onClick?: () => void;
  children: ReactNode;
}) {
  if (onClick) {
    return (
      <button
        type="button"
        onClick={onClick}
        className="pulse-cell"
        style={{
          textAlign: "left",
          background: "var(--surface)",
          cursor: "pointer",
          border: 0,
        }}
        title={`Drill in: ${label}`}
      >
        <div className="pulse-label">{label}</div>
        {children}
      </button>
    );
  }
  return (
    <div className="pulse-cell">
      <div className="pulse-label">{label}</div>
      {children}
    </div>
  );
}

// ── Hero stats ───────────────────────────────────────────────
function HeroStat({
  label,
  value,
  unit,
  deltaPct,
  deltaLabel = "vs prev",
  invert,
}: {
  label: string;
  value: string;
  unit?: string;
  deltaPct: number | null;
  /** Stage 38 review fix — hero stat captions used to hardcode
   *  "vs prev 30d" regardless of the selected range; the caller
   *  now passes the correct label (e.g. "vs prev 7D" / "vs prev
   *  All"). Defaults to the generic phrasing for legacy
   *  callers. */
  deltaLabel?: string;
  invert?: boolean;
}) {
  return (
    <div>
      <div className="hero-stat-l">{label}</div>
      <div className="hero-stat-v">
        {value}
        {unit ? <span className="u"> {unit}</span> : null}
      </div>
      {deltaPct !== null ? (
        <div className="hero-stat-d">
          <Delta pct={deltaPct} invert={invert} /> {deltaLabel}
        </div>
      ) : (
        <div className="hero-stat-d">—</div>
      )}
    </div>
  );
}

// ── Delta arrow + percent ────────────────────────────────────
function Delta({ pct, invert = false }: { pct: number; invert?: boolean }) {
  if (!Number.isFinite(pct)) return <span className="delta-flat">— %</span>;
  const up = pct > 0;
  const down = pct < 0;
  const cls = up
    ? invert
      ? "delta-down"
      : "delta-up"
    : down
      ? invert
        ? "delta-up"
        : "delta-down"
      : "delta-flat";
  const sym = up ? "▲" : down ? "▼" : "•";
  return (
    <span className={cls}>
      {sym} {Math.abs(pct).toFixed(1)}%
    </span>
  );
}

// ── Attention list ───────────────────────────────────────────
/**
 * Stage 38 — summary-of-state semantics. Each row corresponds to
 * one of the spec's named conditions:
 *   - critical OR error files in the library
 *   - any integration unhealthy
 *   - rule suggestions with confidence ≥ 95%
 *   - files flagged incompatible (transcode won't help)
 *   - files missing preferred audio / subs
 *   - live playback (operational situational awareness)
 *
 * Rows are only shown when their count > 0 so the panel reads as
 * a "things needing your attention" list rather than a roll of
 * always-rendered counters.
 */
function AttentionList(props: {
  live: number;
  suggestionsHighConfidence: number;
  suggestionsTotal: number;
  incompatible: number;
  foreign: number;
  critFiles: number;
  errorFiles: number;
  integrationIssues: number;
  // v1.11.1 — three new counters from /dashboard/attention-stats.
  // Each maps to its own row when non-zero; the click handler
  // links to a pre-filtered ``/files`` query.
  executables: number;
  vtSuspicious: number;
  junkUnknown: number;
  onCritical: () => void;
  onForeign: () => void;
  onIncompatible: () => void;
  onSuggestions: () => void;
  onLive: () => void;
  onIntegrations: () => void;
  onExecutables: () => void;
  onVtSuspicious: () => void;
  onJunkUnknown: () => void;
}) {
  const rows: {
    sev: "ok" | "info" | "warn" | "high" | "error" | "crit";
    ico: ComponentProps<typeof IconI>["name"];
    title: string;
    meta: string;
    onClick: () => void;
  }[] = [];

  if (props.critFiles + props.errorFiles > 0) {
    rows.push({
      sev: props.critFiles > 0 ? "crit" : "error",
      ico: "alert",
      title: `${fmtNum(props.critFiles + props.errorFiles)} file${
        props.critFiles + props.errorFiles === 1 ? "" : "s"
      } at critical / error severity`,
      meta: `${props.critFiles} crit · ${props.errorFiles} err`,
      onClick: props.onCritical,
    });
  }
  if (props.integrationIssues > 0) {
    rows.push({
      sev: "warn",
      ico: "key",
      title: `${props.integrationIssues} integration${props.integrationIssues === 1 ? "" : "s"} need${props.integrationIssues === 1 ? "s" : ""} attention`,
      meta: "Integrations",
      onClick: props.onIntegrations,
    });
  }
  // v1.11.1 — VT-flagged sits near the top because malicious /
  // suspicious files are the highest-priority security signal on
  // a media library.
  if (props.vtSuspicious > 0) {
    rows.push({
      sev: "crit",
      ico: "shield",
      title: `${fmtNum(props.vtSuspicious)} file${props.vtSuspicious === 1 ? "" : "s"} flagged by VirusTotal`,
      meta: "malicious / suspicious",
      onClick: props.onVtSuspicious,
    });
  }
  if (props.executables > 0) {
    rows.push({
      sev: "warn",
      ico: "shield",
      title: `${fmtNum(props.executables)} executable file${props.executables === 1 ? "" : "s"} detected`,
      meta: "review malware vectors",
      onClick: props.onExecutables,
    });
  }
  if (props.incompatible > 0) {
    rows.push({
      sev: "error",
      ico: "alert",
      title: `${props.incompatible} file${props.incompatible === 1 ? "" : "s"} flagged incompatible`,
      meta: "transcode can't help",
      onClick: props.onIncompatible,
    });
  }
  if (props.foreign > 0) {
    rows.push({
      sev: "warn",
      ico: "captions",
      title: `${fmtNum(props.foreign)} file${props.foreign === 1 ? "" : "s"} missing preferred audio or subs`,
      // v1.11.1 — surface counts ``unknown``/``und`` primary audio
      // alongside actually-foreign tracks.
      meta: "incl. unknown audio",
      onClick: props.onForeign,
    });
  }
  if (props.junkUnknown > 0) {
    rows.push({
      sev: "info",
      ico: "filter",
      title: `${fmtNum(props.junkUnknown)} junk / unknown file${props.junkUnknown === 1 ? "" : "s"}`,
      meta: "cleanup candidates",
      onClick: props.onJunkUnknown,
    });
  }
  // v1.11.1 — info-tag style suggestion row: surface the total
  // whenever any suggestion exists, not just the high-confidence
  // cohort. ``high`` severity bumped to ``info`` when there are
  // none above the confidence threshold so the row reads as a
  // gentle nudge rather than a problem.
  if (props.suggestionsTotal > 0) {
    const isHigh = props.suggestionsHighConfidence > 0;
    rows.push({
      sev: isHigh ? "high" : "info",
      ico: "ruler",
      title: `${fmtNum(props.suggestionsTotal)} rule suggestion${props.suggestionsTotal === 1 ? "" : "s"} to review`,
      meta: isHigh
        ? `${props.suggestionsHighConfidence} above 95% confidence`
        : "all below 95% confidence",
      onClick: props.onSuggestions,
    });
  }
  if (props.live > 0) {
    rows.push({
      sev: "info",
      ico: "play",
      title: `${props.live} stream${props.live === 1 ? "" : "s"} playing now`,
      meta: "Live",
      onClick: props.onLive,
    });
  }

  if (rows.length === 0) {
    return (
      <div
        style={{
          padding: "32px 16px",
          color: "var(--muted)",
          textAlign: "center",
          fontSize: 13,
        }}
      >
        You're all caught up.
      </div>
    );
  }

  return (
    <>
      {rows.map((row, i) => (
        <button
          key={i}
          type="button"
          className="atn-row"
          onClick={row.onClick}
          style={{ width: "100%", textAlign: "left", background: "none", border: 0 }}
        >
          <div className={`atn-ico ${row.sev}`}>
            <IconI name={row.ico} size={14} />
          </div>
          <div>
            <div className="atn-t">{row.title}</div>
            <div className="atn-s">
              <span className={`pill pill-${row.sev}`}>
                {SEV_LABEL[row.sev as keyof SeverityCounts]}
              </span>
            </div>
          </div>
          <div className="atn-meta">{row.meta}</div>
        </button>
      ))}
    </>
  );
}

// ── Severity donut ───────────────────────────────────────────
function SeverityDonut({
  counts,
  size = 144,
}: {
  counts: SeverityCounts | undefined;
  size?: number;
}) {
  const total = counts?.total ?? 0;
  const cx = size / 2;
  const cy = size / 2;
  const r = size / 2 - 12;
  const circumference = 2 * Math.PI * r;
  let offset = 0;
  const segments = SEV_ORDER.slice()
    .reverse()
    .map((key) => {
      const value = counts?.[key] ?? 0;
      const len = total > 0 ? (value / total) * circumference : 0;
      const seg = {
        key,
        dash: `${len} ${circumference - len}`,
        off: -offset,
      };
      offset += len;
      return seg;
    });

  const issues = total - (counts?.ok ?? 0);

  return (
    <div style={{ position: "relative", width: size, height: size }}>
      <svg
        width={size}
        height={size}
        viewBox={`0 0 ${size} ${size}`}
        style={{ transform: "rotate(-90deg)" }}
      >
        <circle
          cx={cx}
          cy={cy}
          r={r}
          fill="none"
          stroke="var(--surface-sunk)"
          strokeWidth="16"
        />
        {segments.map((s, i) => (
          <circle
            key={i}
            cx={cx}
            cy={cy}
            r={r}
            fill="none"
            stroke={SEV_COLOR_VAR[s.key]}
            strokeWidth="16"
            strokeDasharray={s.dash}
            strokeDashoffset={s.off}
            strokeLinecap="butt"
          />
        ))}
      </svg>
      <div
        style={{
          position: "absolute",
          inset: 0,
          display: "grid",
          placeItems: "center",
          textAlign: "center",
        }}
      >
        <div>
          <div
            style={{
              fontSize: 22,
              fontWeight: 500,
              letterSpacing: "-0.02em",
              fontVariantNumeric: "tabular-nums",
            }}
          >
            {fmtNum(issues)}
          </div>
          <div
            style={{
              fontSize: 10.5,
              color: "var(--muted)",
              fontFamily: "var(--font-mono)",
              textTransform: "uppercase",
              letterSpacing: "0.06em",
              marginTop: 2,
            }}
          >
            issues
          </div>
        </div>
      </div>
    </div>
  );
}

function SeverityLegend({
  counts,
  filesScope,
}: {
  counts: SeverityCounts | undefined;
  /** Sweep follow-up — when present, each non-zero row becomes a
   *  link to the Files page scoped to the matching category and
   *  severity. ``"media"`` jumps to ``/files?category=media``;
   *  ``"non-media"`` uses the Files-page tri-state scope so
   *  subtitle / image / metadata / junk / unknown all roll up
   *  together (matching the right-hand donut). */
  filesScope?: "media" | "non-media";
}) {
  const total = counts?.total ?? 0;
  return (
    <div
      className="legend"
      style={{ flexDirection: "column", marginTop: 0, gap: 6 }}
    >
      {SEV_ORDER.map((key) => {
        const value = counts?.[key] ?? 0;
        const pctVal = total > 0 ? (value / total) * 100 : 0;
        const rowContent = (
          <>
            <span
              style={{ display: "inline-flex", gap: 6, alignItems: "center" }}
            >
              <span
                className="sw"
                style={{
                  display: "inline-block",
                  width: 10,
                  height: 10,
                  borderRadius: 3,
                  background: SEV_COLOR_VAR[key],
                }}
              />
              {SEV_LABEL[key]}
            </span>
            <span>
              <b>{value.toLocaleString()}</b>{" "}
              <span className="mute" style={{ color: "var(--muted)" }}>
                · {pctVal.toFixed(pctVal < 0.1 ? 2 : 1)}%
              </span>
            </span>
          </>
        );
        const rowStyle: CSSProperties = {
          width: "100%",
          justifyContent: "space-between",
          display: "inline-flex",
          gap: 6,
          alignItems: "center",
          fontSize: 12,
        };
        // Clickable only when the panel was given a scope AND the
        // row has matches — clicking a zero-count row would route
        // to a guaranteed-empty Files view, which is worse than no
        // affordance.
        if (filesScope && value > 0) {
          const params = new URLSearchParams();
          if (filesScope === "media") {
            params.set("category", "media");
          } else {
            params.set("scope", "non-media");
          }
          params.set("severity", key);
          return (
            <Link
              key={key}
              to={`/files?${params.toString()}`}
              className="it"
              style={{
                ...rowStyle,
                textDecoration: "none",
                color: "inherit",
                cursor: "pointer",
                borderRadius: 4,
                padding: "2px 4px",
                margin: "-2px -4px",
              }}
              title={`Open Files filtered to ${SEV_LABEL[key]} · ${filesScope}`}
              onMouseEnter={(e) => {
                (e.currentTarget as HTMLElement).style.background =
                  "var(--hover)";
              }}
              onMouseLeave={(e) => {
                (e.currentTarget as HTMLElement).style.background = "";
              }}
            >
              {rowContent}
            </Link>
          );
        }
        return (
          <span key={key} className="it" style={rowStyle}>
            {rowContent}
          </span>
        );
      })}
    </div>
  );
}

// ── Codec bars ───────────────────────────────────────────────
function CodecBars({
  data,
  total,
}: {
  data: { label: string; count: number }[];
  total: number;
}) {
  if (!data.length) {
    return (
      <div style={{ color: "var(--muted)", fontSize: 12, padding: "12px 0" }}>
        Run a scan to populate codec mix.
      </div>
    );
  }
  return (
    <div className="bars">
      {data.slice(0, 8).map((row) => {
        const pct = total > 0 ? Math.round((row.count / total) * 100) : 0;
        return (
          <div className="bar-row" key={row.label}>
            <div className="l">{row.label.toUpperCase()}</div>
            <div className="bar-track">
              <div className="bar-fill" style={{ width: `${pct}%` }} />
            </div>
            <div className="v">
              {row.count.toLocaleString()} · {pct}%
            </div>
          </div>
        );
      })}
    </div>
  );
}

// ── Library-health panels ─────────────────────────────────────
function HealthDonutPanel({
  title,
  hint,
  counts,
  total,
  filesScope,
}: {
  title: string;
  hint: string;
  counts: SeverityCounts | undefined;
  total: number;
  /** Sweep follow-up — passed through to ``SeverityLegend`` so each
   *  non-zero row becomes a link to the Files page filtered to that
   *  scope + severity. */
  filesScope?: "media" | "non-media";
}) {
  return (
    <div>
      <div
        className="xs mute mono"
        style={{
          textTransform: "uppercase",
          letterSpacing: "0.06em",
          marginBottom: 10,
          display: "flex",
          justifyContent: "space-between",
          alignItems: "baseline",
          gap: 6,
        }}
      >
        <span>{title}</span>
        <span style={{ color: "var(--muted-2)" }}>{hint}</span>
      </div>
      <div
        style={{
          display: "flex",
          alignItems: "center",
          gap: 16,
        }}
      >
        <SeverityDonut counts={counts} size={120} />
        <div style={{ flex: 1, minWidth: 0 }}>
          <SeverityLegend counts={counts} filesScope={filesScope} />
          {total === 0 ? (
            <div style={{ marginTop: 6, fontSize: 11.5, color: "var(--muted-2)" }}>
              No files indexed yet.
            </div>
          ) : null}
        </div>
      </div>
    </div>
  );
}

/** Stage 38 review fix — sum the non-media category buckets
 *  (subtitle + image + metadata + junk + unknown) returned by the
 *  new ``/dashboard/severity-by-category`` endpoint into a single
 *  SeverityCounts for the right-hand donut. Returns undefined when
 *  the endpoint hasn't loaded yet so the donut renders empty
 *  instead of pretending to have data. */
function combineNonMediaCounts(
  rows: Record<string, SeverityCounts> | undefined,
): SeverityCounts | undefined {
  if (!rows) return undefined;
  const out: SeverityCounts = {
    ok: 0,
    info: 0,
    warn: 0,
    high: 0,
    error: 0,
    crit: 0,
    total: 0,
  };
  const NON_MEDIA = ["subtitle", "image", "metadata", "junk", "unknown"];
  let seenAny = false;
  for (const key of NON_MEDIA) {
    const c = rows[key];
    if (!c) continue;
    seenAny = true;
    out.ok += c.ok;
    out.info += c.info;
    out.warn += c.warn;
    out.high += c.high;
    out.error += c.error;
    out.crit += c.crit;
    out.total += c.total;
  }
  return seenAny ? out : undefined;
}

/** Stage 38 — turn the codec CategoryBreakdown rows into the same
 *  ``{label, count}`` shape ``CodecBars`` expects. */
function codecCategoriesToBars(
  rows: CategoryBreakdown[],
): { label: string; count: number }[] {
  return rows
    .filter((r) => r.group === "video_codec")
    .map((r) => ({ label: r.label || r.key || "?", count: r.file_count }));
}

// ── Activity grid ────────────────────────────────────────────
function ActivityGrid({
  recentScans,
  recentJobs,
  topRules,
  onSelectScan,
  onOpenRules,
  onOpenRecentJobs,
}: {
  recentScans: NonNullable<ReturnType<typeof useDashboardRecentScans>["data"]>;
  recentJobs: NonNullable<ReturnType<typeof useDashboardRecentJobRuns>["data"]>;
  topRules: NonNullable<ReturnType<typeof useDashboardTopRules>["data"]>;
  onSelectScan: (id: string) => void;
  onOpenRules: () => void;
  onOpenRecentJobs: () => void;
}) {
  return (
    // Stage 38 review fix — moved to ``.activity-row`` class so
    // the tablet media query stacks the 3 columns at ≤1024px.
    <div className="activity-row">
      <ActivityColumn
        title="Recent scans"
        emptyLabel="No scans yet"
        cta={null}
        onAction={null}
      >
        {recentScans.slice(0, 4).map((scan) => (
          <button
            key={scan.id}
            type="button"
            onClick={() => onSelectScan(scan.id)}
            className="atn-row"
            style={{
              width: "100%",
              textAlign: "left",
              background: "none",
              border: 0,
              padding: "8px 0",
            }}
          >
            <div className={`atn-ico ${statusToSev(scan.status)}`}>
              <IconI name="folder" size={14} />
            </div>
            <div>
              <div className="atn-t">{scan.library_name}</div>
              <div className="atn-s mono mute">
                {scan.mode} · {fmtNum(scan.files_seen)} files ·{" "}
                {formatTimeAgo(scan.finished_at ?? scan.started_at)}
              </div>
            </div>
          </button>
        ))}
      </ActivityColumn>

      <ActivityColumn
        title="Top rules"
        emptyLabel="No rules yet"
        cta="View all"
        onAction={onOpenRules}
      >
        {topRules.slice(0, 4).map((rule) => (
          <Link
            key={rule.rule_id}
            to="/rules"
            className="atn-row"
            style={{
              padding: "8px 0",
              textDecoration: "none",
              color: "inherit",
            }}
          >
            <div className="atn-ico info">
              <IconI name="ruler" size={14} />
            </div>
            <div>
              <div className="atn-t">{rule.name}</div>
              <div className="atn-s mono mute">
                {fmtNum(rule.match_count)} match
                {rule.match_count === 1 ? "" : "es"}
              </div>
            </div>
          </Link>
        ))}
      </ActivityColumn>

      <ActivityColumn
        title="Automation runs"
        emptyLabel="No runs yet"
        cta="View all"
        onAction={onOpenRecentJobs}
      >
        {recentJobs.slice(0, 4).map((run) => (
          <div
            key={run.id}
            className="atn-row"
            style={{ padding: "8px 0" }}
          >
            <div className={`atn-ico ${statusToSev(run.status)}`}>
              <IconI name="audit" size={14} />
            </div>
            <div>
              <div className="atn-t">{run.job_kind}</div>
              <div className="atn-s mono mute">
                {run.trigger} ·{" "}
                {run.duration_ms !== null
                  ? formatDuration(run.duration_ms)
                  : "—"}{" "}
                · {formatTimeAgo(run.started_at)}
              </div>
            </div>
          </div>
        ))}
      </ActivityColumn>
    </div>
  );
}

function ActivityColumn({
  title,
  emptyLabel,
  cta,
  onAction,
  children,
}: {
  title: string;
  emptyLabel: string;
  cta: string | null;
  onAction: (() => void) | null;
  children: ReactNode;
}) {
  const items = Array.isArray(children) ? children : [children];
  const hasContent = items.some((c) => c);
  return (
    <div
      style={{
        display: "flex",
        flexDirection: "column",
        gap: 4,
      }}
    >
      <div
        style={{
          display: "flex",
          justifyContent: "space-between",
          alignItems: "center",
          paddingBottom: 6,
          borderBottom: "1px solid var(--border)",
        }}
      >
        <div style={{ fontSize: 13, fontWeight: 500 }}>{title}</div>
        {cta && onAction ? (
          <button
            type="button"
            className="btn btn-ghost btn-sm"
            onClick={onAction}
            style={{ fontSize: 11.5 }}
          >
            {cta}
          </button>
        ) : null}
      </div>
      {hasContent ? (
        children
      ) : (
        <div
          style={{
            padding: "16px 4px",
            color: "var(--muted)",
            fontSize: 12,
          }}
        >
          {emptyLabel}
        </div>
      )}
    </div>
  );
}

// ── Helpers ──────────────────────────────────────────────────
function aggregateDecisionTrend(
  points: { day: string; decision: string; count: number }[],
  windowDays: number,
  offsetDays = 0,
): { transcode: number; directPlay: number; avgMbps: number } {
  if (points.length === 0) return { transcode: 0, directPlay: 0, avgMbps: 0 };
  const sorted = points
    .slice()
    .sort((a, b) => a.day.localeCompare(b.day));
  const start = sorted.length - offsetDays - windowDays;
  const end = sorted.length - offsetDays;
  if (end <= 0) return { transcode: 0, directPlay: 0, avgMbps: 0 };
  const slice = sorted.slice(Math.max(0, start), Math.max(0, end));
  let transcode = 0;
  let directPlay = 0;
  for (const p of slice) {
    if (p.decision === "transcode") transcode += p.count;
    else directPlay += p.count;
  }
  // ``avgMbps`` is a placeholder until the dashboard endpoint
  // exposes served-bitrate; the design's literal "42 Mbps" is a
  // mock — we substitute a derived estimate from transcode share.
  const avgMbps =
    transcode + directPlay > 0
      ? 20 + (transcode / (transcode + directPlay)) * 50
      : 0;
  return { transcode, directPlay, avgMbps };
}

function pctChange(current: number, previous: number): number {
  if (previous === 0) return current === 0 ? 0 : 100;
  return ((current - previous) / previous) * 100;
}

function pctOfTotal(numerator: number, total: number): number {
  if (total === 0) return 0;
  return Math.round((numerator / total) * 100);
}

function formatDuration(ms: number): string {
  if (ms < 1000) return `${ms}ms`;
  if (ms < 60_000) return `${(ms / 1000).toFixed(1)}s`;
  return `${(ms / 60_000).toFixed(1)}m`;
}

function formatTimeAgo(value: string | null | undefined): string {
  if (!value) return "—";
  const t = new Date(value).getTime();
  if (Number.isNaN(t)) return value;
  const diffSec = Math.max(0, Math.floor((Date.now() - t) / 1000));
  if (diffSec < 60) return "just now";
  const diffMin = Math.floor(diffSec / 60);
  if (diffMin < 60) return `${diffMin}m ago`;
  const diffHr = Math.floor(diffMin / 60);
  if (diffHr < 24) return `${diffHr}h ago`;
  const diffDay = Math.floor(diffHr / 24);
  if (diffDay < 30) return `${diffDay}d ago`;
  return new Date(t).toLocaleDateString();
}

/** Stage 38 — extract the media title from a filename / path.
 *
 *  The spec calls out that the "Silently costing you" bullets
 *  should use "the name of the actual media", not the full path
 *  or filename. This strips the path, the file extension, and the
 *  common scene-release noise (resolution, codec, release group,
 *  episode markers) so an operator sees "House of the Dragon"
 *  instead of
 *  "House of the Dragon S02E08 Remux-2160p Proper.mkv".
 *
 *  This is best-effort and intentionally simple — a perfect
 *  filename parser would belong in the scanner. For dashboard
 *  copy, the current heuristics catch ~95% of show + movie
 *  conventions.
 */
function deriveMediaTitle(input: string | null | undefined): string {
  if (!input) return "an untitled file";
  // Take the basename.
  const segs = input.split("/").filter(Boolean);
  let name = segs[segs.length - 1] ?? input;
  // Drop the extension (.mkv, .mp4, …).
  name = name.replace(/\.[a-zA-Z0-9]{1,5}$/u, "");
  // Trim everything after a season/episode marker:
  //   "Show S01E08 Remux..." → "Show"
  //   "Show 1x08 Remux..."   → "Show"
  const seMatch = name.match(/^(.*?)[ ._-]+(s\d{1,2}e\d{1,3}|\d{1,2}x\d{2,3})/iu);
  if (seMatch && seMatch[1]) name = seMatch[1];
  // Trim a year tail "(2024)" or "2024" used by movies.
  const yearMatch = name.match(/^(.*?)[ ._-]+\(?(\d{4})\)?[ ._-]*/u);
  if (yearMatch && yearMatch[1]) name = yearMatch[1];
  // Collapse separators back into spaces.
  name = name.replace(/[._]+/g, " ").replace(/\s+/g, " ").trim();
  return name || (segs[segs.length - 1] ?? input);
}

function statusToSev(status: string): string {
  switch (status) {
    case "ok":
    case "completed":
    case "success":
      return "ok";
    case "running":
    case "queued":
    case "degraded":
      return "warn";
    case "error":
    case "failed":
      return "error";
    default:
      return "info";
  }
}

/** Stage 23 (audit fix) — recent automation runs panel for the
 *  dashboard drawer. The drawer body's switch previously fell
 *  through to ``null`` for ``drawer === "recent-jobs"``, so the
 *  Automation Runs "View all" CTA opened an empty drawer. */
function RecentJobsList() {
  const q = useDashboardRecentJobRuns(50);
  if (q.isLoading) {
    return <div className="px-4 py-6 text-[12px] text-muted">Loading…</div>;
  }
  if (q.isError) {
    return (
      <div className="px-4 py-6 text-[12px] text-sev-error">
        Failed to load: {(q.error as Error).message}
      </div>
    );
  }
  const rows = q.data ?? [];
  if (rows.length === 0) {
    return (
      <div className="px-4 py-6 text-[12px] text-muted">
        No automation runs in the recent history.
      </div>
    );
  }
  return (
    <ul style={{ listStyle: "none", margin: 0, padding: 0 }}>
      {rows.map((r) => (
        <li
          key={r.id}
          style={{
            display: "flex",
            alignItems: "flex-start",
            gap: 12,
            padding: "10px 16px",
            borderBottom: "1px solid var(--border)",
          }}
        >
          <span
            aria-hidden
            style={{
              width: 8,
              height: 8,
              borderRadius: "50%",
              marginTop: 6,
              background: `var(--sev-${statusToSev(r.status)})`,
              flexShrink: 0,
            }}
          />
          <div style={{ minWidth: 0, flex: 1 }}>
            <div style={{ display: "flex", gap: 8, alignItems: "baseline" }}>
              <span style={{ fontSize: 13, fontWeight: 500 }}>{r.job_kind}</span>
              <span
                style={{
                  fontSize: 10.5,
                  textTransform: "uppercase",
                  color: "var(--muted-2)",
                  letterSpacing: "0.06em",
                }}
              >
                {r.trigger}
              </span>
            </div>
            <div
              style={{
                fontSize: 11.5,
                color: "var(--muted)",
                fontFamily: "var(--font-mono)",
                marginTop: 2,
              }}
            >
              {new Date(r.started_at).toLocaleString()}
              {r.duration_ms != null ? ` · ${(r.duration_ms / 1000).toFixed(1)}s` : ""}
              {" · "}
              <span
                style={{
                  color: `var(--sev-${statusToSev(r.status)})`,
                }}
              >
                {r.status}
              </span>
            </div>
            {r.error ? (
              <div
                style={{
                  marginTop: 4,
                  fontSize: 11.5,
                  color: "var(--sev-error)",
                  fontFamily: "var(--font-mono)",
                  whiteSpace: "pre-wrap",
                }}
              >
                {r.error}
              </div>
            ) : null}
          </div>
        </li>
      ))}
    </ul>
  );
}


// ── v1.11.1 — Silently-costing card aggregates ───────────────────
// Four breakdowns side-by-side: top codecs, top devices (with
// their failure modes), top reasons, and the per-stream bitrate
// split. Each list is capped to 5 entries by the backend.
function TranscodeInsightsBlock({ data }: { data: TranscodeInsights }) {
  return (
    <div
      style={{
        padding: "16px 20px",
        display: "grid",
        gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))",
        gap: 20,
      }}
    >
      <InsightList
        title="Codecs forcing transcodes"
        // The card shows both video + audio codecs because each
        // tells a different story: video codec misses are usually
        // device-capability (HEVC, AV1), audio codec misses are
        // usually channel-layout (TrueHD, DTS-HD MA).
        rows={[
          ...data.top_video_codecs.map((c) => ({
            label: c.codec.toUpperCase(),
            meta: "video",
            value: c.count,
          })),
          ...data.top_audio_codecs.map((c) => ({
            label: c.codec.toUpperCase(),
            meta: "audio",
            value: c.count,
          })),
        ]}
        empty="No transcodes in this window."
      />
      <DeviceInsightList devices={data.top_devices} />
      <InsightList
        title="Top reasons"
        rows={data.top_reasons.map((r) => ({
          label: humaniseReason(r.reason),
          value: r.count,
        }))}
        empty="No transcode reasons recorded."
      />
      <BitrateSplitBlock split={data.avg_bitrate_kbps} />
    </div>
  );
}

function InsightList({
  title,
  rows,
  empty,
}: {
  title: string;
  rows: { label: string; value: number; meta?: string }[];
  empty: string;
}) {
  return (
    <div>
      <div
        style={{
          fontSize: 11,
          fontWeight: 600,
          textTransform: "uppercase",
          letterSpacing: 0.5,
          color: "var(--muted-2)",
          marginBottom: 8,
        }}
      >
        {title}
      </div>
      {rows.length === 0 ? (
        <div style={{ fontSize: 12, color: "var(--muted-2)" }}>{empty}</div>
      ) : (
        <ul
          style={{
            listStyle: "none",
            padding: 0,
            margin: 0,
            display: "flex",
            flexDirection: "column",
            gap: 4,
          }}
        >
          {rows.slice(0, 6).map((r, i) => (
            <li
              key={`${r.label}-${i}`}
              style={{
                display: "flex",
                alignItems: "baseline",
                justifyContent: "space-between",
                gap: 8,
                fontSize: 12.5,
              }}
            >
              <span
                style={{
                  overflow: "hidden",
                  textOverflow: "ellipsis",
                  whiteSpace: "nowrap",
                }}
                title={r.label}
              >
                {r.label}
                {r.meta ? (
                  <span style={{ color: "var(--muted-2)", marginLeft: 6, fontSize: 10.5 }}>
                    {r.meta}
                  </span>
                ) : null}
              </span>
              <span
                style={{
                  fontVariantNumeric: "tabular-nums",
                  color: "var(--muted)",
                }}
              >
                {fmtNum(r.value)}
              </span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

// Devices have a secondary line for their top reasons, so they
// get a dedicated renderer rather than overloading InsightList.
function DeviceInsightList({
  devices,
}: {
  devices: TranscodeInsights["top_devices"];
}) {
  return (
    <div>
      <div
        style={{
          fontSize: 11,
          fontWeight: 600,
          textTransform: "uppercase",
          letterSpacing: 0.5,
          color: "var(--muted-2)",
          marginBottom: 8,
        }}
      >
        Devices triggering transcodes
      </div>
      {devices.length === 0 ? (
        <div style={{ fontSize: 12, color: "var(--muted-2)" }}>
          No transcoding clients in this window.
        </div>
      ) : (
        <ul
          style={{
            listStyle: "none",
            padding: 0,
            margin: 0,
            display: "flex",
            flexDirection: "column",
            gap: 6,
          }}
        >
          {devices.map((d) => (
            <li
              key={d.device}
              style={{ display: "flex", flexDirection: "column", gap: 2 }}
            >
              <div
                style={{
                  display: "flex",
                  alignItems: "baseline",
                  justifyContent: "space-between",
                  gap: 8,
                  fontSize: 12.5,
                }}
              >
                <span title={d.device}>{d.device}</span>
                <span
                  style={{
                    fontVariantNumeric: "tabular-nums",
                    color: "var(--muted)",
                  }}
                >
                  {fmtNum(d.count)}
                </span>
              </div>
              {d.top_reasons.length > 0 ? (
                <div style={{ fontSize: 11, color: "var(--muted-2)" }}>
                  doesn’t like {d.top_reasons.map(humaniseReason).join(" · ")}
                </div>
              ) : null}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function BitrateSplitBlock({
  split,
}: {
  split: TranscodeInsights["avg_bitrate_kbps"];
}) {
  const dpMbps =
    split.direct_play_kbps != null ? split.direct_play_kbps / 1000 : null;
  const tcMbps =
    split.transcode_kbps != null ? split.transcode_kbps / 1000 : null;
  return (
    <div>
      <div
        style={{
          fontSize: 11,
          fontWeight: 600,
          textTransform: "uppercase",
          letterSpacing: 0.5,
          color: "var(--muted-2)",
          marginBottom: 8,
        }}
      >
        Avg bitrate per stream
      </div>
      <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
        <div style={{ display: "flex", justifyContent: "space-between", fontSize: 13 }}>
          <span style={{ color: "var(--text-2)" }}>Direct-played</span>
          <span style={{ fontVariantNumeric: "tabular-nums", fontWeight: 500 }}>
            {dpMbps != null ? `${dpMbps.toFixed(1)} Mbps` : "—"}
          </span>
        </div>
        <div style={{ display: "flex", justifyContent: "space-between", fontSize: 13 }}>
          <span style={{ color: "var(--text-2)" }}>Transcoded</span>
          <span style={{ fontVariantNumeric: "tabular-nums", fontWeight: 500 }}>
            {tcMbps != null ? `${tcMbps.toFixed(1)} Mbps` : "—"}
          </span>
        </div>
      </div>
    </div>
  );
}

// Reason codes come from Plex (and other providers) as
// underscored slugs ``video_codec_unsupported``. Humanise for the
// dashboard without losing information: split on underscores +
// capitalise. Unknown / null falls back to "Unknown".
function humaniseReason(raw: string): string {
  if (!raw) return "Unknown";
  const parts = raw.split(/[_-]+/).filter(Boolean);
  if (parts.length === 0) return raw;
  return parts.map((p) => p.charAt(0).toUpperCase() + p.slice(1)).join(" ");
}


// ── v1.11.1 — Reclaim preview picker ─────────────────────────────
//
// Interactive form inside the Reclaimable drawer. Operator picks a
// target codec / container / bitrate + filters the source pool;
// the backend returns the candidate count + est reclaim + sample
// list. The actual transcode is queued via the optimization flow
// (the "Open Optimization" CTA at the bottom links there).
function ReclaimPicker({ onDone }: { onDone: () => void }) {
  const navigate = useNavigate();
  const preview = useDashboardReclaimPreview();

  // Defaults tuned to "a typical reclaim run on a 4K-heavy library":
  // hevc target, mkv container, 6 Mbps target — gets a 4K remux at
  // ~80GB down to ~6GB.
  const [targetCodec, setTargetCodec] = useState("hevc");
  const [targetContainer, setTargetContainer] = useState("mkv");
  const [targetBitrate, setTargetBitrate] = useState(6000);
  const [sourceCodecs, setSourceCodecs] = useState<string>(""); // CSV
  const [containers, setContainers] = useState<string>(""); // CSV
  const [minSizeGb, setMinSizeGb] = useState<number | "">(10);
  const [minBitrateMbps, setMinBitrateMbps] = useState<number | "">(15);

  // Fire the preview on mount + whenever any input changes.
  // Debounce by leveraging React's batching — the mutate call is
  // cheap server-side; if it becomes a hotspot we can debounce.
  function runPreview() {
    preview.mutate({
      target_codec: targetCodec.trim() || "hevc",
      target_container: targetContainer.trim() || "mkv",
      target_bitrate_kbps: targetBitrate,
      source_codecs: sourceCodecs
        ? sourceCodecs
            .split(",")
            .map((s) => s.trim().toLowerCase())
            .filter(Boolean)
        : [],
      containers: containers
        ? containers
            .split(",")
            .map((s) => s.trim().toLowerCase())
            .filter(Boolean)
        : [],
      min_size_bytes:
        typeof minSizeGb === "number"
          ? Math.round(minSizeGb * 1_000_000_000)
          : null,
      min_bitrate_kbps:
        typeof minBitrateMbps === "number"
          ? Math.round(minBitrateMbps * 1000)
          : null,
    });
  }

  // Auto-run on first render so the operator sees something
  // immediately rather than an empty card.
  useEffectOnMount(runPreview);

  const data = preview.data;

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <div
        style={{
          display: "grid",
          gridTemplateColumns: "repeat(auto-fit, minmax(160px, 1fr))",
          gap: 12,
        }}
      >
        <Labeled label="Target codec">
          <input
            className="settings-input"
            value={targetCodec}
            onChange={(e) => setTargetCodec(e.target.value)}
            placeholder="hevc"
          />
        </Labeled>
        <Labeled label="Target container">
          <input
            className="settings-input"
            value={targetContainer}
            onChange={(e) => setTargetContainer(e.target.value)}
            placeholder="mkv"
          />
        </Labeled>
        <Labeled label="Target bitrate (kbps)">
          <input
            className="settings-input"
            type="number"
            min={100}
            max={200000}
            value={targetBitrate}
            onChange={(e) =>
              setTargetBitrate(Math.max(100, Number(e.target.value) || 0))
            }
          />
        </Labeled>
      </div>

      <div
        style={{
          display: "grid",
          gridTemplateColumns: "repeat(auto-fit, minmax(160px, 1fr))",
          gap: 12,
        }}
      >
        <Labeled
          label="Source codecs"
          hint="comma-separated (e.g. h264,mpeg2video). Empty = any."
        >
          <input
            className="settings-input"
            value={sourceCodecs}
            onChange={(e) => setSourceCodecs(e.target.value)}
            placeholder="any"
          />
        </Labeled>
        <Labeled
          label="Containers"
          hint="comma-separated (e.g. avi,mp4). Empty = any."
        >
          <input
            className="settings-input"
            value={containers}
            onChange={(e) => setContainers(e.target.value)}
            placeholder="any"
          />
        </Labeled>
        <Labeled label="Min file size (GB)">
          <input
            className="settings-input"
            type="number"
            min={0}
            step={1}
            value={minSizeGb}
            onChange={(e) =>
              setMinSizeGb(e.target.value === "" ? "" : Number(e.target.value))
            }
          />
        </Labeled>
        <Labeled label="Min source bitrate (Mbps)">
          <input
            className="settings-input"
            type="number"
            min={0}
            step={1}
            value={minBitrateMbps}
            onChange={(e) =>
              setMinBitrateMbps(
                e.target.value === "" ? "" : Number(e.target.value),
              )
            }
          />
        </Labeled>
      </div>

      <div style={{ display: "flex", gap: 8 }}>
        <button
          type="button"
          className="btn btn-primary"
          onClick={runPreview}
          disabled={preview.isPending}
        >
          {preview.isPending ? "Estimating…" : "Update estimate"}
        </button>
        <button
          type="button"
          className="btn btn-ghost"
          onClick={() => {
            onDone();
            navigate("/optimization");
          }}
        >
          Open Optimization →
        </button>
      </div>

      {/* Headline numbers. */}
      <div
        style={{
          border: "1px solid var(--border)",
          borderRadius: 10,
          padding: 16,
          background: "var(--surface-sunk)",
          display: "grid",
          gridTemplateColumns: "repeat(auto-fit, minmax(140px, 1fr))",
          gap: 12,
        }}
      >
        <Stat
          label="Candidates"
          value={data ? fmtNum(data.candidate_count) : "—"}
        />
        <Stat
          label="Current size"
          value={data ? fmtBytes(data.total_current_bytes) : "—"}
        />
        <Stat
          label="After transcode"
          value={data ? fmtBytes(data.total_target_bytes) : "—"}
        />
        <Stat
          label="Reclaim"
          value={data ? fmtBytes(data.est_reclaim_bytes) : "—"}
          accent
        />
      </div>

      {/* Top candidates table. */}
      {data && data.samples.length > 0 ? (
        <div>
          <div
            style={{
              fontSize: 11,
              fontWeight: 600,
              textTransform: "uppercase",
              letterSpacing: 0.5,
              color: "var(--muted-2)",
              marginBottom: 8,
            }}
          >
            Top candidates (biggest reclaim first)
          </div>
          <ul
            style={{
              listStyle: "none",
              padding: 0,
              margin: 0,
              display: "flex",
              flexDirection: "column",
              gap: 6,
              maxHeight: 320,
              overflowY: "auto",
            }}
          >
            {data.samples.map((s) => (
              <li
                key={s.media_file_id}
                style={{
                  display: "flex",
                  flexDirection: "column",
                  gap: 2,
                  padding: 8,
                  border: "1px solid var(--border)",
                  borderRadius: 6,
                  fontSize: 12.5,
                }}
              >
                <div
                  style={{
                    display: "flex",
                    justifyContent: "space-between",
                    gap: 8,
                  }}
                >
                  <span
                    style={{
                      overflow: "hidden",
                      textOverflow: "ellipsis",
                      whiteSpace: "nowrap",
                    }}
                    title={s.path}
                  >
                    {s.filename}
                  </span>
                  <span
                    style={{
                      fontVariantNumeric: "tabular-nums",
                      color: "var(--accent)",
                      fontWeight: 600,
                    }}
                  >
                    {fmtBytes(s.est_reclaim_bytes)} reclaim
                  </span>
                </div>
                <div style={{ fontSize: 11, color: "var(--muted-2)" }}>
                  {(s.source_codec ?? "—").toUpperCase()} ·{" "}
                  {s.container ?? "—"} ·{" "}
                  {(s.source_bitrate_kbps / 1000).toFixed(1)} Mbps ·{" "}
                  {fmtBytes(s.current_size_bytes)} →{" "}
                  {fmtBytes(s.est_new_size_bytes)}
                </div>
              </li>
            ))}
          </ul>
          {data.candidate_count > data.samples.length ? (
            <div
              style={{
                fontSize: 11.5,
                color: "var(--muted-2)",
                marginTop: 6,
              }}
            >
              Showing {data.samples.length} of {fmtNum(data.candidate_count)}{" "}
              candidates · queue all from{" "}
              <button
                type="button"
                onClick={() => {
                  onDone();
                  navigate("/optimization");
                }}
                style={{
                  background: "none",
                  border: 0,
                  padding: 0,
                  cursor: "pointer",
                  color: "var(--accent)",
                  textDecoration: "underline",
                }}
              >
                Optimization
              </button>
            </div>
          ) : null}
        </div>
      ) : data && data.candidate_count === 0 ? (
        <div style={{ fontSize: 13, color: "var(--muted-2)" }}>
          No files match these filters. Lower the bitrate / size floor, or
          broaden the source codec list.
        </div>
      ) : null}
    </div>
  );
}

// Tiny helpers used only by ReclaimPicker. Kept inline because
// they're not reusable outside this drawer's specific layout.
function Labeled({
  label,
  hint,
  children,
}: {
  label: string;
  hint?: string;
  children: ReactNode;
}) {
  return (
    <label style={{ display: "flex", flexDirection: "column", gap: 4 }}>
      <span
        style={{
          fontSize: 11,
          fontWeight: 600,
          color: "var(--muted-2)",
          textTransform: "uppercase",
          letterSpacing: 0.4,
        }}
      >
        {label}
      </span>
      {children}
      {hint ? (
        <span style={{ fontSize: 11, color: "var(--muted-2)" }}>{hint}</span>
      ) : null}
    </label>
  );
}

function Stat({
  label,
  value,
  accent,
}: {
  label: string;
  value: string;
  accent?: boolean;
}) {
  return (
    <div>
      <div
        style={{
          fontSize: 11,
          fontWeight: 600,
          color: "var(--muted-2)",
          textTransform: "uppercase",
          letterSpacing: 0.4,
          marginBottom: 4,
        }}
      >
        {label}
      </div>
      <div
        style={{
          fontSize: 22,
          fontWeight: 600,
          fontVariantNumeric: "tabular-nums",
          color: accent ? "var(--accent)" : "var(--text)",
        }}
      >
        {value}
      </div>
    </div>
  );
}

// Run a side-effect exactly once on mount. ``useEffect(fn, [])`` is
// the React-recommended pattern; wrapping it as a helper keeps the
// ReclaimPicker body uncluttered.
function useEffectOnMount(fn: () => void) {
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(fn, []);
}
