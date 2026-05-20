/**
 * Dashboard page — v1.9.x IA redesign.
 *
 * The pre-redesign layout was a 13-card vertical scroll: KPIs,
 * heatmap, categories, foreign-audio, incompatible, live-now,
 * playback-stats, devices, suggestions, libraries+integrations,
 * top-rules, recent-scans+recent-jobs. Even with the per-card
 * collapse + disable affordances, an operator landing on the page
 * couldn't take in the state of their library in one screen.
 *
 * This redesign keeps every datum and every drill-in link the old
 * page exposed — same hooks, same endpoints — but reorganises the
 * surface into:
 *
 *   1. **Hero band** (always visible, no scroll on a 1440 viewport):
 *      - Four KPI tiles (Files / Library size / Integrity / Open
 *        issues) with sparklines + deltas, each tile click-through
 *        to the appropriate filtered Files view.
 *      - One severity strip card pulling the range toggle + the
 *        "Last scanned X ago" note up into its header — three
 *        floating UI bits became one cohesive card.
 *
 *   2. **Tabs** (line variant, persisted in ``uiStore``) replace
 *      the long card stack:
 *        - **Library** (default): composition, libraries breakdown,
 *          top rules, foreign-audio, incompatible-media.
 *        - **Activity**: recent scans, recent automation runs,
 *          integrations status.
 *        - **Playback**: live now, playback stats, devices.
 *        - **Suggestions**: rule suggestions.
 *
 * Per-card collapse + disable + the DashboardDisabledRail are
 * preserved untouched — power-user reorder still works inside its
 * owning tab, and a card that's been moved to the rail stays off
 * the active grid regardless of tab.
 *
 * What's deliberately NOT shipped from older prototypes: top
 * transcoded files and the codec × device matrix. Auditarr has no
 * play-tracking subsystem, and faking those panels would violate
 * the project's "no invented data" discipline.
 */

import { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";

import { PageHeader } from "@/components/shell/PageHeader";
import { Button } from "@/components/ui/Button";
import { Card, CardBody, CardBodyFlush, CardHead } from "@/components/ui/Card";
import { Icon, type IconName } from "@/components/ui/Icon";
import { Pill, Tag } from "@/components/ui/Pill";
import { SeverityHeatmap } from "@/components/ui/SeverityHeatmap";
import { Sparkline } from "@/components/ui/Sparkline";
import { EmptyState, ErrorState, LoadingState } from "@/components/ui/States";
import { Tabs, TabsPanel } from "@/components/ui/Tabs";
import {
  useDashboardIntegrations,
  useDashboardLibraries,
  useDashboardOverview,
  useDashboardRecentJobRuns,
  useDashboardRecentScans,
  useDashboardSeries,
  useDashboardTopRules,
  type LibrarySeverity,
  type RecentJobRun,
  type RecentScan,
  type SeverityCounts,
} from "@/hooks/useDashboard";
import { useHelpKey } from "@/hooks/useHelpKey";
import { useLibraries, useTriggerScan, useTriggerScanAll } from "@/hooks/useMedia";
import { useScanProgress } from "@/hooks/useScanProgress";
import { type RuleSuggestion } from "@/hooks/useRules";
import { cn } from "@/lib/cn";
import { fmtBytes, fmtNum } from "@/lib/format";
import { toast } from "@/lib/toast";
import { useAuthStore } from "@/stores/authStore";
import {
  DASHBOARD_TABS,
  useUiStore,
  type DashboardTab,
} from "@/stores/uiStore";

import { PlaybackStatsCard } from "@/features/playback/PlaybackStatsCard";

import { CategoriesCard } from "./CategoriesCard";
import { DevicesCard } from "./DevicesCard";
import { ForeignAudioCard } from "./ForeignAudioCard";
import { IncompatibleMediaCard } from "./IncompatibleMediaCard";
import {
  DashboardCardMenu,
  DashboardDisabledRail,
} from "./DashboardCardMenu";
import { LiveNowCard } from "./LiveNowCard";
import { RangeToggle, type RangeDays } from "./RangeToggle";
import { ScanControl } from "./ScanControl";
import { SuggestionReviewModal } from "./SuggestionReviewModal";
import { SuggestionsCard } from "./SuggestionsCard";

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

const TAB_ITEMS: { value: DashboardTab; label: string }[] = [
  { value: "library", label: "Library" },
  { value: "activity", label: "Activity" },
  { value: "playback", label: "Playback" },
  { value: "suggestions", label: "Suggestions" },
];

export function DashboardPage() {
  useHelpKey("dashboard.overview");

  const [range, setRange] = useState<RangeDays>(30);

  const overview = useDashboardOverview();
  const series = useDashboardSeries(range);
  const libraries = useDashboardLibraries();
  const integrations = useDashboardIntegrations();
  const topRules = useDashboardTopRules(5);
  const recentScans = useDashboardRecentScans(8);
  const recentJobs = useDashboardRecentJobRuns(8);
  const navigate = useNavigate();

  // Stage 16: which suggestion is being reviewed (if any).
  const [reviewing, setReviewing] = useState<RuleSuggestion | null>(null);

  // Stage 7 audit fix (Issue 7): scan controls live on the
  // Dashboard too, not just the Files page. Three pieces:
  //   - ``useLibraries`` — to populate the picker
  //   - ``useTriggerScan`` — mutation that POSTs the scan
  //   - ``useScanProgress`` — WS-backed status pill
  // Identical contract to FilesPage; no new hooks created.
  const allLibraries = useLibraries();
  const triggerScan = useTriggerScan();
  const triggerScanAll = useTriggerScanAll();
  const user = useAuthStore((s) => s.user);
  const isAdmin = user?.role === "admin";
  const scanProgress = useScanProgress();
  const [scanLibraryId, setScanLibraryId] = useState<string>("");

  // Auto-select the first enabled library once the list loads so
  // the Run-scan button is immediately usable in the common
  // single-library case. We don't overwrite a manual selection.
  useEffect(() => {
    if (scanLibraryId) return;
    const list = allLibraries.data;
    if (!list || list.length === 0) return;
    const firstEnabled = list.find((l) => l.enabled) ?? list[0];
    if (firstEnabled) setScanLibraryId(firstEnabled.id);
  }, [allLibraries.data, scanLibraryId]);

  const dashboardHidden = useUiStore((s) => s.dashboardHidden);
  const toggleSection = useUiStore((s) => s.toggleDashboardSection);
  const resetLayout = useUiStore((s) => s.resetDashboardLayout);
  const dashboardDisabled = useUiStore((s) => s.dashboardDisabled);
  const dashboardTab = useUiStore((s) => s.dashboardTab);
  const setDashboardTab = useUiStore((s) => s.setDashboardTab);
  const isHidden = (key: string) => dashboardHidden.includes(key);
  const isDisabled = (key: string) => dashboardDisabled.includes(key);

  // Defensive — if a future version drops a tab key, fall back
  // rather than passing a value Radix doesn't recognise.
  const activeTab: DashboardTab = (DASHBOARD_TABS as readonly string[]).includes(
    dashboardTab,
  )
    ? dashboardTab
    : "library";

  // Stage 14.1: derive integrity score client-side from severity counts.
  const integrityScore = overview.data
    ? overview.data.severity_counts.total > 0
      ? (overview.data.severity_counts.ok /
          overview.data.severity_counts.total) *
        100
      : 100
    : null;

  // Stage 26: delta vs prior comparable window — scales with range.
  // For a 7d window, comparing day N vs the prior 2 days' average is
  // too jittery; we fall back to the static "of N files" tile in
  // that case. For 30d / 90d the prior 7d / 14d averages are stable.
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

  const severityData = overview.data
    ? SEVERITY_KEYS.map((key) => ({
        key,
        label: SEVERITY_LABELS[key],
        count: overview.data!.severity_counts[key],
        color: `sev-${key}`,
      }))
    : [];

  return (
    <>
      <PageHeader
        title="Dashboard"
        sub="Library health at a glance"
        helpKey="dashboard.overview"
        actions={
          <div className="flex items-center gap-2 flex-wrap">
            {dashboardHidden.length > 0 ||
            dashboardDisabled.length > 0 ||
            activeTab !== "library" ? (
              <Button
                size="sm"
                variant="ghost"
                onClick={resetLayout}
                title="Restore all dashboard sections and the default tab"
              >
                <Icon name="refresh" size={12} />
                <span className="ml-1">Reset layout</span>
              </Button>
            ) : null}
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
      <div className="p-6 flex flex-col gap-6">
        {/* ── Hero band ─────────────────────────────────────── */}
        {overview.isLoading ? (
          <LoadingState label="Loading dashboard…" />
        ) : overview.isError ? (
          <ErrorState
            title="Failed to load dashboard"
            description={(overview.error as Error)?.message}
          />
        ) : overview.data ? (
          <>
            <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
              <Metric
                label="Files audited"
                value={fmtNum(overview.data.file_count)}
                icon="files"
                detail={`across ${fmtNum(overview.data.library_count)} ${
                  overview.data.library_count === 1 ? "library" : "libraries"
                }`}
                sparkSeries={series.data?.files_seen}
                to="/files"
              />
              <Metric
                label="Library size"
                value={fmtBytes(overview.data.total_size_bytes)}
                icon="folder"
                detail={`${fmtNum(overview.data.severity_counts.total)} indexed files`}
                to="/files"
              />
              <Metric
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
              <Metric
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
                /* Stage 02 — pre-filter the Files page to the
                   actionable severities so the click lands the
                   operator on something useful. ``ok`` and ``info``
                   are intentionally excluded — they're not what
                   "open issues" means. */
                to="/files?severity=warn,high,error,crit"
              />
            </div>

            {/* Severity strip — formerly three loose UI bits
                (range toggle dangling above tiles, "Last scanned"
                tiny note, separate severity card). The redesign
                folds them into one health-snapshot card whose
                header tells the operator how fresh the data is
                and lets them pick a window, while the body is
                the click-through heatmap. */}
            {!isDisabled("severity") ? (
              <Card>
                <CardHead
                  title="Severity distribution"
                  subtitle={
                    overview.data.last_scan_at
                      ? `${fmtNum(overview.data.severity_counts.total)} files · Last scanned ${formatTimeAgo(overview.data.last_scan_at)}`
                      : `${fmtNum(overview.data.severity_counts.total)} files · No scans yet`
                  }
                  actions={
                    <>
                      <RangeToggle value={range} onChange={setRange} />
                      <CollapseChevron
                        hidden={isHidden("severity")}
                        onClick={() => toggleSection("severity")}
                        label="Severity distribution"
                      />
                      <DashboardCardMenu cardKey="severity" />
                    </>
                  }
                />
                {!isHidden("severity") ? (
                  <CardBody className="py-3">
                    {overview.data.severity_counts.total > 0 ? (
                      <SeverityHeatmap
                        data={severityData}
                        onPick={(s) => navigate(`/files?severity=${s.key}`)}
                      />
                    ) : (
                      <div className="text-[12.5px] text-muted-2">
                        No files yet — add a library and run a scan.
                      </div>
                    )}
                  </CardBody>
                ) : null}
              </Card>
            ) : null}
          </>
        ) : null}

        {/* ── Tabs ──────────────────────────────────────────── */}
        <Tabs
          value={activeTab}
          onValueChange={(v) => setDashboardTab(v as DashboardTab)}
          items={TAB_ITEMS}
          ariaLabel="Dashboard sections"
        >
          <TabsPanel value="library" className="pt-6">
            <LibraryTabContent
              libraries={libraries}
              topRules={topRules}
              isHidden={isHidden}
              isDisabled={isDisabled}
              toggleSection={toggleSection}
            />
          </TabsPanel>

          <TabsPanel value="activity" className="pt-6">
            <ActivityTabContent
              integrations={integrations}
              recentScans={recentScans}
              recentJobs={recentJobs}
              isHidden={isHidden}
              isDisabled={isDisabled}
              toggleSection={toggleSection}
              onSelectScan={(id) =>
                navigate(`/scans/${encodeURIComponent(id)}`)
              }
            />
          </TabsPanel>

          <TabsPanel value="playback" className="pt-6">
            <div className="flex flex-col gap-4">
              <LiveNowCard />
              <PlaybackStatsCard />
              <DevicesCard />
            </div>
          </TabsPanel>

          <TabsPanel value="suggestions" className="pt-6">
            <SuggestionsCard onReview={(s) => setReviewing(s)} />
          </TabsPanel>
        </Tabs>
      </div>

      {/* Stage 13 (plan §607) — disabled cards rail. Renders
          nothing when no cards are disabled. Lives outside the
          tab group so a disabled card is visible regardless of
          which tab the operator is on. */}
      <DashboardDisabledRail />

      {reviewing ? (
        <SuggestionReviewModal
          suggestion={reviewing}
          onClose={() => setReviewing(null)}
        />
      ) : null}
    </>
  );
}

// ── Tab content components ─────────────────────────────────
// Each tab's body is extracted so the main render is readable
// at a glance and so the loading / empty / data branches don't
// pile up in the parent JSX.

interface LibraryTabProps {
  libraries: ReturnType<typeof useDashboardLibraries>;
  topRules: ReturnType<typeof useDashboardTopRules>;
  isHidden: (key: string) => boolean;
  isDisabled: (key: string) => boolean;
  toggleSection: (key: string) => void;
}

function LibraryTabContent({
  libraries,
  topRules,
  isHidden,
  isDisabled,
  toggleSection,
}: LibraryTabProps) {
  return (
    <div className="flex flex-col gap-4">
      <CategoriesCard />

      {/* Libraries + Top rules side by side on xl. The dynamic-col
          logic from the pre-redesign layout: if exactly one of the
          pair is collapsed, the survivor takes the full row so we
          don't render a ghost column. */}
      <div
        className={cn(
          "grid grid-cols-1 gap-4",
          isHidden("libraries") !== isHidden("top-rules")
            ? "xl:grid-cols-1"
            : "xl:grid-cols-2",
        )}
      >
        {!isDisabled("libraries") ? (
          <Card>
            <CardHead
              title="Libraries"
              subtitle={
                libraries.data
                  ? `${libraries.data.length} configured`
                  : undefined
              }
              actions={
                <>
                  <CollapseChevron
                    hidden={isHidden("libraries")}
                    onClick={() => toggleSection("libraries")}
                    label="Libraries"
                  />
                  <DashboardCardMenu cardKey="libraries" />
                </>
              }
            />
            {!isHidden("libraries") ? (
              <CardBodyFlush>
                {libraries.isLoading ? (
                  <div className="px-4 py-6">
                    <LoadingState label="Loading…" />
                  </div>
                ) : !libraries.data || libraries.data.length === 0 ? (
                  <EmptyState
                    variant="strip"
                    icon="files"
                    title="No libraries yet"
                    description="Add one in Settings to start scanning"
                  />
                ) : (
                  libraries.data.map((row) => (
                    <LibraryRow key={row.library_id} library={row} />
                  ))
                )}
              </CardBodyFlush>
            ) : null}
          </Card>
        ) : null}

        {!isDisabled("top-rules") ? (
          <Card>
            <CardHead
              title="Top rules by match count"
              actions={
                <>
                  <CollapseChevron
                    hidden={isHidden("top-rules")}
                    onClick={() => toggleSection("top-rules")}
                    label="Top rules"
                  />
                  <DashboardCardMenu cardKey="top-rules" />
                </>
              }
            />
            {!isHidden("top-rules") ? (
              <CardBodyFlush>
                {topRules.isLoading ? (
                  <div className="px-4 py-6">
                    <LoadingState label="Loading…" />
                  </div>
                ) : !topRules.data || topRules.data.length === 0 ? (
                  <EmptyState
                    variant="strip"
                    icon="rules"
                    title="No rules to rank yet"
                    description="Create a rule to start ranking"
                  />
                ) : (
                  topRules.data.map((rule) => (
                    <div
                      key={rule.rule_id}
                      className="px-4 py-2.5 border-b border-border last:border-b-0 flex items-center gap-3"
                    >
                      <Icon name="rules" size={14} className="text-muted-2" />
                      <Link
                        to="/rules"
                        className="text-[13px] font-medium truncate flex-1 hover:underline"
                      >
                        {rule.name}
                      </Link>
                      {!rule.enabled ? <Pill>disabled</Pill> : null}
                      <Tag>{fmtNum(rule.match_count)} matches</Tag>
                    </div>
                  ))
                )}
              </CardBodyFlush>
            ) : null}
          </Card>
        ) : null}
      </div>

      {/* Foreign-audio + Incompatible-media pair. Each component
          self-hides on empty state so a clean library doesn't show
          empty rectangles. */}
      <div className="grid grid-cols-1 xl:grid-cols-2 gap-4">
        <ForeignAudioCard />
        <IncompatibleMediaCard />
      </div>
    </div>
  );
}

interface ActivityTabProps {
  integrations: ReturnType<typeof useDashboardIntegrations>;
  recentScans: ReturnType<typeof useDashboardRecentScans>;
  recentJobs: ReturnType<typeof useDashboardRecentJobRuns>;
  isHidden: (key: string) => boolean;
  isDisabled: (key: string) => boolean;
  toggleSection: (key: string) => void;
  onSelectScan: (scanId: string) => void;
}

function ActivityTabContent({
  integrations,
  recentScans,
  recentJobs,
  isHidden,
  isDisabled,
  toggleSection,
  onSelectScan,
}: ActivityTabProps) {
  return (
    <div className="flex flex-col gap-4">
      <div
        className={cn(
          "grid grid-cols-1 gap-4",
          isHidden("recent-scans") !== isHidden("recent-jobs")
            ? "xl:grid-cols-1"
            : "xl:grid-cols-2",
        )}
      >
        {!isDisabled("recent-scans") ? (
          <RecentScansCard
            data={recentScans.data}
            isLoading={recentScans.isLoading}
            hidden={isHidden("recent-scans")}
            onToggle={() => toggleSection("recent-scans")}
            onSelect={onSelectScan}
          />
        ) : null}
        {!isDisabled("recent-jobs") ? (
          <RecentJobsCard
            data={recentJobs.data}
            isLoading={recentJobs.isLoading}
            hidden={isHidden("recent-jobs")}
            onToggle={() => toggleSection("recent-jobs")}
          />
        ) : null}
      </div>

      {!isDisabled("integrations") ? (
        <Card>
          <CardHead
            title="Integrations"
            subtitle={
              integrations.data
                ? `${integrations.data.length} configured`
                : undefined
            }
            actions={
              <>
                <CollapseChevron
                  hidden={isHidden("integrations")}
                  onClick={() => toggleSection("integrations")}
                  label="Integrations"
                />
                <DashboardCardMenu cardKey="integrations" />
              </>
            }
          />
          {!isHidden("integrations") ? (
            <CardBodyFlush>
              {integrations.isLoading ? (
                <div className="px-4 py-6">
                  <LoadingState label="Loading…" />
                </div>
              ) : !integrations.data || integrations.data.length === 0 ? (
                <EmptyState
                  variant="strip"
                  icon="integrations"
                  title="No integrations connected"
                  description="Connect Plex / Sonarr / Bazarr from Integrations"
                />
              ) : (
                integrations.data.map((row) => (
                  <div
                    key={row.integration_id}
                    className="px-4 py-2.5 border-b border-border last:border-b-0 flex items-center gap-3"
                  >
                    <div className="min-w-0 flex-1">
                      <div className="flex items-center gap-2">
                        <span className="text-[13px] font-medium truncate">
                          {row.name}
                        </span>
                        <Tag>{row.kind}</Tag>
                        {!row.enabled ? <Pill>disabled</Pill> : null}
                      </div>
                      {row.health_detail ? (
                        <div className="text-[11px] text-muted-2 mt-0.5 truncate">
                          {row.health_detail}
                        </div>
                      ) : null}
                    </div>
                    <Pill className={healthClass(row.health_status)}>
                      {row.health_status}
                    </Pill>
                  </div>
                ))
              )}
            </CardBodyFlush>
          ) : null}
        </Card>
      ) : null}
    </div>
  );
}

// ── Metric tile ─────────────────────────────────────────────
function Metric({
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
  // Only render a sparkline if the series has variation — flat
  // arrays (which we get for metrics with no daily snapshot store)
  // would just draw a horizontal line, so we skip them.
  const showSpark =
    sparkSeries && sparkSeries.length > 1 && new Set(sparkSeries).size > 1;
  const inner = (
    <Card className="h-full">
      <CardBody className="py-3">
        <div className="flex items-center gap-2 text-muted-2">
          <Icon name={icon} size={13} />
          <span className="text-[11px] uppercase tracking-[0.06em] font-semibold">
            {label}
          </span>
        </div>
        <div
          className={cn(
            "mt-1 text-[22px] font-semibold tabular-nums",
            tone === "warn" && "text-sev-warn",
            tone === "ok" && "text-sev-ok",
          )}
        >
          {value}
        </div>
        {showSpark ? (
          <Sparkline values={sparkSeries!} accent={sparkAccent} height={28} />
        ) : null}
        {detail ? (
          <div className="text-[11.5px] text-muted-2 mt-0.5">{detail}</div>
        ) : null}
      </CardBody>
    </Card>
  );
  if (to) {
    return (
      <Link to={to} className="block hover:opacity-90 transition-opacity">
        {inner}
      </Link>
    );
  }
  return inner;
}

// ── Library row (severity bar inside Libraries card) ─────────
// Rows are links into Files filtered by that library — closing
// the dashboard → operations drill-down loop.
function LibraryRow({ library }: { library: LibrarySeverity }) {
  return (
    <Link
      to={`/files?library_id=${encodeURIComponent(library.library_id)}`}
      className="block px-4 py-2.5 border-b border-border last:border-b-0 hover:bg-[var(--hover)] transition-colors"
    >
      <div className="flex items-center gap-2 mb-1.5">
        <Icon name="files" size={13} className="text-muted-2" />
        <span className="text-[13px] font-medium truncate">
          {library.library_name}
        </span>
        <Tag>{fmtNum(library.file_count)} files</Tag>
      </div>
      {library.file_count > 0 ? (
        <div className="flex h-1.5 w-full overflow-hidden rounded-md">
          {SEVERITY_KEYS.map((key) => {
            const count = library.severity[key];
            if (count === 0) return null;
            const pct = (count / library.severity.total) * 100;
            return (
              <div
                key={key}
                className={cn("h-full", severityFill(key))}
                style={{ width: `${pct}%` }}
                title={`${key}: ${count}`}
              />
            );
          })}
        </div>
      ) : (
        <div className="text-[11px] text-muted-2">No files yet</div>
      )}
    </Link>
  );
}

// ── Recent scans / Recent jobs — table-styled ────────────────
// Stage 23 ``.files-table`` vocab — dense, sortable-looking,
// matching the rest of the operational pages.

function RecentScansCard({
  data,
  isLoading,
  hidden,
  onToggle,
  onSelect,
}: {
  data: RecentScan[] | undefined;
  isLoading: boolean;
  hidden: boolean;
  onToggle: () => void;
  /** Stage 14 (audit follow-up): row click opens ``/scans/:scanId``. */
  onSelect: (scanId: string) => void;
}) {
  return (
    <Card>
      <CardHead
        title="Recent scans"
        actions={
          <>
            <CollapseChevron
              hidden={hidden}
              onClick={onToggle}
              label="Recent scans"
            />
            <DashboardCardMenu cardKey="recent-scans" />
          </>
        }
      />
      {!hidden ? (
        isLoading ? (
          <div className="px-4 py-6">
            <LoadingState label="Loading…" />
          </div>
        ) : !data || data.length === 0 ? (
          <EmptyState
            variant="strip"
            icon="files"
            title="No scans yet"
            description="Run one from the header"
          />
        ) : (
          <div className="files-table-wrap">
            <table className="files-table" role="grid">
              <thead>
                <tr>
                  <th>Library</th>
                  <th>Mode</th>
                  <th>Status</th>
                  <th className="num">Files</th>
                  <th>When</th>
                </tr>
              </thead>
              <tbody>
                {data.map((scan) => (
                  <tr
                    key={scan.id}
                    className="files-table-row cursor-pointer hover:bg-[var(--hover)]"
                    onClick={() => onSelect(scan.id)}
                    tabIndex={0}
                    role="button"
                    aria-label={`Open scan ${scan.library_name}`}
                    onKeyDown={(e) => {
                      if (e.key === "Enter" || e.key === " ") {
                        e.preventDefault();
                        onSelect(scan.id);
                      }
                    }}
                  >
                    <td>
                      <div className="text-[12.5px] font-medium truncate">
                        {scan.library_name}
                      </div>
                    </td>
                    <td>
                      <Tag>{scan.mode}</Tag>
                    </td>
                    <td>
                      <Pill className={healthClass(scan.status)}>
                        {scan.status}
                      </Pill>
                    </td>
                    <td className="num font-mono">{fmtNum(scan.files_seen)}</td>
                    <td className="text-[11.5px] text-muted-2">
                      {formatWhen(scan.finished_at ?? scan.started_at)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )
      ) : null}
    </Card>
  );
}

function RecentJobsCard({
  data,
  isLoading,
  hidden,
  onToggle,
}: {
  data: RecentJobRun[] | undefined;
  isLoading: boolean;
  hidden: boolean;
  onToggle: () => void;
}) {
  return (
    <Card>
      <CardHead
        title="Recent automation runs"
        actions={
          <>
            <CollapseChevron
              hidden={hidden}
              onClick={onToggle}
              label="Recent automation runs"
            />
            <DashboardCardMenu cardKey="recent-jobs" />
          </>
        }
      />
      {!hidden ? (
        isLoading ? (
          <div className="px-4 py-6">
            <LoadingState label="Loading…" />
          </div>
        ) : !data || data.length === 0 ? (
          <EmptyState
            variant="strip"
            icon="clock"
            title="No runs yet"
            description="Jobs appear here once schedules fire"
          />
        ) : (
          <div className="files-table-wrap">
            <table className="files-table" role="grid">
              <thead>
                <tr>
                  <th>Job</th>
                  <th>Trigger</th>
                  <th>Status</th>
                  <th>Duration</th>
                  <th>Started</th>
                </tr>
              </thead>
              <tbody>
                {data.map((run) => (
                  <tr key={run.id} className="files-table-row">
                    <td>
                      <div className="text-[12.5px] font-medium truncate">
                        {run.job_kind}
                      </div>
                      {run.error ? (
                        <div
                          className="text-[11px] text-sev-error truncate"
                          title={run.error}
                        >
                          {run.error}
                        </div>
                      ) : null}
                    </td>
                    <td>
                      <Tag>{run.trigger}</Tag>
                    </td>
                    <td>
                      <Pill className={healthClass(run.status)}>{run.status}</Pill>
                    </td>
                    <td className="font-mono text-[11.5px]">
                      {run.duration_ms !== null
                        ? formatDuration(run.duration_ms)
                        : "—"}
                    </td>
                    <td className="text-[11.5px] text-muted-2">
                      {formatWhen(run.started_at)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )
      ) : null}
    </Card>
  );
}

// ── helpers ─────────────────────────────────────────────────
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

function healthClass(status: string): string {
  switch (status) {
    case "ok":
    case "completed":
      return "text-sev-ok border-sev-ok/40 bg-sev-ok/10";
    case "degraded":
    case "warn":
    case "running":
    case "queued":
      return "text-sev-warn border-sev-warn/40 bg-sev-warn/10";
    case "error":
    case "failed":
    case "crit":
      return "text-sev-error border-sev-error/40 bg-sev-error/10";
    default:
      return "";
  }
}

function formatDuration(ms: number): string {
  if (ms < 1000) return `${ms}ms`;
  if (ms < 60_000) return `${(ms / 1000).toFixed(1)}s`;
  return `${(ms / 60_000).toFixed(1)}m`;
}

function formatWhen(value: string | null | undefined): string {
  if (!value) return "—";
  return new Date(value).toLocaleString();
}

// Stage 11 audit fix (Issue 16): a small chevron button used in
// each collapsible CardHead's actions slot.
function CollapseChevron({
  hidden,
  onClick,
  label,
}: {
  hidden: boolean;
  onClick: () => void;
  label: string;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      className="shrink-0 text-muted-2 hover:text-text"
      aria-label={hidden ? `Expand ${label}` : `Collapse ${label}`}
      aria-expanded={!hidden}
      title={hidden ? "Expand" : "Collapse"}
    >
      <Icon name={hidden ? "chev_right" : "chev_down"} size={14} />
    </button>
  );
}

// Stage 7 audit fix (Issue 7): relative formatter for the
// "Last scanned" hint. We resolve the standard rough buckets
// (seconds → minutes → hours → days) so the operator gets an
// "X ago" reading without a date library. Anything older than
// 30 days falls back to the absolute date — the goal at that
// horizon is "see the date" not "see the relative gap".
function formatTimeAgo(value: string): string {
  const t = new Date(value).getTime();
  if (Number.isNaN(t)) return value;
  const diffSec = Math.max(0, Math.floor((Date.now() - t) / 1000));
  if (diffSec < 60) return "just now";
  const diffMin = Math.floor(diffSec / 60);
  if (diffMin < 60) return `${diffMin} minute${diffMin === 1 ? "" : "s"} ago`;
  const diffHr = Math.floor(diffMin / 60);
  if (diffHr < 24) return `${diffHr} hour${diffHr === 1 ? "" : "s"} ago`;
  const diffDay = Math.floor(diffHr / 24);
  if (diffDay < 30) return `${diffDay} day${diffDay === 1 ? "" : "s"} ago`;
  return `on ${new Date(t).toLocaleDateString()}`;
}
