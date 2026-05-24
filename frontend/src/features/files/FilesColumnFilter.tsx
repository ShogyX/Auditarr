/**
 * v1.9.x Files-page column-header filter popover.
 *
 * Replaces three separate pre-redesign surfaces:
 *
 *   * ``AdvancedFilterMenu`` (tags / rules / subs / resolution)
 *   * ``CodecFilterMenu`` (codec / container)
 *   * the optional per-column text-input row in ``FilesTable``
 *
 * Each filterable column header now mounts one of these popovers
 * next to its sort indicator. Click → popover opens scoped to that
 * column. Three filter modes share one shell so the operator sees
 * the same UX everywhere:
 *
 *   * **search** — free-text contains/equality (filename,
 *     extension). One debounced text input writes a single string.
 *   * **values** — multi-select with tri-state include/exclude.
 *     Each row is one distinct value (backend-driven via
 *     ``useMediaDistinct`` when ``field`` is provided, or a fixed
 *     list when ``values`` is provided). Clicking the row cycles
 *     off → include → exclude → off. Includes render green, excludes
 *     red, off renders neutral.
 *   * **tri-bool** — three pills: Any / Yes / No. Used for the
 *     ``has_subtitles`` column.
 *   * **bucket** — a select dropdown for the ``resolution_bucket``
 *     column.
 *
 * The popover header carries the column label + a Clear button
 * that wipes every state slot the column owns.
 *
 * State lives in the parent (the FilesPage hook) so the URL query
 * string and React Query cache key stay the single source of
 * truth. The popover emits one event per toggle.
 */

import { useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";

import { Button } from "@/components/ui/Button";
import { Icon } from "@/components/ui/Icon";
import { EmptyState, LoadingState } from "@/components/ui/States";
import {
  useMediaDistinct,
  type DistinctScope,
} from "@/hooks/useMediaDistinct";
import { cn } from "@/lib/cn";

// ── Tri-state per-value selection ────────────────────────────
//
// The chip on each value row cycles through three states. The
// popover doesn't own the state; it asks the parent what state
// each value is in (``valueState``) and emits a single ``onCycle``
// event when the operator clicks a row.
export type TriState = "off" | "include" | "exclude";

export function nextTriState(current: TriState): TriState {
  if (current === "off") return "include";
  if (current === "include") return "exclude";
  return "off";
}

// ── Fixed value list (severity, category, resolution) ───────
export interface FixedValueOption {
  value: string;
  label: string;
}

// ── Boolean tri-state ────────────────────────────────────────
const BOOL_OPTIONS: { v: boolean | undefined; label: string }[] = [
  { v: undefined, label: "Any" },
  { v: true, label: "Yes" },
  { v: false, label: "No" },
];

export type FilesColumnFilterMode = "search" | "values" | "tri-bool" | "bucket";

export interface FilesColumnFilterProps {
  /** Column label shown in the popover head + trigger aria-label. */
  label: string;

  /** Filter mode — picks which inner UI renders. */
  mode: FilesColumnFilterMode;

  /** Number of active filter axes set on this column. Drives the
   *  active-state pill on the trigger button. */
  activeCount: number;

  /** Reset every state slot this column owns. */
  onClear: () => void;

  // ── ``search`` mode ─────────────────────────────────────
  searchValue?: string;
  onSearchChange?: (v: string) => void;
  searchPlaceholder?: string;

  // ── ``values`` mode ─────────────────────────────────────
  /** Backend-distinct field name (e.g. ``video_codec``). When set,
   *  the popover fetches values via ``useMediaDistinct``. Mutually
   *  exclusive with ``values``. */
  field?: string;
  /** Fixed value list — supplied for columns whose vocabulary
   *  isn't enumerable from a single SQL column (severity, category,
   *  tags-by-name, rules-by-id). */
  values?: FixedValueOption[];
  /** Optional library scope for the distinct fetch. */
  libraryId?: string | null;
  /** Mirrors the Files page scope tri-state. Forwarded to
   *  ``useMediaDistinct`` so the popover's available values
   *  reflect the same scope the table is showing — switching to
   *  non-media reveals subtitle / nfo / jpg extensions instead
   *  of just the media set. */
  distinctScope?: DistinctScope | null;
  /** Comma-separated category list to scope the popover by
   *  (overrides ``distinctScope``). */
  distinctCategory?: string | null;
  /** Current state per value. The popover walks each option's
   *  ``value`` through this map; missing entries are treated as
   *  ``"off"``. */
  valueState?: Map<string, TriState>;
  onCycleValue?: (value: string) => void;
  /** When true, every value chip in this column supports the full
   *  off → include → exclude → off cycle. When false, the chip is
   *  toggle-only (off ↔ include) — used for columns whose backend
   *  has no exclude support yet. */
  allowExclude?: boolean;

  // ── ``tri-bool`` mode ───────────────────────────────────
  triBoolValue?: boolean | undefined;
  onTriBoolChange?: (v: boolean | undefined) => void;

  // ── ``bucket`` mode ─────────────────────────────────────
  bucketValue?: string;
  bucketOptions?: { value: string; label: string }[];
  onBucketChange?: (v: string) => void;

  // ── Stage 20 — optional SORT section ────────────────────
  /** Render the SORT radio section at the top of the popover.
   *  Wired up when the column has an associated sortKey on the
   *  table. Toggling a radio fires ``onSort`` with the direction. */
  sortable?: boolean;
  sortDir?: "asc" | "desc" | null;
  onSort?: (dir: "asc" | "desc") => void;
}

export function FilesColumnFilter(props: FilesColumnFilterProps) {
  const {
    label,
    mode,
    activeCount,
    onClear,
  } = props;
  const [open, setOpen] = useState(false);
  const rootRef = useRef<HTMLDivElement | null>(null);
  const popoverRef = useRef<HTMLDivElement | null>(null);
  const [coords, setCoords] = useState<{ top: number; left: number } | null>(
    null,
  );

  // The Files table sits inside ``.files-table-wrap`` which has
  // ``overflow-x: auto`` — an ancestor with non-visible overflow
  // creates a clipping context for ``position: absolute`` children.
  // Portal the popover to ``document.body`` and position it with
  // ``position: fixed`` relative to the trigger's bounding rect so
  // it can extend outside the table.
  useEffect(() => {
    if (!open) return;
    const trigger = rootRef.current?.querySelector(
      "button[aria-expanded]",
    ) as HTMLElement | null;
    if (!trigger) return;
    const rect = trigger.getBoundingClientRect();
    const popoverWidth = 300; // matches the dialog max-width
    // Anchor the popover's right edge to the trigger's right edge
    // so it grows leftward, never falling off the right of the
    // viewport. Clamp to keep it on-screen on the left too.
    const left = Math.max(8, rect.right - popoverWidth);
    const top = rect.bottom + 4;
    setCoords({ top, left });
  }, [open]);

  // Click-outside + Escape close. The popover is portaled out so
  // both the trigger and the popover have to be checked.
  //
  // Stage 37 review fix — the previous implementation deferred the
  // close decision via requestAnimationFrame. That introduced a
  // race: clicking a value row triggers a parent state update +
  // re-render, and by the time the RAF callback runs, the target
  // DOM node has been detached and remounted. ``popoverRef.current
  // .contains(detachedTarget)`` is then ``false`` even though the
  // click was conceptually inside the popover, so the popover
  // closes.
  //
  // The fix is to make the decision SYNCHRONOUSLY at pointerdown,
  // before React processes the click and re-renders. At that
  // moment the DOM is stable and ``contains()`` reflects the
  // gesture's actual origin. We also short-circuit immediately
  // on the click target being either the trigger or anywhere
  // under the portaled popover wrapper.
  useEffect(() => {
    if (!open) return;
    const onDoc = (e: Event) => {
      const target = e.target as Node | null;
      if (!target) return;
      if (rootRef.current?.contains(target)) return;
      if (popoverRef.current?.contains(target)) return;
      setOpen(false);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false);
    };
    // ``pointerdown`` fires before ``mousedown`` and before
    // React's synthetic ``onClick`` chain — the perfect place to
    // observe the gesture's origin while the DOM is still stable.
    document.addEventListener("pointerdown", onDoc, true);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("pointerdown", onDoc, true);
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);

  return (
    <div ref={rootRef} className="relative inline-block">
      <button
        type="button"
        onClick={(e) => {
          // Don't bubble up to the sort handler on the <th>.
          e.stopPropagation();
          setOpen((o) => !o);
        }}
        className={cn(
          "files-th-filter-trigger inline-flex items-center gap-1 px-1 py-0.5 rounded",
          "text-muted-2 hover:text-text hover:bg-[var(--hover)] transition-colors",
          activeCount > 0 && "text-accent",
        )}
        aria-label={`Filter ${label}${activeCount ? ` (${activeCount} active)` : ""}`}
        title={`Filter ${label}`}
        aria-expanded={open}
      >
        <Icon name="filter" size={11} />
        {activeCount > 0 ? (
          <span
            className={cn(
              "text-[9.5px] font-mono leading-none px-1 rounded-full",
              "bg-accent/15 text-accent border border-accent/30",
            )}
          >
            {activeCount}
          </span>
        ) : null}
      </button>

      {open && coords
        ? createPortal(
            <div
              ref={popoverRef}
              onClick={(e) => e.stopPropagation()}
              // Stage 37 — the document-level click-outside listener
              // fires on ``mousedown``, which bubbles before our
              // ``onClick`` runs. Block it at the source so a row
              // click never reaches the document handler — the
              // popover only closes on outside clicks or the Apply /
              // Clear / Escape paths now.
              onMouseDown={(e) => e.stopPropagation()}
              style={{
                position: "fixed",
                top: coords.top,
                left: coords.left,
                width: 300,
              }}
              className="z-[80] rounded-md border border-border bg-surface shadow-lg"
              role="dialog"
              aria-label={`Filter ${label}`}
            >
              {/* Stage 20 — optional SORT section, matching the new
                  design's combined sort + filter popover.
                  Stage 37 review fix — wrap in a proper
                  ``role="radiogroup"`` and let each SortRadio
                  expose ``role="radio"`` with ``aria-checked`` so
                  screen readers announce the group + the current
                  selection. */}
              {props.sortable && props.onSort ? (
                <div className="px-3 pt-2.5 pb-1.5">
                  <div
                    id={`sort-label-${label}`}
                    className="text-[10px] uppercase tracking-[0.08em] text-muted font-mono mb-1.5"
                  >
                    Sort
                  </div>
                  <div
                    role="radiogroup"
                    aria-labelledby={`sort-label-${label}`}
                    className="flex items-center gap-3"
                  >
                    <SortRadio
                      label="Ascending"
                      checked={props.sortDir === "asc"}
                      onClick={() => props.onSort?.("asc")}
                    />
                    <SortRadio
                      label="Descending"
                      checked={props.sortDir === "desc"}
                      onClick={() => props.onSort?.("desc")}
                    />
                  </div>
                </div>
              ) : null}

              {/* Section divider between SORT and FILTER. */}
              {props.sortable && props.onSort ? (
                <div className="h-px bg-border mx-3 my-1.5" />
              ) : null}

              {/* Section label — matches the reference's
                  "FILTER BY LIBRARY" treatment. */}
              <div className="px-3 pt-1.5 pb-0.5">
                <div className="text-[10px] uppercase tracking-[0.08em] text-muted font-mono">
                  Filter by {label}
                </div>
              </div>

              {mode === "search" ? (
                <SearchInner {...props} />
              ) : mode === "values" ? (
                <ValuesInner {...props} />
              ) : mode === "tri-bool" ? (
                <TriBoolInner {...props} />
              ) : mode === "bucket" ? (
                <BucketInner {...props} />
              ) : null}

              {/* Stage 20 — bottom action bar with Clear / Apply.
                  Apply just closes the popover (filters already
                  apply incrementally as the operator toggles).
                  Mirrors the design's footer treatment. */}
              <div className="px-3 py-2 border-t border-border flex items-center justify-end gap-2">
                <Button
                  size="sm"
                  variant="ghost"
                  onClick={onClear}
                  disabled={activeCount === 0}
                  title="Clear this column's filter"
                >
                  Clear
                </Button>
                <Button
                  size="sm"
                  variant="primary"
                  onClick={() => setOpen(false)}
                  title="Apply and close"
                >
                  Apply
                </Button>
              </div>
            </div>,
            document.body,
          )
        : null}
    </div>
  );
}

function SortRadio({
  label,
  checked,
  onClick,
}: {
  label: string;
  checked: boolean;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      role="radio"
      aria-checked={checked}
      onClick={onClick}
      className={cn(
        "inline-flex items-center gap-1.5 text-[12.5px]",
        checked ? "text-text" : "text-muted hover:text-text-2",
      )}
    >
      <span
        className={cn(
          "inline-flex items-center justify-center w-3 h-3 rounded-full border",
          checked
            ? "border-accent"
            : "border-border-strong",
        )}
        aria-hidden
      >
        {checked ? (
          <span className="w-1.5 h-1.5 rounded-full bg-accent" />
        ) : null}
      </span>
      {label}
    </button>
  );
}

// ── ``search`` mode ─────────────────────────────────────────
function SearchInner({
  searchValue = "",
  onSearchChange,
  searchPlaceholder = "Search…",
}: FilesColumnFilterProps) {
  return (
    <div className="px-3 py-2.5">
      <input
        type="text"
        value={searchValue}
        onChange={(e) => onSearchChange?.(e.target.value)}
        placeholder={searchPlaceholder}
        className="w-full px-2 h-7 rounded-[6px] bg-surface-sunk border border-border text-[12px]"
        aria-label="Filter by text"
        autoFocus
      />
      <div className="text-[11px] text-muted-2 mt-1.5">
        Case-insensitive substring match.
      </div>
    </div>
  );
}

// ── ``values`` mode ─────────────────────────────────────────
function ValuesInner({
  field,
  values,
  libraryId = null,
  distinctScope = null,
  distinctCategory = null,
  valueState,
  onCycleValue,
  allowExclude = true,
}: FilesColumnFilterProps) {
  const [search, setSearch] = useState("");
  const [debounced, setDebounced] = useState("");

  // 200ms debounce — same lag as the rest of the app's incremental
  // filtering.
  useEffect(() => {
    const t = setTimeout(() => setDebounced(search), 200);
    return () => clearTimeout(t);
  }, [search]);

  const distinct = useMediaDistinct(field ?? "", {
    libraryId,
    prefix: debounced || null,
    enabled: !!field,
    scope: distinctScope,
    category: distinctCategory,
  });

  // Resolve the value list for the rows. Either backend-distinct
  // (with counts) or the caller-supplied fixed list (no counts).
  type Row = { key: string; label: string; count: number | null };
  const rows: Row[] = useMemo(() => {
    if (field) {
      const data = distinct.data?.values ?? [];
      const filtered = data.filter((v) => {
        if (!debounced) return true;
        const key = v.value ?? "(none)";
        return key.toLowerCase().includes(debounced.toLowerCase());
      });
      return filtered.map((v) => ({
        key: v.value ?? "(none)",
        label: v.value ?? "(none)",
        count: v.count,
      }));
    }
    const list = values ?? [];
    const needle = debounced.toLowerCase();
    return list
      .filter((v) => !needle || v.label.toLowerCase().includes(needle))
      .map((v) => ({ key: v.value, label: v.label, count: null }));
  }, [field, values, distinct.data, debounced]);

  const stateOf = (key: string): TriState =>
    valueState?.get(key) ?? "off";

  // Stage 20 — Select-all bulk action. The Cycle helper rotates
  // off→include→exclude→off; calling it the right number of times
  // forces a row to a specific target state without surprises.
  // (Calling once on an "exclude" row would land on "off"; calling
  // twice lands on "include", and so on.)
  const allIncluded =
    rows.length > 0 && rows.every((r) => stateOf(r.key) === "include");

  function cycleTo(target: TriState, current: TriState) {
    // Number of cycle clicks to reach ``target`` from ``current``.
    const order: TriState[] = ["off", "include", "exclude"];
    const from = order.indexOf(current);
    const to = order.indexOf(target);
    return (to - from + 3) % 3;
  }

  function onSelectAll() {
    // Click semantics: ON → all included; OFF (when allIncluded) →
    // every row to "off" regardless of whether it was include or
    // exclude. This avoids the old destructive bug where mixed
    // state could end up "all excluded".
    const target: TriState = allIncluded ? "off" : "include";
    for (const r of rows) {
      const current = stateOf(r.key);
      const ticks = cycleTo(target, current);
      for (let i = 0; i < ticks; i++) onCycleValue?.(r.key);
    }
  }

  return (
    <>
      <div className="px-3 py-1.5">
        <input
          type="text"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          placeholder="Search values…"
          className="w-full px-2 h-7 rounded-[6px] bg-surface-sunk border border-border text-[12px]"
          aria-label="Search values"
          autoFocus
        />
      </div>
      <div className="max-h-64 overflow-y-auto">
        {field && distinct.isLoading ? (
          <div className="px-3 py-3">
            <LoadingState label="Loading values…" />
          </div>
        ) : field && distinct.isError ? (
          <div className="px-3 py-3 text-[12px] text-sev-error">
            {(distinct.error as Error)?.message ?? "Failed to load"}
          </div>
        ) : rows.length === 0 ? (
          <div className="px-3 py-3">
            <EmptyState
              icon="filter"
              title="No matching values"
              description={
                debounced
                  ? "Try a different search term."
                  : "No data in this column yet."
              }
            />
          </div>
        ) : (
          <ul className="list-none m-0 p-0 py-0.5">
            <li>
              <button
                type="button"
                onClick={onSelectAll}
                className={cn(
                  "w-full text-left flex items-center gap-2 px-3 py-1.5 text-[12.5px]",
                  "hover:bg-[var(--hover)] transition-colors",
                  "border-b border-border",
                )}
                aria-label={allIncluded ? "Clear all" : "Select all"}
              >
                <FilterCheckbox checked={allIncluded} />
                <span className="flex-1 italic text-muted-2">
                  (Select all)
                </span>
                <span className="text-muted-2 text-[11px] font-mono">
                  {rows.length}
                </span>
              </button>
            </li>
            {rows.map((row) => {
              const state = stateOf(row.key);
              return (
                <li key={row.key}>
                  <button
                    type="button"
                    onClick={() => onCycleValue?.(row.key)}
                    className={cn(
                      "w-full text-left flex items-center gap-2 px-3 py-1.5 text-[12.5px]",
                      "hover:bg-[var(--hover)] transition-colors",
                      state === "exclude" && "bg-sev-error/10",
                    )}
                    aria-label={
                      state === "off"
                        ? `Include ${row.label}`
                        : state === "include"
                          ? allowExclude
                            ? `Exclude ${row.label}`
                            : `Clear ${row.label}`
                          : `Clear ${row.label}`
                    }
                  >
                    <FilterCheckbox
                      checked={state === "include"}
                      excluded={state === "exclude"}
                    />
                    <span
                      className={cn(
                        "flex-1 truncate font-mono",
                        state === "exclude" && "text-sev-error",
                      )}
                      title={row.label}
                    >
                      {row.label}
                    </span>
                    {row.count !== null ? (
                      <span className="text-muted-2 text-[11px] font-mono">
                        {row.count}
                      </span>
                    ) : null}
                  </button>
                </li>
              );
            })}
          </ul>
        )}
      </div>
      {field && distinct.data?.truncated ? (
        <div className="px-3 py-1 border-t border-border text-[11px] text-muted-2">
          More than 200 distinct values — refine your search.
        </div>
      ) : null}
    </>
  );
}

/** Square checkbox affordance matching the new design's filter
 *  popover. Three visual states: empty, checked (include), or
 *  excluded (a strike-through). */
function FilterCheckbox({
  checked,
  excluded,
}: {
  checked: boolean;
  excluded?: boolean;
}) {
  return (
    <span
      className={cn(
        "inline-flex items-center justify-center w-4 h-4 rounded-[3px] border shrink-0",
        excluded
          ? "border-sev-error/50 bg-sev-error/10 text-sev-error"
          : checked
            ? "border-accent bg-accent text-accent-fg"
            : "border-border bg-surface-sunk",
      )}
      aria-hidden
    >
      {checked ? <Icon name="check" size={10} /> : null}
      {excluded ? <Icon name="x" size={10} /> : null}
    </span>
  );
}

// ── ``tri-bool`` mode (used by ``subs``) ────────────────────
function TriBoolInner({
  triBoolValue,
  onTriBoolChange,
}: FilesColumnFilterProps) {
  return (
    <div className="px-3 py-2.5 flex gap-1.5">
      {BOOL_OPTIONS.map((opt) => {
        const active = triBoolValue === opt.v;
        return (
          <button
            key={String(opt.v)}
            type="button"
            onClick={() => onTriBoolChange?.(opt.v)}
            className={cn(
              "flex-1 h-7 rounded-[5px] text-[12px] transition-colors border",
              active
                ? "bg-accent/15 border-accent/40 text-accent"
                : "border-border text-text-2 hover:bg-[var(--hover)]",
            )}
            aria-pressed={active}
          >
            {opt.label}
          </button>
        );
      })}
    </div>
  );
}

// ── ``bucket`` mode (used by ``resolution``) ────────────────
function BucketInner({
  bucketValue = "",
  bucketOptions = [],
  onBucketChange,
}: FilesColumnFilterProps) {
  return (
    <div className="px-3 py-2.5">
      <select
        className="settings-input w-full"
        value={bucketValue}
        onChange={(e) => onBucketChange?.(e.target.value)}
        aria-label="Resolution bucket"
      >
        {bucketOptions.map((o) => (
          <option key={o.value || "any"} value={o.value}>
            {o.label}
          </option>
        ))}
      </select>
    </div>
  );
}
