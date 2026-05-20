/**
 * Dashboard page — v1.9.x single-screen overview redesign.
 *
 * The pre-redesign page was a vertical stack of 13 cards (then
 * briefly a tabbed variant). Both still required scrolling to take
 * in the state of a library. This rewrite collapses the whole
 * surface into a single 1440×900 viewport: every datum the
 * operator needs at-a-glance is visible without scrolling, and
 * every drill-in is reachable in one click via a right-anchored
 * Drawer or a route navigation.
 *
 *   Row 1 — 4-up KPI tiles (~110px)
 *     Files audited · Library size · Integrity score · Open issues
 *     Each tile click-throughs to a filtered Files view.
 *
 *   Row 2 — 3 big preview tiles (~290px)
 *     Severity distribution      — clickable heatmap, range toggle,
 *                                  last-scan timestamp in the head
 *     Library mix               — top 4 codec / container rows;
 *                                  drill into CategoriesCard drawer
 *     Top rules                  — 5 ranked rows; drill into /rules
 *
 *   Row 3 — 3 mini preview tiles (~290px)
 *     Recent scans              — 4-row mini-table; row click opens
 *                                  the scan detail page
 *     Recent automation runs    — 4-row mini-table
 *     At a glance                — combined activity panel:
 *                                  live sessions, suggestions,
 *                                  foreign-audio, incompatible,
 *                                  devices, integrations health.
 *                                  Each row opens a Drawer with
 *                                  the matching full card.
 *
 * Style tokens, hooks, and backend endpoints are unchanged — only
 * the IA + typography. The old per-card collapse / disable rail /
 * card menu are deliberately dropped from this page; the store
 * methods stay (still tested at the store level) for forwards-
 * compatibility but aren't called from the new overview.
 */

import { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";

import { PageHeader } from "@/components/shell/PageHeader";
import { Card, CardBody } from "@/components/ui/Card";
import { Drawer, DrawerBody, DrawerHead } from "@/components/ui/Drawer";
import { Icon, type IconName } from "@/components/ui/Icon";
import { Pill, Tag } from "@/components/ui/Pill";
import { Sparkline } from "@/components/ui/Sparkline";
import { EmptyState, ErrorState, LoadingState } from "@/components/ui/States";
import {
  useDashboardComposition,
  useDashboardForeignAudio,
  useDashboardIncompatibleMedia,
  useDashboardIntegrations,
  useDashboardOverview,
  useDashboardRecentJobRuns,
  useDashboardRecentScans,
  useDashboardSeries,
  useDashboardTopRules,
  type SeverityCounts,
} from "@/hooks/useDashboard";
import { useHelpKey } from "@/hooks/useHelpKey";
import { useLibraries, useTriggerScan, useTriggerScanAll } from "@/hooks/useMedia";
import { useLivePlaybacks } from "@/hooks/usePlayback";
import { useScanProgress } from "@/hooks/useScanProgress";
import { useRuleSuggestions, type RuleSuggestion } from "@/hooks/useRules";
import { cn } from "@/lib/cn";
import { fmtBytes, fmtNum } from "@/lib/format";
import { toast } from "@/lib/toast";
import { useAuthStore } from "@/stores/authStore";

import { PlaybackStatsCard } from "@/features/playback/PlaybackStatsCard";

import { CategoriesCard } from "./CategoriesCard";
import { ForeignAudioCard } from "./ForeignAudioCard";
import { IncompatibleMediaCard } from "./IncompatibleMediaCard";
import { LiveNowCard } from "./LiveNowCard";
import { RangeToggle, type RangeDays } from "./RangeToggle";
import { ScanControl } from "./ScanControl";
import { SuggestionReviewModal } from "./SuggestionReviewModal";
import { SuggestionsCard } from "./SuggestionsCard";

// ── Severity ────────────────────────────────────────────────
const SEVERITY_KEYS: (keyof SeverityCounts)[] = [
  "ok",
  "info",
  "warn",
  "high",
  "error",
  "crit",
];
const SEVERITY_LABELS: Record<keyof SeverityCounts, string> = {
  ok: "OK",
  info: "Info",
  warn: "Warning",
  high: "High",
  error: "Error",
  crit: "Critical",
  total: "Total",
};

// ── Drawer kinds ────────────────────────────────────────────
// Each "At a glance" row opens its own drawer carrying the
// corresponding full card. ``composition`` is opened from the
// Library mix tile in Row 2.
type DrawerKind =
  | "composition"
  | "live"
  | "suggestions"
  | "foreign-audio"
  | "incompatible"
  | "playback-stats"
  | "recent-jobs"
  | null;

const DRAWER_TITLES: Record<Exclude<DrawerKind, null>, string> = {
  composition: "Library composition",
  live: "Live playback",
  suggestions: "Rule suggestions",
  "foreign-audio": "Foreign audio & subtitles",
  incompatible: "Incompatible media",
  "playback-stats": "Playback insights",
  "recent-jobs": "Recent automation runs",
};

export function DashboardPage() {
  useHelpKey("dashboard.overview");

  const [range, setRange] = useState<RangeDays>(30);
  const [drawer, setDrawer] = useState<DrawerKind>(null);
  const [reviewing, setReviewing] = useState<RuleSuggestion | null>(null);

  const overview = useDashboardOverview();
  const series = useDashboardSeries(range);
  const composition = useDashboardComposition(null);
  const topRules = useDashboardTopRules(5);
  const recentScans = useDashboardRecentScans(4);
  const recentJobs = useDashboardRecentJobRuns(4);
  const integrations = useDashboardIntegrations();
  const live = useLivePlaybacks();
  const suggestions = useRuleSuggestions();
  const foreignAudio = useDashboardForeignAudio();
  const incompatible = useDashboardIncompatibleMedia();
  const navigate = useNavigate();

  // ── ScanControl wiring (unchanged from the previous design) ──
  const allLibraries = useLibraries();
  const triggerScan = useTriggerScan();
  const triggerScanAll = useTriggerScanAll();
  const user = useAuthStore((s) => s.user);
  const isAdmin = user?.role === "admin";
  const scanProgress = useScanProgress();
  const [scanLibraryId, setScanLibraryId] = useState<string>("");

  useEffect(() => {
    if (scanLibraryId) return;
    const list = allLibraries.data;
    if (!list || list.length === 0) return;
    const firstEnabled = list.find((l) => l.enabled) ?? list[0];
    if (firstEnabled) setScanLibraryId(firstEnabled.id);
  }, [allLibraries.data, scanLibraryId]);

  // ── Derived metrics ─────────────────────────────────────
  const integrityScore = overview.data
    ? overview.data.severity_counts.total > 0
      ? (overview.data.severity_counts.ok /
          overview.data.severity_counts.total) *
        100
      : 100
    : null;

  // Stage 26: delta vs prior comparable window — scales with range.
  // For a 7d window, comparing day N vs the prior 2 days' average
  // is too jittery; we fall back to the static "of N files" tile
  // in that case. For 30d / 90d the prior 7d / 14d averages are
  // stable.
  const issuesOpenedDelta = (() => {
    if (!series.data?.issues_opened?.length) return null;
    if (range === 7) return null;
    const arr = series.data.issues_opened;
    const recent = arr.slice(-1)[0] ?? 0;
    const priorWindow = range === 90 ? 14 : 7;
    const prior = arr.slice(-(priorWindow + 1), -1);
    if (prior.length === 0) return null;
    const avg = prior.reduce((a, b) => a + b, 0) / prior.length;
    return recent - avg;
  })();

  // ── Severity bars ───────────────────────────────────────
  // Bar chart in-tile (replaces the old separate Heatmap card).
  // Width is proportional to the share within ``total``; click
  // navigates to ``/files`` pre-filtered to that severity.
  const severityRows = overview.data
    ? SEVERITY_KEYS.map((key) => ({
        key,
        label: SEVERITY_LABELS[key],
        count: overview.data!.severity_counts[key] ?? 0,
        total: overview.data!.severity_counts.total ?? 0,
      }))
    : [];

  // Activity panel rows — same hooks, just count + status.
  const liveCount = live.data?.total ?? 0;
  const suggestionsCount = suggestions.data?.length ?? 0;
  const incompatibleCount = incompatible.data?.count ?? 0;
  const integrationsList = integrations.data ?? [];
  const integrationsBroken = integrationsList.filter(
    (i) =>
      i.enabled && i.health_status !== "ok" && i.health_status !== "completed",
  ).length;

  return (
    <>
      <PageHeader
        title="Dashboard"
        sub="Library health at a glance"
        helpKey="dashboard.overview"
        actions={
          <div className="flex items-center gap-2 flex-wrap">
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
                          onSuccess: (runs) => {
                            toast(
                              `Queued scan for ${runs.length} ${runs.length === 1 ? "library" : "libraries"}`,
                              "ok",
                            );
                          },
                          onError: (err) => {
                            toast(
                              `Scan-all failed: ${(err as Error).message}`,
                              "error",
                            );
                          },
                        },
                      )
                  : undefined
              }
              isAdmin={isAdmin}
              isRunning={triggerScan.isPending}
              isScanAllRunning={triggerScanAll.isPending}
              isAnyScanRunning={!!scanProgress.runId}
            />
          </div>
        }
      />

      <div className="p-6 flex flex-col gap-3">
        {/* ── Hero band: 4 KPI tiles ─────────────────────────── */}
        {overview.isLoading ? (
          <LoadingState label="Loading dashboard…" />
        ) : overview.isError ? (
          <ErrorState
            title="Failed to load dashboard"
            description={(overview.error as Error)?.message}
          />
        ) : overview.data ? (
          <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
            <KpiTile
              label="Files audited"
              value={fmtNum(overview.data.file_count)}
              icon="files"
              detail={`across ${fmtNum(overview.data.library_count)} ${
                overview.data.library_count === 1 ? "library" : "libraries"
              }`}
              sparkSeries={series.data?.files_seen}
              to="/files"
            />
            <KpiTile
              label="Library size"
              value={fmtBytes(overview.data.total_size_bytes)}
              icon="folder"
              detail={`${fmtNum(overview.data.severity_counts.total)} indexed files`}
              to="/files"
            />
            <KpiTile
              label="Integrity score"
              value={
                integrityScore != null
                  ? `${integrityScore.toFixed(1)}%`
                  : "—"
              }
              icon="check"
              detail={
                overview.data.severity_counts.total > 0
                  ? `${fmtNum(overview.data.severity_counts.ok)} files passing`
                  : "no files scanned yet"
              }
              sparkSeries={series.data?.integrity_score}
              sparkAccent
              tone={
                integrityScore != null && integrityScore >= 95
                  ? "ok"
                  : undefined
              }
            />
            <KpiTile
              label="Open issues"
              value={fmtNum(overview.data.issues_open)}
              icon="alert"
              detail={
                issuesOpenedDelta != null
                  ? issuesOpenedDelta > 0
                    ? `↑ ${issuesOpenedDelta.toFixed(1)} vs prior avg`
                    : issuesOpenedDelta < 0
                      ? `↓ ${Math.abs(issuesOpenedDelta).toFixed(1)} vs prior avg`
                      : `steady vs prior avg`
                  : `of ${fmtNum(overview.data.severity_counts.total)} files`
              }
              sparkSeries={series.data?.issues_opened}
              tone={overview.data.issues_open > 0 ? "warn" : "ok"}
              to="/files?severity=warn,high,error,crit"
            />
          </div>
        ) : null}

        {/* ── Row 2: Severity + Library mix + Top rules ─────── */}
        <div className="grid grid-cols-1 lg:grid-cols-3 gap-3">
          <SeverityPreview
            rows={severityRows}
            lastScanAt={overview.data?.last_scan_at}
            range={range}
            onRangeChange={setRange}
            onPick={(key) => navigate(`/files?severity=${key}`)}
          />
          <LibraryMixPreview
            data={composition.data}
            isLoading={composition.isLoading}
            onOpen={() => setDrawer("composition")}
          />
          <TopRulesPreview
            data={topRules.data}
            isLoading={topRules.isLoading}
            onViewAll={() => navigate("/rules")}
          />
        </div>

        {/* ── Row 3: Foreign audio · Recent scans · At a glance ── */}
        <div className="grid grid-cols-1 lg:grid-cols-3 gap-3">
          <ForeignAudioPreview
            data={foreignAudio.data}
            isLoading={foreignAudio.isLoading}
            onViewDetails={() => setDrawer("foreign-audio")}
          />
          <RecentScansPreview
            data={recentScans.data ?? []}
            isLoading={recentScans.isLoading}
            onSelect={(id) => navigate(`/scans/${encodeURIComponent(id)}`)}
          />
          <AtAGlancePanel
            liveCount={liveCount}
            suggestionsCount={suggestionsCount}
            incompatibleCount={incompatibleCount}
            recentJobsCount={recentJobs.data?.length ?? 0}
            integrationsCount={integrationsList.length}
            integrationsBroken={integrationsBroken}
            onOpenLive={() => setDrawer("live")}
            onOpenSuggestions={() => setDrawer("suggestions")}
            onOpenIncompatible={() => setDrawer("incompatible")}
            onOpenRecentJobs={() => setDrawer("recent-jobs")}
            onOpenPlaybackStats={() => setDrawer("playback-stats")}
            onOpenIntegrations={() => navigate("/integrations")}
          />
        </div>
      </div>

      {/* ── Drill-in Drawer ──────────────────────────────────── */}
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
              <RecentJobsPreview
                data={recentJobs.data ?? []}
                isLoading={recentJobs.isLoading}
              />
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
    </>
  );
}

// ── KPI tile ────────────────────────────────────────────────
// Pre-redesign label was an 11px uppercase tracked label. The new
// type system uses a 12.5px sentence-case label and a 28px value —
// readable at arm's length, matching the FlowMail reference's
// hierarchy.
function KpiTile({
  label,
  value,
  icon,
  detail,
  tone,
  to,
  sparkSeries,
  sparkAccent,
}: {
  label: string;
  value: string;
  icon: IconName;
  detail?: string;
  tone?: "ok" | "warn";
  to?: string;
  sparkSeries?: number[];
  sparkAccent?: boolean;
}) {
  const showSpark =
    sparkSeries && sparkSeries.length > 1 && new Set(sparkSeries).size > 1;
  const inner = (
    <Card className="h-full">
      <CardBody className="py-3.5 px-4">
        <div className="flex items-center justify-between gap-2 text-muted-2">
          <div className="flex items-center gap-2">
            <Icon name={icon} size={14} />
            <span className="text-[12.5px] font-medium">{label}</span>
          </div>
          {to ? <Icon name="chev_right" size={13} className="opacity-60" /> : null}
        </div>
        <div
          className={cn(
            "mt-1 text-[28px] leading-[1.1] font-semibold tabular-nums tracking-tight",
            tone === "warn" && "text-sev-warn",
            tone === "ok" && "text-sev-ok",
          )}
        >
          {value}
        </div>
        {showSpark ? (
          <Sparkline values={sparkSeries!} accent={sparkAccent} height={26} />
        ) : null}
        {detail ? (
          <div className="text-[12px] text-muted-2 mt-1">{detail}</div>
        ) : null}
      </CardBody>
    </Card>
  );
  if (to) {
    return (
      <Link
        to={to}
        className="block hover:opacity-95 transition-opacity rounded-card"
      >
        {inner}
      </Link>
    );
  }
  return inner;
}

// ── Severity preview ────────────────────────────────────────
// Replaces the old SeverityHeatmap card. Compact list of severity
// rows with proportional bars and counts; clicking a row navigates
// to ``/files?severity=<key>``. Range toggle and last-scan
// timestamp live in the head — the operator sees freshness +
// distribution + drill path in one tile.
function SeverityPreview({
  rows,
  lastScanAt,
  range,
  onRangeChange,
  onPick,
}: {
  rows: { key: keyof SeverityCounts; label: string; count: number; total: number }[];
  lastScanAt: string | null | undefined;
  range: RangeDays;
  onRangeChange: (r: RangeDays) => void;
  onPick: (key: keyof SeverityCounts) => void;
}) {
  return (
    <Card className="h-full">
      <CardBody className="py-3.5 px-4 flex flex-col gap-2">
        <div className="flex items-start justify-between gap-2">
          <div className="min-w-0">
            <div className="text-[14px] font-semibold tracking-tight">
              Severity distribution
            </div>
            <div className="text-[12px] text-muted-2 mt-0.5">
              {lastScanAt
                ? `Last scan ${formatTimeAgo(lastScanAt)}`
                : "No scans yet"}
            </div>
          </div>
          <RangeToggle value={range} onChange={onRangeChange} />
        </div>

        {rows.length === 0 || (rows[0]?.total ?? 0) === 0 ? (
          <EmptyState
            variant="strip"
            icon="files"
            title="No files yet"
            description="Run a scan to populate severity counts"
          />
        ) : (
          <div className="flex flex-col gap-1.5 mt-1">
            {rows.map((r) => {
              const pct = r.total > 0 ? (r.count / r.total) * 100 : 0;
              return (
                <button
                  type="button"
                  key={r.key}
                  onClick={() => onPick(r.key)}
                  className={cn(
                    "group w-full flex items-center gap-2 px-1.5 py-1 rounded-[5px]",
                    "hover:bg-[var(--hover)] transition-colors text-left",
                    r.count === 0 && "opacity-55",
                  )}
                  aria-label={`Show ${r.label.toLowerCase()} files`}
                >
                  <span
                    className={cn(
                      "w-2.5 h-2.5 rounded-full shrink-0",
                      severityFill(r.key),
                    )}
                  />
                  <span className="text-[12.5px] w-16 shrink-0">{r.label}</span>
                  <div className="flex-1 h-1.5 bg-surface-sunk rounded-full overflow-hidden">
                    <div
                      className={cn("h-full", severityFill(r.key))}
                      style={{ width: `${pct}%` }}
                    />
                  </div>
                  <span className="text-[12.5px] font-mono tabular-nums w-14 text-right text-text-2">
                    {fmtNum(r.count)}
                  </span>
                </button>
              );
            })}
          </div>
        )}

        <Link
          to="/files?severity=warn,high,error,crit"
          className="text-[12px] text-accent hover:underline pt-1"
        >
          View files with open issues →
        </Link>
      </CardBody>
    </Card>
  );
}

// ── Library mix preview ─────────────────────────────────────
// Pre-redesign this was the giant CategoriesCard inlined into the
// dashboard, which was the biggest contributor to vertical scroll.
// New: top-N preview rows with codec / container / resolution
// breakdowns; "View all" opens the full CategoriesCard in a
// Drawer.
function LibraryMixPreview({
  data,
  isLoading,
  onOpen,
}: {
  data: ReturnType<typeof useDashboardComposition>["data"];
  isLoading: boolean;
  onOpen: () => void;
}) {
  // Combine the three most-useful summaries into one short list:
  // top resolution, top codec (we read from extensions since
  // CompositionResponse stores codec count under that bucket
  // in the existing endpoint contract), top container. Each row
  // is "label · file count".
  const topResolution = data?.resolutions?.[0];
  const topContainer = data?.containers?.[0];
  const topExtension = data?.extensions?.[0];

  const rows = [
    topResolution
      ? {
          icon: "server" as IconName,
          label: "Resolution",
          value: String(topResolution.label),
          count: topResolution.count,
        }
      : null,
    topContainer
      ? {
          icon: "folder" as IconName,
          label: "Container",
          value: String(topContainer.label),
          count: topContainer.count,
        }
      : null,
    topExtension
      ? {
          icon: "files" as IconName,
          label: "Extension",
          value: String(topExtension.label),
          count: topExtension.count,
        }
      : null,
  ].filter(Boolean) as {
    icon: IconName;
    label: string;
    value: string;
    count: number;
  }[];

  return (
    <Card className="h-full">
      <CardBody className="py-3.5 px-4 flex flex-col gap-2">
        <div className="flex items-start justify-between gap-2">
          <div className="min-w-0">
            <div className="text-[14px] font-semibold tracking-tight">
              Library mix
            </div>
            <div className="text-[12px] text-muted-2 mt-0.5">
              Top resolutions, codecs, containers
            </div>
          </div>
        </div>

        {isLoading ? (
          <LoadingState label="Loading…" />
        ) : rows.length === 0 ? (
          <EmptyState
            variant="strip"
            icon="folder"
            title="No probed media yet"
            description="Run a scan to populate composition"
          />
        ) : (
          <div className="flex flex-col gap-2 mt-1">
            {rows.map((r, i) => (
              <div
                key={i}
                className="flex items-center gap-3 px-1.5 py-1.5 rounded-[5px] bg-surface-sunk"
              >
                <Icon
                  name={r.icon}
                  size={14}
                  className="text-muted-2 shrink-0"
                />
                <div className="min-w-0 flex-1">
                  <div className="text-[12px] text-muted-2 leading-tight">
                    {r.label}
                  </div>
                  <div className="text-[13.5px] font-medium truncate leading-tight mt-0.5">
                    {r.value}
                  </div>
                </div>
                <Tag>{fmtNum(r.count)}</Tag>
              </div>
            ))}
            {/* Orphan badge surfaces here too — a probe-stage
                health signal worth a glance. */}
            {data && data.orphan_count > 0 ? (
              <div className="flex items-center justify-between text-[12px] text-sev-warn px-1.5">
                <span>Orphaned files</span>
                <span className="font-mono">{fmtNum(data.orphan_count)}</span>
              </div>
            ) : null}
          </div>
        )}

        <button
          type="button"
          onClick={onOpen}
          className="text-[12px] text-accent hover:underline self-start pt-1"
        >
          View full composition →
        </button>
      </CardBody>
    </Card>
  );
}

// ── Top rules preview ───────────────────────────────────────
function TopRulesPreview({
  data,
  isLoading,
  onViewAll,
}: {
  data: ReturnType<typeof useDashboardTopRules>["data"];
  isLoading: boolean;
  onViewAll: () => void;
}) {
  return (
    <Card className="h-full">
      <CardBody className="py-3.5 px-4 flex flex-col gap-2">
        <div className="flex items-start justify-between gap-2">
          <div className="min-w-0">
            <div className="text-[14px] font-semibold tracking-tight">
              Top rules
            </div>
            <div className="text-[12px] text-muted-2 mt-0.5">
              By match count
            </div>
          </div>
        </div>

        {isLoading ? (
          <LoadingState label="Loading…" />
        ) : !data || data.length === 0 ? (
          <EmptyState
            variant="strip"
            icon="rules"
            title="No rules yet"
            description="Create one to start ranking"
          />
        ) : (
          <div className="flex flex-col gap-1 mt-1">
            {data.slice(0, 5).map((rule) => (
              <Link
                key={rule.rule_id}
                to="/rules"
                className="flex items-center gap-2 px-1.5 py-1.5 rounded-[5px] hover:bg-[var(--hover)] transition-colors"
              >
                <Icon name="rules" size={13} className="text-muted-2 shrink-0" />
                <span className="text-[13px] font-medium truncate flex-1">
                  {rule.name}
                </span>
                {!rule.enabled ? <Pill>off</Pill> : null}
                <span className="text-[12px] font-mono tabular-nums text-text-2">
                  {fmtNum(rule.match_count)}
                </span>
              </Link>
            ))}
          </div>
        )}

        <button
          type="button"
          onClick={onViewAll}
          className="text-[12px] text-accent hover:underline self-start pt-1"
        >
          View all rules →
        </button>
      </CardBody>
    </Card>
  );
}

// ── Recent scans (mini) ─────────────────────────────────────
function RecentScansPreview({
  data,
  isLoading,
  onSelect,
}: {
  data: NonNullable<ReturnType<typeof useDashboardRecentScans>["data"]>;
  isLoading: boolean;
  onSelect: (id: string) => void;
}) {
  return (
    <Card className="h-full">
      <CardBody className="py-3.5 px-4 flex flex-col gap-2">
        <div className="min-w-0">
          <div className="text-[14px] font-semibold tracking-tight">
            Recent scans
          </div>
          <div className="text-[12px] text-muted-2 mt-0.5">
            Latest 4 across all libraries
          </div>
        </div>

        {isLoading ? (
          <LoadingState label="Loading…" />
        ) : !data.length ? (
          <EmptyState
            variant="strip"
            icon="files"
            title="No scans yet"
            description="Run one from the header"
          />
        ) : (
          <div className="flex flex-col gap-0.5 mt-1">
            {data.slice(0, 4).map((scan) => (
              <button
                type="button"
                key={scan.id}
                onClick={() => onSelect(scan.id)}
                className="text-left flex items-center gap-2 px-1.5 py-1.5 rounded-[5px] hover:bg-[var(--hover)] transition-colors"
              >
                <span
                  className={cn(
                    "w-1.5 h-1.5 rounded-full shrink-0",
                    statusDot(scan.status),
                  )}
                  aria-hidden
                />
                <div className="min-w-0 flex-1">
                  <div className="text-[13px] font-medium truncate leading-tight">
                    {scan.library_name}
                  </div>
                  <div className="text-[11.5px] text-muted-2 truncate leading-tight mt-0.5">
                    {scan.mode} · {fmtNum(scan.files_seen)} files ·{" "}
                    {formatTimeAgo(scan.finished_at ?? scan.started_at)}
                  </div>
                </div>
                <Icon
                  name="chev_right"
                  size={13}
                  className="text-muted-2 shrink-0"
                />
              </button>
            ))}
          </div>
        )}

        <Link
          to="/files"
          className="text-[12px] text-accent hover:underline self-start pt-1"
        >
          View Files →
        </Link>
      </CardBody>
    </Card>
  );
}

// ── Recent automation runs (mini) ───────────────────────────
function RecentJobsPreview({
  data,
  isLoading,
}: {
  data: NonNullable<ReturnType<typeof useDashboardRecentJobRuns>["data"]>;
  isLoading: boolean;
}) {
  return (
    <Card className="h-full">
      <CardBody className="py-3.5 px-4 flex flex-col gap-2">
        <div className="min-w-0">
          <div className="text-[14px] font-semibold tracking-tight">
            Recent automation runs
          </div>
          <div className="text-[12px] text-muted-2 mt-0.5">
            Latest 4 scheduled or manual job firings
          </div>
        </div>

        {isLoading ? (
          <LoadingState label="Loading…" />
        ) : !data.length ? (
          <EmptyState
            variant="strip"
            icon="clock"
            title="No runs yet"
            description="Jobs appear here once schedules fire"
          />
        ) : (
          <div className="flex flex-col gap-0.5 mt-1">
            {data.slice(0, 5).map((run) => (
              <div
                key={run.id}
                className="flex items-center gap-2 px-1.5 py-1.5 rounded-[5px]"
              >
                <span
                  className={cn(
                    "w-1.5 h-1.5 rounded-full shrink-0",
                    statusDot(run.status),
                  )}
                  aria-hidden
                />
                <div className="min-w-0 flex-1">
                  <div className="text-[13px] font-medium truncate leading-tight">
                    {run.job_kind}
                  </div>
                  <div className="text-[11.5px] text-muted-2 truncate leading-tight mt-0.5">
                    {run.trigger} ·{" "}
                    {run.duration_ms !== null
                      ? formatDuration(run.duration_ms)
                      : "—"}{" "}
                    · {formatTimeAgo(run.started_at)}
                  </div>
                </div>
              </div>
            ))}
          </div>
        )}

        <Link
          to="/settings"
          className="text-[12px] text-accent hover:underline self-start pt-1"
        >
          View schedules →
        </Link>
      </CardBody>
    </Card>
  );
}

// ── Foreign audio & subtitles preview ───────────────────────
// Promoted from a single At-a-glance row into its own Row 3 tile.
// The operator surfaces this signal as a first-order concern —
// "do my files have audio + subtitles in the languages I care
// about?" — so it deserves more vertical real estate than the
// 1-line at-a-glance row could give it.
//
// Shows: count of files needing attention, the configured
// preferred audio + subtitle languages, and a one-click drill
// into the full ForeignAudioCard (which also carries the
// /files?tag=foreign-audio-no-subs deep-link).
function ForeignAudioPreview({
  data,
  isLoading,
  onViewDetails,
}: {
  data: ReturnType<typeof useDashboardForeignAudio>["data"];
  isLoading: boolean;
  onViewDetails: () => void;
}) {
  const unconfigured =
    !!data &&
    data.preferred_audio_languages.length === 0 &&
    data.preferred_subtitle_languages.length === 0;
  const count = data?.count ?? 0;
  const hasIssue = count > 0;

  return (
    <Card className="h-full">
      <CardBody className="py-3 px-4 flex flex-col gap-2">
        <div className="flex items-start justify-between gap-2">
          <div className="min-w-0">
            <div className="text-[14px] font-semibold tracking-tight">
              Foreign audio &amp; subtitles
            </div>
            <div className="text-[12px] text-muted-2 mt-0.5">
              Files needing a preferred audio or subtitle track
            </div>
          </div>
          <Icon
            name="info"
            size={14}
            className={cn(
              "shrink-0 mt-0.5",
              hasIssue ? "text-sev-warn" : "text-muted-2",
            )}
          />
        </div>

        {isLoading ? (
          <LoadingState label="Loading…" />
        ) : !data ? (
          <EmptyState
            variant="strip"
            icon="info"
            title="No data yet"
            description="Run a scan to populate"
          />
        ) : unconfigured ? (
          <div className="flex flex-col gap-1.5 mt-1">
            <div className="text-[12.5px] text-muted-2">
              No preferred languages configured yet.
            </div>
            <Link
              to="/settings"
              className="text-[12px] text-accent hover:underline self-start"
            >
              Set preferred audio + subtitle languages →
            </Link>
          </div>
        ) : (
          <>
            <div className="flex items-baseline gap-2 mt-0.5">
              <span
                className={cn(
                  "text-[28px] leading-[1.1] font-semibold tabular-nums tracking-tight",
                  hasIssue ? "text-sev-warn" : "text-sev-ok",
                )}
              >
                {fmtNum(count)}
              </span>
              <span className="text-[12px] text-muted-2">
                file{count === 1 ? "" : "s"} {hasIssue ? "to review" : "matched"}
              </span>
            </div>

            <div className="flex flex-col gap-1 mt-1">
              <LangRow
                label="Preferred audio"
                langs={data.preferred_audio_languages}
              />
              <LangRow
                label="Preferred subs"
                langs={data.preferred_subtitle_languages}
              />
            </div>
          </>
        )}

        <div className="flex items-center gap-3 pt-1">
          {hasIssue ? (
            <Link
              to="/files?tag=foreign-audio-no-subs"
              className="text-[12px] text-accent hover:underline"
            >
              View affected files →
            </Link>
          ) : null}
          <button
            type="button"
            onClick={onViewDetails}
            className="text-[12px] text-muted-2 hover:text-text hover:underline ml-auto"
          >
            Details →
          </button>
        </div>
      </CardBody>
    </Card>
  );
}

function LangRow({ label, langs }: { label: string; langs: string[] }) {
  return (
    <div className="flex items-center gap-2 text-[12px]">
      <span className="text-muted-2 w-[88px] shrink-0">{label}</span>
      <div className="flex flex-wrap gap-1 min-w-0">
        {langs.length === 0 ? (
          <span className="text-muted-2 italic">(none)</span>
        ) : (
          langs.map((lang) => (
            <span
              key={lang}
              className="font-mono text-[11px] px-1.5 py-px rounded bg-surface-sunk border border-border"
            >
              {lang}
            </span>
          ))
        )}
      </div>
    </div>
  );
}

// ── At a glance panel ───────────────────────────────────────
// Combined activity tile: each row summarises one of the previously
// standalone dashboard cards (Live now, Suggestions, Foreign audio,
// Incompatible, Devices, Integrations) and opens the full card in
// a right-anchored Drawer. The operator gets a 1-second read of
// "what needs attention right now" + a 1-click drill into details.
function AtAGlancePanel({
  liveCount,
  suggestionsCount,
  incompatibleCount,
  recentJobsCount,
  integrationsCount,
  integrationsBroken,
  onOpenLive,
  onOpenSuggestions,
  onOpenIncompatible,
  onOpenRecentJobs,
  onOpenPlaybackStats,
  onOpenIntegrations,
}: {
  liveCount: number;
  suggestionsCount: number;
  incompatibleCount: number;
  recentJobsCount: number;
  integrationsCount: number;
  integrationsBroken: number;
  onOpenLive: () => void;
  onOpenSuggestions: () => void;
  onOpenIncompatible: () => void;
  onOpenRecentJobs: () => void;
  onOpenPlaybackStats: () => void;
  onOpenIntegrations: () => void;
}) {
  const rows: {
    icon: IconName;
    label: string;
    value: string;
    tone?: "ok" | "warn" | "error";
    onClick: () => void;
  }[] = [
    {
      icon: "play",
      label: "Live playback",
      value: liveCount > 0 ? `${liveCount} streaming` : "Nothing playing",
      tone: liveCount > 0 ? "ok" : undefined,
      onClick: onOpenLive,
    },
    {
      icon: "rules",
      label: "Rule suggestions",
      value:
        suggestionsCount > 0
          ? `${suggestionsCount} new`
          : "Nothing pending",
      tone: suggestionsCount > 0 ? "warn" : undefined,
      onClick: onOpenSuggestions,
    },
    {
      icon: "alert",
      label: "Incompatible media",
      value:
        incompatibleCount > 0
          ? `${incompatibleCount} files`
          : "All compatible",
      tone: incompatibleCount > 0 ? "warn" : undefined,
      onClick: onOpenIncompatible,
    },
    {
      icon: "clock",
      label: "Automation runs",
      value:
        recentJobsCount > 0 ? `${recentJobsCount} recent` : "Nothing recent",
      onClick: onOpenRecentJobs,
    },
    {
      icon: "integrations",
      label: "Integrations",
      value:
        integrationsBroken > 0
          ? `${integrationsBroken} of ${integrationsCount} unhealthy`
          : `${integrationsCount} healthy`,
      tone: integrationsBroken > 0 ? "error" : "ok",
      onClick: onOpenIntegrations,
    },
    {
      icon: "sparkles",
      label: "Playback insights",
      value: "Last 30 days · devices, codecs",
      onClick: onOpenPlaybackStats,
    },
  ];

  return (
    <Card className="h-full">
      <CardBody className="py-3 px-4 flex flex-col gap-2">
        <div className="min-w-0">
          <div className="text-[14px] font-semibold tracking-tight">
            At a glance
          </div>
          <div className="text-[12px] text-muted-2 mt-0.5">
            One-click drill-ins
          </div>
        </div>

        <div className="flex flex-col gap-px mt-0.5">
          {rows.map((r) => (
            <button
              key={r.label}
              type="button"
              onClick={r.onClick}
              className="text-left flex items-center gap-2.5 px-1.5 py-2 rounded-[5px] hover:bg-[var(--hover)] transition-colors"
            >
              <Icon
                name={r.icon}
                size={14}
                className={cn(
                  "shrink-0",
                  r.tone === "warn"
                    ? "text-sev-warn"
                    : r.tone === "error"
                      ? "text-sev-error"
                      : r.tone === "ok"
                        ? "text-sev-ok"
                        : "text-muted-2",
                )}
              />
              <span className="text-[13px] font-medium leading-tight shrink-0">
                {r.label}
              </span>
              <span
                className={cn(
                  "text-[12px] truncate leading-tight ml-auto text-right",
                  r.tone === "warn"
                    ? "text-sev-warn"
                    : r.tone === "error"
                      ? "text-sev-error"
                      : r.tone === "ok"
                        ? "text-sev-ok"
                        : "text-muted-2",
                )}
              >
                {r.value}
              </span>
              <Icon
                name="chev_right"
                size={13}
                className="text-muted-2 shrink-0"
              />
            </button>
          ))}
        </div>
      </CardBody>
    </Card>
  );
}

// ── Helpers ─────────────────────────────────────────────────
function severityFill(key: keyof SeverityCounts): string {
  switch (key) {
    case "ok":
      return "bg-sev-ok";
    case "info":
      return "bg-sev-info";
    case "warn":
      return "bg-sev-warn";
    case "high":
      return "bg-sev-high";
    case "error":
      return "bg-sev-error";
    case "crit":
      return "bg-sev-crit";
    default:
      return "bg-border";
  }
}

function statusDot(status: string): string {
  switch (status) {
    case "ok":
    case "completed":
      return "bg-sev-ok";
    case "degraded":
    case "warn":
    case "running":
    case "queued":
      return "bg-sev-warn";
    case "error":
    case "failed":
    case "crit":
      return "bg-sev-error";
    default:
      return "bg-border";
  }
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
