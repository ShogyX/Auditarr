/**
 * v1.9 Stage 3.1 — distinct-values hook.
 *
 * Drives the ColumnFilterPopover on every filterable column
 * header. The popover queries here on open + on each
 * search-input keystroke (debounced by the caller via
 * ``staleTime`` plus a debounced ``prefix`` arg from the
 * component).
 *
 * Backend whitelist of legal ``field`` values is enforced
 * server-side; passing something not in the whitelist returns
 * 422 (the hook surfaces this as a normal React Query error).
 */

import { useQuery } from "@tanstack/react-query";

import { apiClient } from "@/services/apiClient";

export interface DistinctValueRead {
  /** ``null`` = the bucket of files where this column IS NULL.
   *  The popover renders it as "(none)". */
  value: string | null;
  count: number;
}

export interface DistinctValuesResponse {
  field: string;
  values: DistinctValueRead[];
  truncated: boolean;
}

export type DistinctScope = "all" | "media" | "non-media";

export interface UseMediaDistinctOptions {
  libraryId?: string | null;
  prefix?: string | null;
  /** Pass ``false`` to suspend the query — useful while the
   *  popover is closed so we don't keep hammering the endpoint. */
  enabled?: boolean;
  /** Mirrors the Files page scope tri-state. When set the
   *  popover only counts rows in that scope, so switching to
   *  "non-media" reveals subtitle / nfo / jpg extensions instead
   *  of the media-only default. */
  scope?: DistinctScope | null;
  /** Comma-separated category list, e.g. ``"subtitle,junk"``.
   *  When set it overrides ``scope`` (same precedence as the
   *  listing endpoint). */
  category?: string | null;
}

export function useMediaDistinct(
  field: string,
  {
    libraryId = null,
    prefix = null,
    enabled = true,
    scope = null,
    category = null,
  }: UseMediaDistinctOptions = {},
) {
  return useQuery({
    queryKey: ["media", "distinct", field, libraryId, prefix, scope, category],
    queryFn: () => {
      const params = new URLSearchParams({ field });
      if (libraryId) params.set("library_id", libraryId);
      if (prefix && prefix.trim()) params.set("prefix", prefix.trim());
      if (scope) params.set("scope", scope);
      if (category && category.trim()) params.set("category", category.trim());
      return apiClient.get<DistinctValuesResponse>(
        `/media/distinct?${params.toString()}`,
      );
    },
    enabled,
    // 60s staleTime so re-opening the popover within a minute
    // skips the network round-trip. Counts can drift if the
    // scanner is running concurrently, but a stale-by-a-minute
    // count is still strictly better than a blocking spinner
    // every time the operator clicks the filter icon.
    staleTime: 60_000,
  });
}
