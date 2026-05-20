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
import { useMediaDistinct } from "@/hooks/useMediaDistinct";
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
  useEffect(() => {
    if (!open) return;
    const onDoc = (e: MouseEvent) => {
      const target = e.target as Node;
      if (rootRef.current?.contains(target)) return;
      if (popoverRef.current?.contains(target)) return;
      setOpen(false);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false);
    };
    document.addEventListener("mousedown", onDoc);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDoc);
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
          <div className="px-3 py-2 border-b border-border flex items-center justify-between gap-2">
            <div className="text-[12.5px] font-semibold">{label}</div>
            {activeCount > 0 ? (
              <Button
                size="sm"
                variant="ghost"
                onClick={onClear}
                title="Clear this column's filter"
              >
                Clear
              </Button>
            ) : null}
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
            </div>,
            document.body,
          )
        : null}
    </div>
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

  return (
    <>
      <div className="px-3 py-2 border-b border-border">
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
          <ul className="list-none m-0 p-0 py-1">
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
                      state === "include" && "bg-sev-ok/10",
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
                    <TriStateChip state={state} />
                    <span
                      className={cn(
                        "flex-1 truncate font-mono",
                        state === "include" && "text-sev-ok",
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
        <div className="px-3 py-1.5 border-t border-border text-[11px] text-muted-2">
          More than 200 distinct values — refine your search.
        </div>
      ) : null}
      <div className="px-3 py-2 border-t border-border text-[11px] text-muted-2">
        Click to cycle: off →{" "}
        <span className="text-sev-ok">include</span>
        {allowExclude ? (
          <>
            {" "}
            → <span className="text-sev-error">exclude</span>
          </>
        ) : null}{" "}
        → off
      </div>
    </>
  );
}

function TriStateChip({ state }: { state: TriState }) {
  if (state === "include") {
    return (
      <span
        className="inline-flex items-center justify-center w-4 h-4 rounded-full bg-sev-ok/20 border border-sev-ok/40 text-sev-ok"
        aria-hidden
      >
        <Icon name="check" size={10} />
      </span>
    );
  }
  if (state === "exclude") {
    return (
      <span
        className="inline-flex items-center justify-center w-4 h-4 rounded-full bg-sev-error/20 border border-sev-error/40 text-sev-error"
        aria-hidden
      >
        <Icon name="x" size={10} />
      </span>
    );
  }
  return (
    <span
      className="inline-block w-4 h-4 rounded-full border border-border bg-surface-sunk"
      aria-hidden
    />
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
