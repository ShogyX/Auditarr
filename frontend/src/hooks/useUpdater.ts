import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { invalidateRelated } from "@/lib/invalidate";
import { apiClient } from "@/services/apiClient";

// ── Types ─────────────────────────────────────────────────────
export type InstallMode = "docker" | "bare-metal" | "unmanaged";

export interface UpdaterStatus {
  installed_version: string;
  latest_version: string | null;
  has_update: boolean;
  last_checked_at: string | null;
  last_check_ok: boolean | null;
  last_check_detail: string | null;
  feed_url: string;
  apply_in_progress: boolean;
  // Stage 19: install-environment context.
  install_mode: InstallMode;
  apply_enabled: boolean;
  // v1.9.1 Stage 1.6 — populated for Docker installs with the
  // copy-paste-ready host commands the operator must run to
  // update. Null for bare-metal and unmanaged.
  manual_apply_command?: string | null;
  // v1.9.x — commit-feed identity. Populated when the configured
  // feed is the GitHub ``commits/<branch>`` endpoint (default).
  // ``latest_version`` stays null in that mode and the UI keys off
  // the short SHA + commit date instead.
  installed_commit_sha?: string | null;
  latest_commit_sha?: string | null;
  latest_commit_date?: string | null;
  latest_commit_message?: string | null;
}

export interface UpdateCheck {
  id: string;
  checked_at: string;
  ok: boolean;
  latest_version: string | null;
  latest_commit_sha?: string | null;
  latest_commit_date?: string | null;
  changelog: string | null;
  detail: string | null;
  feed_url: string;
}

export interface UpdateApply {
  id: string;
  status: string;
  from_version: string | null;
  to_version: string;
  started_at: string;
  finished_at: string | null;
  triggered_by_user_id: string | null;
  detail: string | null;
  error: string | null;
}

// ── Hooks ─────────────────────────────────────────────────────
//
// Every updater query opts into ``refetchOnWindowFocus``. The Updates
// panel lingers in a browser tab between operator visits; without
// this, a transient feed failure ("HTTP 404") stays painted on the
// Pill until the next ``refetchInterval`` tick fires, even though
// returning focus is the strongest signal the operator wants fresh
// state. With it, switching back to the tab kicks a refetch and the
// panel reconciles immediately.
export function useUpdaterStatus() {
  return useQuery({
    queryKey: ["updater", "status"],
    queryFn: () => apiClient.get<UpdaterStatus>("/updater/status"),
    // Poll every 30s so the sidebar badge picks up new release activity.
    refetchInterval: 30_000,
    staleTime: 15_000,
    refetchOnWindowFocus: true,
  });
}

export function useUpdateChecks(limit = 20) {
  return useQuery({
    queryKey: ["updater", "checks", limit],
    queryFn: () => apiClient.get<UpdateCheck[]>(`/updater/checks?limit=${limit}`),
    staleTime: 30_000,
    refetchOnWindowFocus: true,
  });
}

export function useUpdateApplies(limit = 20) {
  return useQuery({
    queryKey: ["updater", "applies", limit],
    queryFn: () => apiClient.get<UpdateApply[]>(`/updater/applies?limit=${limit}`),
    refetchInterval: 10_000,
    staleTime: 5_000,
    refetchOnWindowFocus: true,
  });
}

export function useTriggerCheck() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => apiClient.post<UpdateCheck>("/updater/check", {}),
    onSuccess: () => invalidateRelated(qc, "updater"),
  });
}

export function useRequestApply() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (to_version: string) =>
      apiClient.post<UpdateApply>("/updater/apply", { to_version }),
    onSuccess: () => invalidateRelated(qc, "updater"),
  });
}

export function useRollback() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (apply_id: string) =>
      apiClient.post<UpdateApply>(`/updater/applies/${apply_id}/rollback`, {}),
    onSuccess: () => invalidateRelated(qc, "updater"),
  });
}

// v1.9 Stage 1.2 — force-clear a stuck apply. The backend's
// status endpoint reaps stale rows automatically (default
// 30 min); this hook is the operator's manual lever for when
// they don't want to wait.
export function useForceClearApply() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (apply_id: string) =>
      apiClient.post<UpdateApply>(`/updater/applies/${apply_id}/force-clear`, {}),
    onSuccess: () => invalidateRelated(qc, "updater"),
  });
}
