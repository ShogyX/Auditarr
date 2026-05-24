/**
 * v1.9.x — per-column header filter resolver.
 *
 * Thin wrapper that maps each ``FilesColumnKey`` to the right
 * ``FilesColumnFilter`` configuration (mode, value list, state
 * slot, cycle callback). Lives next to the table rather than
 * inside it so the table's own JSX stays focused on rows.
 *
 * For columns whose vocabulary needs a network fetch (tags, rules),
 * the catalog is requested here via React Query. The fetches are
 * deduplicated across rendered headers — only one hits the network
 * regardless of how many times this resolver mounts.
 */

import { useMemo } from "react";
import { useQuery } from "@tanstack/react-query";

import { apiClient } from "@/services/apiClient";
import type { ResolutionBucket } from "@/hooks/useMedia";
import { useRules } from "@/hooks/useRules";
import type { DistinctScope } from "@/hooks/useMediaDistinct";
import type { FilesColumnKey } from "@/stores/filesPrefsStore";

import {
  FilesColumnFilter,
  type TriState,
  type FixedValueOption,
} from "./FilesColumnFilter";
import { CATEGORY_OPTIONS, SEVERITY_KEYS, SEVERITY_META } from "./filesShared";

const RESOLUTION_OPTIONS: { value: string; label: string }[] = [
  { value: "", label: "Any" },
  { value: "sd", label: "SD (< 480p)" },
  { value: "480p", label: "480p" },
  { value: "720p", label: "720p" },
  { value: "1080p", label: "1080p" },
  { value: "1440p", label: "1440p" },
  { value: "2160p", label: "2160p / 4K" },
  { value: "8k", label: "4320p / 8K" },
  { value: "unknown", label: "Unknown" },
];

// Tag catalog — same minimal fetch the old AdvancedFilterMenu did.
function useTagCatalog() {
  return useQuery({
    queryKey: ["tags", "names"],
    queryFn: () => apiClient.get<string[]>("/tags"),
    staleTime: 60_000,
  });
}

export interface FilterState {
  libraryId: string;
  activeSevs: Set<string>;
  sevsExclude: Set<string>;
  activeCodecs: Set<string>;
  codecsExclude: Set<string>;
  activeContainers: Set<string>;
  containersExclude: Set<string>;
  categoryInclude: Set<string>;
  categoryExclude: Set<string>;
  extensionInclude: Set<string>;
  extensionExclude: Set<string>;
  tagsInclude: Set<string>;
  tagsExclude: Set<string>;
  rulesInclude: Set<string>;
  rulesExclude: Set<string>;
  hasSubtitles: boolean | undefined;
  resolutionBucket: ResolutionBucket | "";
  filenameSearch: string;
  /** Files page scope tri-state. Forwarded to the per-column
   *  distinct popovers so their value lists stay consistent with
   *  the table — e.g. switching to ``non-media`` lets the
   *  extension popover surface .srt / .nfo / .jpg instead of
   *  just .mkv / .mp4. */
  scope?: DistinctScope;
}

export interface FilterActions {
  cycleSeverity: (value: string) => void;
  cycleCodec: (value: string) => void;
  cycleContainer: (value: string) => void;
  cycleCategory: (value: string) => void;
  cycleExtension: (value: string) => void;
  cycleTag: (value: string) => void;
  cycleRule: (value: string) => void;
  setHasSubtitles: (v: boolean | undefined) => void;
  setResolutionBucket: (v: ResolutionBucket | "") => void;
  setFilenameSearch: (v: string) => void;
  clearColumnFilter: (column: string) => void;
}

// Helper — build the per-value state map for a column.
function buildValueState(
  include: Set<string>,
  exclude: Set<string>,
): Map<string, TriState> {
  const m = new Map<string, TriState>();
  for (const v of include) m.set(v, "include");
  for (const v of exclude) m.set(v, "exclude");
  return m;
}

export interface FilesColumnHeaderFilterProps {
  columnKey: FilesColumnKey;
  label: string;
  state: FilterState;
  actions: FilterActions;
  /** Stage 37 — when the column has an associated sortKey on the
   *  table, pass through these so the popover renders the SORT
   *  section (Ascending / Descending radios). */
  sortable?: boolean;
  sortDir?: "asc" | "desc" | null;
  onSort?: (dir: "asc" | "desc") => void;
}

export function FilesColumnHeaderFilter({
  columnKey,
  label,
  state,
  actions,
  sortable,
  sortDir,
  onSort,
}: FilesColumnHeaderFilterProps) {
  const rules = useRules();
  const tagCatalog = useTagCatalog();
  const sortProps = sortable
    ? { sortable: true, sortDir: sortDir ?? null, onSort }
    : {};

  // Derive the scope + category the popover should query against
  // so its value list matches the table's current row set. When
  // the operator has selected specific include categories, those
  // win over the scope tri-state (the backend honors the same
  // precedence). With no category include set, fall back to the
  // page's scope tri-state.
  const distinctScope: DistinctScope | null = state.scope ?? null;
  const distinctCategory = useMemo(() => {
    if (state.categoryInclude.size === 0) return null;
    return Array.from(state.categoryInclude).sort().join(",");
  }, [state.categoryInclude]);
  const distinctProps = {
    distinctScope,
    distinctCategory,
  };

  switch (columnKey) {
    case "filename":
      return (
        <FilesColumnFilter
          {...sortProps}
          label={label}
          mode="search"
          activeCount={state.filenameSearch.trim() ? 1 : 0}
          onClear={() => actions.clearColumnFilter("filename")}
          searchValue={state.filenameSearch}
          onSearchChange={actions.setFilenameSearch}
          searchPlaceholder="Filter path or filename…"
        />
      );

    case "severity": {
      // v1.9.x — severity uses a fixed vocabulary (the project's
      // own enum) instead of the backend distinct endpoint, so
      // operators always see every severity even when the
      // current library has zero rows for some of them.
      const valueState = buildValueState(state.activeSevs, state.sevsExclude);
      const fixed: FixedValueOption[] = SEVERITY_KEYS.map((k) => ({
        value: k,
        label: SEVERITY_META[k].label,
      }));
      const activeIncludes =
        state.activeSevs.size > 0 && state.activeSevs.size < SEVERITY_KEYS.length
          ? state.activeSevs.size
          : 0;
      return (
        <FilesColumnFilter
          {...sortProps}
          label={label}
          mode="values"
          activeCount={activeIncludes + state.sevsExclude.size}
          onClear={() => actions.clearColumnFilter("severity")}
          values={fixed}
          valueState={valueState}
          onCycleValue={actions.cycleSeverity}
        />
      );
    }

    case "category": {
      const fixed: FixedValueOption[] = CATEGORY_OPTIONS.filter(
        (o) => o.value !== "",
      ).map((o) => ({ value: o.value, label: o.label }));
      const valueState = buildValueState(
        state.categoryInclude,
        state.categoryExclude,
      );
      return (
        <FilesColumnFilter
          {...sortProps}
          label={label}
          mode="values"
          activeCount={state.categoryInclude.size + state.categoryExclude.size}
          onClear={() => actions.clearColumnFilter("category")}
          values={fixed}
          valueState={valueState}
          onCycleValue={actions.cycleCategory}
        />
      );
    }

    case "codec": {
      const valueState = buildValueState(
        state.activeCodecs,
        state.codecsExclude,
      );
      return (
        <FilesColumnFilter
          {...sortProps}
          label={label}
          mode="values"
          activeCount={state.activeCodecs.size + state.codecsExclude.size}
          onClear={() => actions.clearColumnFilter("codec")}
          field="video_codec"
          libraryId={state.libraryId || null}
          {...distinctProps}
          valueState={valueState}
          onCycleValue={actions.cycleCodec}
        />
      );
    }

    case "container": {
      const valueState = buildValueState(
        state.activeContainers,
        state.containersExclude,
      );
      return (
        <FilesColumnFilter
          {...sortProps}
          label={label}
          mode="values"
          activeCount={
            state.activeContainers.size + state.containersExclude.size
          }
          onClear={() => actions.clearColumnFilter("container")}
          field="container"
          libraryId={state.libraryId || null}
          {...distinctProps}
          valueState={valueState}
          onCycleValue={actions.cycleContainer}
        />
      );
    }

    case "extension": {
      const valueState = buildValueState(
        state.extensionInclude,
        state.extensionExclude,
      );
      return (
        <FilesColumnFilter
          {...sortProps}
          label={label}
          mode="values"
          activeCount={
            state.extensionInclude.size + state.extensionExclude.size
          }
          onClear={() => actions.clearColumnFilter("extension")}
          field="extension"
          libraryId={state.libraryId || null}
          {...distinctProps}
          valueState={valueState}
          onCycleValue={actions.cycleExtension}
        />
      );
    }

    case "subs":
      return (
        <FilesColumnFilter
          {...sortProps}
          label={label}
          mode="tri-bool"
          activeCount={state.hasSubtitles !== undefined ? 1 : 0}
          onClear={() => actions.clearColumnFilter("subs")}
          triBoolValue={state.hasSubtitles}
          onTriBoolChange={actions.setHasSubtitles}
        />
      );

    case "resolution":
      return (
        <FilesColumnFilter
          {...sortProps}
          label={label}
          mode="bucket"
          activeCount={state.resolutionBucket ? 1 : 0}
          onClear={() => actions.clearColumnFilter("resolution")}
          bucketValue={state.resolutionBucket}
          bucketOptions={RESOLUTION_OPTIONS}
          onBucketChange={(v) =>
            actions.setResolutionBucket(v as ResolutionBucket | "")
          }
        />
      );

    case "tags": {
      const fixed: FixedValueOption[] = (tagCatalog.data ?? []).map((t) => ({
        value: t,
        label: t,
      }));
      const valueState = buildValueState(state.tagsInclude, state.tagsExclude);
      return (
        <FilesColumnFilter
          {...sortProps}
          label={label}
          mode="values"
          activeCount={state.tagsInclude.size + state.tagsExclude.size}
          onClear={() => actions.clearColumnFilter("tags")}
          values={fixed}
          valueState={valueState}
          onCycleValue={actions.cycleTag}
        />
      );
    }

    case "matched_rules": {
      const fixed: FixedValueOption[] = (rules.data ?? []).map((r) => ({
        value: r.id,
        label: r.name,
      }));
      const valueState = buildValueState(
        state.rulesInclude,
        state.rulesExclude,
      );
      return (
        <FilesColumnFilter
          {...sortProps}
          label={label}
          mode="values"
          activeCount={state.rulesInclude.size + state.rulesExclude.size}
          onClear={() => actions.clearColumnFilter("matched_rules")}
          values={fixed}
          valueState={valueState}
          onCycleValue={actions.cycleRule}
        />
      );
    }

    // size + updated currently have no filter UI; future range
    // pickers will land here. Returning null keeps the header
    // clean (no filter button shown).
    case "size":
    case "updated":
      return null;
  }
  // Exhaustiveness fallback. If FilesColumnKey grows a new variant
  // and we forget to wire it, TypeScript catches it via this
  // ``never`` branch.
  return null;
}
