/**
 * v1.11 — extension-classifier hooks.
 *
 * Drives the Libraries-page "Extension filter" card. Two queries
 * + three mutations:
 *
 *   - ``useClassifierExtensions``  — GET the full classifier map.
 *     Returns groups of extensions keyed by category, with the
 *     operator's override layered in so the UI can show the
 *     effective probe decision.
 *   - ``useExtensionRules``        — GET the rule rows so we can
 *     surface the rule_id when editing.
 *   - ``useUpsertExtensionRule``   — POST + PATCH wrapper that
 *     creates a rule when none exists for the extension and
 *     PATCHes the existing one otherwise. The UI calls this with
 *     ``{extension, disposition?, probe_override?, enabled?}``.
 *   - ``useDeleteExtensionRule``   — DELETE by id, used by the
 *     "Clear override" affordance on each row.
 */

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { apiClient } from "@/services/apiClient";
import { invalidateRelated } from "@/lib/invalidate";
import { toast } from "@/lib/toast";

export interface ExtensionRule {
  id: string;
  extension: string;
  disposition: string;
  enabled: boolean;
  probe_override: string | null;
  category_override: string | null;
}

export type ClassifierCategory =
  | "media"
  | "subtitle"
  | "image"
  | "metadata"
  | "junk"
  | "unknown";

export type CategoryOverride = "subtitle" | "image" | "metadata" | "junk";

export interface ClassifierExtensionRow {
  extension: string;
  default_category: ClassifierCategory;
  default_probed: boolean;
  rule_id: string | null;
  user_disposition: string | null;
  user_probe_override: string | null;
  user_category_override: string | null;
  effective_category: ClassifierCategory;
  effective_probed: boolean;
}

export interface ClassifierCategoryGroup {
  category: string;
  extensions: ClassifierExtensionRow[];
}

export interface ClassifierExtensionList {
  groups: ClassifierCategoryGroup[];
}

export function useClassifierExtensions() {
  return useQuery<ClassifierExtensionList>({
    queryKey: ["extension-rules", "classifier"],
    queryFn: () =>
      apiClient.get<ClassifierExtensionList>(
        "/system/extension-rules/classifier",
      ),
    staleTime: 30_000,
  });
}

export interface HashStatus {
  hashed: number;
  pending: number;
  omitted: number;
  orphaned: number;
  total: number;
  configured_extensions: string[];
}

export function useHashStatus() {
  return useQuery<HashStatus>({
    queryKey: ["hash-status"],
    queryFn: () => apiClient.get<HashStatus>("/system/hash-status"),
    // Refresh every 15 seconds so the operator can watch the
    // background tick drain pending files in near-real-time
    // without thrashing the API.
    refetchInterval: 15_000,
    refetchIntervalInBackground: false,
    staleTime: 5_000,
  });
}

export function useExtensionRules() {
  return useQuery<ExtensionRule[]>({
    queryKey: ["extension-rules"],
    queryFn: () => apiClient.get<ExtensionRule[]>("/system/extension-rules"),
    staleTime: 30_000,
  });
}

interface UpsertInput {
  extension: string;
  ruleId: string | null;
  disposition?: string;
  probeOverride?: "force" | "skip" | "clear" | null;
  categoryOverride?: CategoryOverride | "clear" | null;
  enabled?: boolean;
}

export function useUpsertExtensionRule() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async ({
      extension,
      ruleId,
      disposition,
      probeOverride,
      categoryOverride,
      enabled,
    }: UpsertInput) => {
      if (ruleId) {
        // PATCH existing row.
        const patch: Record<string, unknown> = {};
        if (disposition !== undefined) patch.disposition = disposition;
        if (probeOverride !== undefined)
          patch.probe_override = probeOverride;
        if (categoryOverride !== undefined)
          patch.category_override = categoryOverride;
        if (enabled !== undefined) patch.enabled = enabled;
        return apiClient.patch<ExtensionRule>(
          `/system/extension-rules/${ruleId}`,
          patch,
        );
      }
      // No row yet — POST a new one. ``disposition`` is required by
      // the API; default to ``stats_only`` so a "probe_override-only"
      // edit doesn't accidentally flip the file to ``ignore`` /
      // ``malicious``.
      return apiClient.post<ExtensionRule>("/system/extension-rules", {
        extension,
        disposition: disposition ?? "stats_only",
        enabled: enabled ?? true,
        probe_override:
          probeOverride === "clear" || probeOverride === undefined
            ? null
            : probeOverride,
        category_override:
          categoryOverride === "clear" || categoryOverride === undefined
            ? null
            : categoryOverride,
      });
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["extension-rules"] });
      qc.invalidateQueries({ queryKey: ["extension-rules", "classifier"] });
      invalidateRelated(qc, "runtime-setting");
    },
    onError: (err) => {
      toast(`Could not update extension rule: ${(err as Error).message}`, "error");
    },
  });
}

export function useDeleteExtensionRule() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (ruleId: string) =>
      apiClient.delete(`/system/extension-rules/${ruleId}`),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["extension-rules"] });
      qc.invalidateQueries({ queryKey: ["extension-rules", "classifier"] });
    },
    onError: (err) => {
      toast(`Delete failed: ${(err as Error).message}`, "error");
    },
  });
}
