import { useMutation, useQuery } from "@tanstack/react-query";

import { apiClient } from "@/services/apiClient";

// ── Types ─────────────────────────────────────────────────────
export interface SeverityCounts {
  ok: number;
  info: number;
  warn: number;
  high: number;
  error: number;
  crit: number;
  total: number;
}

export interface OptimizationCounts {
  queued: number;
  running: number;
  completed: number;
  failed: number;
}

export interface DashboardOverview {
  file_count: number;
  library_count: number;
  integration_count: number;
  integration_ok_count: number;
  rule_count: number;
  rule_enabled_count: number;
  severity_counts: SeverityCounts;
  issues_open: number;
  optimization_counts: OptimizationCounts;
  last_scan_at: string | null;
  total_size_bytes: number;
}

export interface DashboardSeries {
  days: number;
  issues_opened: number[];
  issues_resolved: number[];
  integrity_score: number[];
  files_seen: number[];
}

export interface LibrarySeverity {
  library_id: string;
  library_name: string;
  file_count: number;
  severity: SeverityCounts;
}

export interface IntegrationHealth {
  integration_id: string;
  name: string;
  kind: string;
  enabled: boolean;
  health_status: string;
  health_detail: string | null;
  health_checked_at: string | null;
}

export interface TopRule {
  rule_id: string;
  name: string;
  enabled: boolean;
  match_count: number;
}

export interface RecentScan {
  id: string;
  library_id: string;
  library_name: string;
  mode: string;
  status: string;
  files_seen: number;
  started_at: string | null;
  finished_at: string | null;
}

export interface RecentJobRun {
  id: string;
  job_kind: string;
  status: string;
  trigger: string;
  started_at: string;
  duration_ms: number | null;
  error: string | null;
}

export interface SidebarBadges {
  issuesOpen: number;
  rulesEnabled: number;
  activeOptimizations: number;
}

// Stage 26: library composition by codec / container.
export type CategoryGroup = "video_codec" | "container";

export interface CategoryBreakdown {
  key: string;
  label: string;
  group: CategoryGroup;
  file_count: number;
  total_size_bytes: number;
}

// ── Hooks ─────────────────────────────────────────────────────
export function useDashboardOverview() {
  return useQuery({
    queryKey: ["dashboard", "overview"],
    queryFn: () => apiClient.get<DashboardOverview>("/dashboard/overview"),
    staleTime: 15_000,
  });
}

export function useDashboardSeries(days = 30) {
  return useQuery({
    queryKey: ["dashboard", "series", days],
    queryFn: () => apiClient.get<DashboardSeries>(`/dashboard/series?days=${days}`),
    staleTime: 60_000,
  });
}

export function useDashboardLibraries() {
  return useQuery({
    queryKey: ["dashboard", "libraries"],
    queryFn: () => apiClient.get<LibrarySeverity[]>("/dashboard/libraries"),
    staleTime: 30_000,
  });
}

/** Stage 38 review fix — severity counts keyed by file category
 *  (media / subtitle / image / metadata / junk / unknown). Drives
 *  the Library Health card's Media vs Subtitles donut split so
 *  each panel reflects only the files it claims to. */
export function useDashboardSeverityByCategory() {
  return useQuery({
    queryKey: ["dashboard", "severity-by-category"],
    queryFn: () =>
      apiClient.get<Record<string, SeverityCounts>>(
        "/dashboard/severity-by-category",
      ),
    staleTime: 15_000,
  });
}

export function useDashboardIntegrations() {
  return useQuery({
    queryKey: ["dashboard", "integrations"],
    queryFn: () => apiClient.get<IntegrationHealth[]>("/dashboard/integrations"),
    staleTime: 30_000,
  });
}

export function useDashboardTopRules(limit = 5) {
  return useQuery({
    queryKey: ["dashboard", "top-rules", limit],
    queryFn: () => apiClient.get<TopRule[]>(`/dashboard/top-rules?limit=${limit}`),
    staleTime: 30_000,
  });
}

export function useDashboardRecentScans(limit = 5) {
  return useQuery({
    queryKey: ["dashboard", "recent-scans", limit],
    queryFn: () => apiClient.get<RecentScan[]>(`/dashboard/recent-scans?limit=${limit}`),
    staleTime: 15_000,
  });
}

export function useDashboardRecentJobRuns(limit = 5) {
  return useQuery({
    queryKey: ["dashboard", "recent-job-runs", limit],
    queryFn: () => apiClient.get<RecentJobRun[]>(`/dashboard/recent-job-runs?limit=${limit}`),
    staleTime: 15_000,
  });
}

export function useSidebarBadges() {
  return useQuery({
    queryKey: ["dashboard", "sidebar-badges"],
    queryFn: () => apiClient.get<SidebarBadges>("/dashboard/sidebar-badges"),
    staleTime: 30_000,
    // Slow refetch so the sidebar doesn't flicker; user actions invalidate
    // explicitly via mutation onSuccess.
    refetchInterval: 60_000,
  });
}

// Stage 26: library composition.
export function useDashboardCategories(limit = 12) {
  return useQuery({
    queryKey: ["dashboard", "categories", limit],
    queryFn: () =>
      apiClient.get<CategoryBreakdown[]>(
        `/dashboard/categories?limit=${limit}`,
      ),
    staleTime: 60_000,
  });
}

// ── v1.9 Stage 3.3 — library composition ──────────────────────

export interface CompositionRow {
  key: string;
  label: string;
  count: number;
  total_size_bytes: number;
}

export interface BitrateMatrixRow {
  library_id: string | null;
  library_name: string | null;
  resolution_key: string;
  video_codec: string | null;
  container: string | null;
  file_count: number;
  median_bitrate_kbps: number;
}

export interface Composition {
  resolutions: CompositionRow[];
  extensions: CompositionRow[];
  containers: CompositionRow[];
  subtitle_formats: CompositionRow[];
  subtitle_languages: CompositionRow[];
  audio_languages: CompositionRow[];
  unknown_tracks: { video_unknown_count: number; audio_unknown_count: number };
  subtitles_internal_external: { internal: number; external: number };
  orphan_count: number;
  bitrate_matrix: BitrateMatrixRow[];
}

/** v1.9 Stage 3.3 — the redesigned Categories card calls this in
 *  one shot instead of spraying nine GETs at the server. */
export function useDashboardComposition(libraryId: string | null = null) {
  const qs = libraryId
    ? `?library_id=${encodeURIComponent(libraryId)}`
    : "";
  return useQuery({
    queryKey: ["dashboard", "composition", libraryId],
    queryFn: () => apiClient.get<Composition>(`/dashboard/composition${qs}`),
    staleTime: 60_000,
  });
}

// ── v1.9 Stage 9.5.7 (OP-8 / OP-9) — language-preference surfaces ─

export interface ForeignAudioSummary {
  count: number;
  sample_ids: string[];
  preferred_audio_languages: string[];
  preferred_subtitle_languages: string[];
}

export interface IncompatibleMediaSummary {
  count: number;
  sample_ids: string[];
}

export function useDashboardForeignAudio() {
  return useQuery({
    queryKey: ["dashboard", "foreign-audio"],
    queryFn: () =>
      apiClient.get<ForeignAudioSummary>("/dashboard/foreign-audio"),
    staleTime: 60_000,
  });
}

export function useDashboardIncompatibleMedia() {
  return useQuery({
    queryKey: ["dashboard", "incompatible-media"],
    queryFn: () =>
      apiClient.get<IncompatibleMediaSummary>("/dashboard/incompatible-media"),
    staleTime: 60_000,
  });
}

// v1.11.1 — extra counters for the Needs-attention card.
// Three batched COUNT(*)s in one round-trip: files whose
// extension lives in the operator's executable allow-list,
// files with poor VT reputation (malicious / suspicious), and
// files in the junk/unknown classifier buckets. Pre-fix these
// counts didn't exist; the dashboard couldn't surface them.
export interface AttentionStats {
  executables_count: number;
  vt_suspicious_count: number;
  junk_unknown_count: number;
}

export function useDashboardAttentionStats() {
  return useQuery({
    queryKey: ["dashboard", "attention-stats"],
    queryFn: () =>
      apiClient.get<AttentionStats>("/dashboard/attention-stats"),
    staleTime: 60_000,
  });
}

// v1.11.1 — Silently-costing card aggregates.
//
// Four breakdowns over playback events in the trailing window:
// top video + audio codecs, top devices + their failure modes,
// top transcode reasons, and the per-stream bitrate split between
// direct-played and transcoded streams. Operators want to see
// "what's actually costing my CPU + bandwidth right now", not just
// "which titles transcoded most often".
export interface CodecCount {
  codec: string;
  count: number;
}

export interface DeviceTranscodes {
  device: string;
  count: number;
  top_reasons: string[];
}

export interface ReasonCount {
  reason: string;
  count: number;
}

export interface BitrateSplit {
  direct_play_kbps: number | null;
  transcode_kbps: number | null;
}

export interface TranscodeInsights {
  range_days: number;
  transcode_total: number;
  direct_play_total: number;
  top_video_codecs: CodecCount[];
  top_audio_codecs: CodecCount[];
  top_devices: DeviceTranscodes[];
  top_reasons: ReasonCount[];
  avg_bitrate_kbps: BitrateSplit;
}

export function useDashboardTranscodeInsights(days: number) {
  return useQuery({
    queryKey: ["dashboard", "transcode-insights", days],
    queryFn: () =>
      apiClient.get<TranscodeInsights>(
        `/dashboard/transcode-insights?days=${days}`,
      ),
    staleTime: 30_000,
  });
}

// ── v1.11.1 — Reclaim preview ──────────────────────────────────
//
// Operator-driven preview: pick target codec / container / bitrate
// + filters on the source pool (current codec, container, min size,
// min bitrate) and the backend returns the candidate count + total
// reclaim estimate + a top-N sample (biggest reclaim first). This
// is preview-only; the actual transcode is queued via the existing
// optimization-profile flow.
export interface ReclaimPreviewRequest {
  target_codec: string;
  target_container: string;
  target_bitrate_kbps: number;
  source_codecs?: string[];
  containers?: string[];
  min_size_bytes?: number | null;
  min_bitrate_kbps?: number | null;
}

export interface ReclaimPreviewSample {
  media_file_id: string;
  path: string;
  filename: string;
  current_size_bytes: number;
  est_new_size_bytes: number;
  est_reclaim_bytes: number;
  source_codec: string | null;
  container: string | null;
  source_bitrate_kbps: number;
}

export interface ReclaimPreview {
  candidate_count: number;
  total_current_bytes: number;
  total_target_bytes: number;
  est_reclaim_bytes: number;
  target_codec: string;
  target_container: string;
  target_bitrate_kbps: number;
  samples: ReclaimPreviewSample[];
}

// Uses ``useMutation`` semantics under the covers because the
// inputs change on every interaction; the dashboard owns when to
// re-fetch (debounced on form change). ``mutateAsync`` returns the
// preview payload so the caller can chain UI updates.
export function useDashboardReclaimPreview() {
  return useMutation({
    mutationFn: (body: ReclaimPreviewRequest) =>
      apiClient.post<ReclaimPreview>("/dashboard/reclaim-preview", body),
  });
}

// v1.11.1 (follow-up) — auto-firing query variant for the
// dashboard's Reclaimable pulse cell. The cell needs a live
// estimate the moment the page mounts; the mutation hook above
// won't fire on its own, so we expose a useQuery wrapper that
// keys off the (serialised) request body and POSTs the same
// endpoint. Default params target a typical 4K-heavy library
// (hevc / mkv / 6 Mbps, ≥15 Mbps source bitrate floor, ≥10 GB
// size floor) so the pulse number is "what a reasonable cleanup
// run would reclaim" — the operator refines those filters inside
// the drawer for an interactive preview.
export const RECLAIM_PULSE_DEFAULTS: ReclaimPreviewRequest = {
  target_codec: "hevc",
  target_container: "mkv",
  target_bitrate_kbps: 6000,
  min_size_bytes: 10_000_000_000,
  min_bitrate_kbps: 15_000,
};

export function useDashboardReclaimEstimate(
  body: ReclaimPreviewRequest = RECLAIM_PULSE_DEFAULTS,
) {
  return useQuery({
    queryKey: ["dashboard", "reclaim-preview", body],
    queryFn: () =>
      apiClient.post<ReclaimPreview>("/dashboard/reclaim-preview", body),
    // Library bytes shift on every scan, but not so fast that the
    // pulse needs sub-minute freshness. 60s is the same cadence
    // as the rest of the dashboard's slow-moving cards.
    staleTime: 60_000,
  });
}
