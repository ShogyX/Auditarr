import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { invalidateRelated } from "@/lib/invalidate";
import { apiClient } from "@/services/apiClient";

export interface TagSummaryRow {
  name: string;
  source: string;
  file_count: number;
}

export interface TagDeleteRequest {
  name?: string;
  source?: string;
}

export interface TagDeleteResponse {
  deleted: number;
}

// v1.10 sweep — registry types.
// Review follow-up — ``source`` is owned server-side and locked
// to ``"manual"`` for this endpoint (the backend rejects callers
// who try to set it). Dropping the optional field from the
// request type keeps the call site honest.
export interface TagCreateRequest {
  name: string;
  description?: string | null;
}

export interface TagDefinitionRead {
  id: number;
  name: string;
  source: string;
  description: string | null;
}

/** v1.10 sweep — flat list of known tag names. Unions
 *  ``media_tags.name`` with the ``tag_definitions`` registry, so
 *  operator-registered tags surface in the autocomplete catalog
 *  before any rule has applied them. Used by the rule builder's
 *  tag combobox and the Settings → Tags management page. */
export function useTagNames() {
  return useQuery({
    queryKey: ["tags", "names"],
    queryFn: () => apiClient.get<string[]>("/tags"),
    staleTime: 30_000,
  });
}

export function useTagSummary() {
  return useQuery({
    queryKey: ["tags", "summary"],
    queryFn: () => apiClient.get<TagSummaryRow[]>("/tags/summary"),
    staleTime: 30_000,
  });
}

/** v1.10 sweep — register a tag in the catalog. Idempotent on name
 *  (duplicate request returns the existing row), so the combobox's
 *  "Create" affordance is safe to call from a stale tab. */
export function useCreateTag() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: TagCreateRequest) =>
      apiClient.post<TagDefinitionRead>("/tags", body),
    onSuccess: () => {
      invalidateRelated(qc, "tags");
    },
  });
}

export function useBulkDeleteTags() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: TagDeleteRequest) =>
      apiClient.post<TagDeleteResponse>("/tags/delete", body),
    onSuccess: () => {
      // Tags surface in: the catalog list (rule editor / automation
      // chip-input), the management table, and the Files page tag
      // column. Invalidate all of them.
      invalidateRelated(qc, "tags");
      invalidateRelated(qc, "media");
    },
  });
}
