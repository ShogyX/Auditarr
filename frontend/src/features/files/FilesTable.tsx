/**
 * Stage 3 — Files table.
 *
 * Stage 02 (v1.7) extends this with:
 *
 *   - A ``<colgroup>`` element with one ``<col>`` per visible column.
 *     The table is now ``table-layout: fixed`` (set in
 *     components.css), so widths come exclusively from the colgroup.
 *     This is what makes the resize math behave: auto-layout tables
 *     re-flow on every cell, fixed-layout tables honour explicit
 *     column widths.
 *
 *   - A drag-to-resize handle on every ``<th>``. Implementation is
 *     inline (no new library) using pointer events — one path that
 *     covers mouse, touch, and pen alike (per plan addendum C.2).
 *     The handle uses ``setPointerCapture`` so the operator can
 *     drag past the column edge without the gesture jumping.
 *
 *   - An optional per-column quick-filter row, rendered when the
 *     toolbar's filter toggle is on. The store carries the values
 *     under ``perColumnFilters``; the parent (useFilesPageState)
 *     pipes them into ``useMediaList`` as new query params.
 *
 *   - Severity column: the Pill now resolves through
 *     ``sevToClass`` (which now includes ``crit``), giving the cell
 *     the same colour as the scope-bar swatch.
 *
 * Pre-Stage-02 invariants preserved exactly:
 *
 *   - ``<table class="files-table" role="grid">``
 *   - ``<th class="is-sortable is-sorted num">`` with aria-sort
 *   - ``<tr class="files-table-row is-selected">``
 *   - ``<td class="num">`` for numeric columns
 *   - ``.files-table-sort-ind`` arrows ``↑ / ↓ / ↕``
 *
 * So the 30+ existing FilesPage/FilesTable tests keep passing.
 */

import type { InputHTMLAttributes } from "react";

import { Icon } from "@/components/ui/Icon";
import { Pill, Tag } from "@/components/ui/Pill";
import { ResizableHeaderCell } from "@/components/ui/ResizableHeaderCell";
import {
  EmptyState,
  ErrorState,
  LoadingState,
} from "@/components/ui/States";
import { CardBodyFlush } from "@/components/ui/Card";
import type {
  MediaFileSummary,
  MediaSortKey,
  useMediaList,
} from "@/hooks/useMedia";
import { cn } from "@/lib/cn";
import { fmtBytes } from "@/lib/format";
import {
  FILES_COLUMNS,
  FILES_COLUMN_MIN_WIDTH,
  effectiveColumnWidth,
  type FilesColumnKey,
} from "@/stores/filesPrefsStore";

import {
  FilesColumnHeaderFilter,
  type FilterActions,
  type FilterState,
} from "./FilesColumnHeaderFilter";
import { categoryColor } from "./filesShared";

export interface FilesTableProps {
  list: ReturnType<typeof useMediaList>;
  visibleColumns: FilesColumnKey[];
  sort: { key: MediaSortKey; dir: "asc" | "desc" };
  onSort: (key: MediaSortKey) => void;
  selected: Set<string>;
  onToggleSel: (id: string) => void;
  onToggleAll: () => void;
  allVisibleSelected: boolean;
  someVisibleSelected: boolean;
  onOpenDrawer: (file: MediaFileSummary) => void;
  /** Stage 02 — resolved column widths (px). */
  columnWidths: Partial<Record<FilesColumnKey, number>>;
  /** Stage 02 — commit a new width on resize-end. */
  onColumnResize: (key: FilesColumnKey, width: number) => void;
  /** v1.9.x — per-column filter state and action callbacks. The
   *  table doesn't own the state; it just mounts the per-column
   *  popover and forwards toggle events back to the FilesPage
   *  hook. */
  filterState: FilterState;
  filterActions: FilterActions;
}

export function FilesTable({
  list,
  visibleColumns,
  sort,
  onSort,
  selected,
  onToggleSel,
  onToggleAll,
  allVisibleSelected,
  someVisibleSelected,
  onOpenDrawer,
  columnWidths,
  onColumnResize,
  filterState,
  filterActions,
}: FilesTableProps) {
  const cols = FILES_COLUMNS.filter((c) =>
    visibleColumns.includes(c.key as FilesColumnKey),
  );

  // Stage 37 review fix — only show the full-replacement Loading
  // state on the FIRST load (no data ever). On subsequent refetches
  // (e.g. operator changes a filter), keep the previous data
  // visible so the <thead> + column-header popovers stay mounted.
  // ``useMediaList`` pairs with ``placeholderData: (prev) => prev``
  // to make this branch true only on cold start.
  if (list.isLoading && !list.data) {
    return (
      <CardBodyFlush>
        <div className="px-4 py-12">
          <LoadingState label="Loading files…" />
        </div>
      </CardBodyFlush>
    );
  }
  if (list.isError) {
    return (
      <CardBodyFlush>
        <div className="px-4 py-12">
          <ErrorState
            title="Failed to load files"
            description={(list.error as Error | undefined)?.message}
          />
        </div>
      </CardBodyFlush>
    );
  }
  if (!list.data || list.data.items.length === 0) {
    return (
      <CardBodyFlush>
        <div className="px-4 py-12">
          <EmptyState
            icon="files"
            title="No files match"
            description="Try clearing filters or run a scan to populate the index."
          />
        </div>
      </CardBodyFlush>
    );
  }

  return (
    <div className="files-table-wrap">
      <table className="files-table" role="grid">
        <colgroup>
          {/* Stage 02 — the leading checkbox col is fixed-width so
              its visual weight stays constant regardless of how the
              operator resized other columns. */}
          <col className="files-table-check-col" style={{ width: 36 }} />
          {cols.map((c) => {
            const key = c.key as FilesColumnKey;
            const width = effectiveColumnWidth(key, columnWidths);
            return <col key={key} style={{ width }} data-col-key={key} />;
          })}
        </colgroup>
        <thead>
          <tr>
            <th className="files-table-check">
              <Checkbox
                checked={allVisibleSelected}
                indeterminate={someVisibleSelected}
                onChange={onToggleAll}
                aria-label={
                  allVisibleSelected
                    ? "Deselect all on this page"
                    : "Select all on this page"
                }
              />
            </th>
            {cols.map((c) => {
              const key = c.key as FilesColumnKey;
              const sortKey = "sortKey" in c ? c.sortKey : undefined;
              const isSorted = !!sortKey && sort.key === sortKey;
              return (
                <th
                  key={key}
                  className={cn(
                    sortKey && "is-sortable",
                    isSorted && "is-sorted",
                    "num" in c && c.num && "num",
                  )}
                  // v1.9 Stage 3.2 — flag that this header has a
                  // resize handle so the CSS in components.css
                  // can paint the 1px hover affordance.
                  data-col-resizable="1"
                  onClick={
                    sortKey
                      ? (e) => {
                          // Don't fire sort when the click originated
                          // from the resize handle (pointer-up bubbles).
                          const cls = (e.target as HTMLElement).classList;
                          if (
                            cls.contains("ui-th-resizer") ||
                            cls.contains("files-th-resizer")
                          ) {
                            return;
                          }
                          onSort(sortKey);
                        }
                      : undefined
                  }
                  aria-sort={
                    isSorted
                      ? sort.dir === "asc"
                        ? "ascending"
                        : "descending"
                      : sortKey
                        ? "none"
                        : undefined
                  }
                >
                  <span className="files-th-label">{c.label}</span>
                  {sortKey ? (
                    <span className="files-table-sort-ind" aria-hidden="true">
                      {isSorted ? (sort.dir === "asc" ? "↑" : "↓") : "↕"}
                    </span>
                  ) : null}
                  <FilesColumnHeaderFilter
                    columnKey={key}
                    label={c.label}
                    state={filterState}
                    actions={filterActions}
                    sortable={!!sortKey}
                    sortDir={isSorted ? sort.dir : null}
                    onSort={
                      sortKey
                        ? (dir) => {
                            if (sort.key === sortKey && sort.dir === dir) {
                              return;
                            }
                            // Reuse the page's onSort: it toggles
                            // direction when the same key fires, and
                            // assumes ``asc`` on a new key. To force
                            // a specific direction we call onSort once
                            // (which lands on asc/desc depending on
                            // current state) and again if needed.
                            if (sort.key !== sortKey) {
                              onSort(sortKey);
                              if (dir === "desc") onSort(sortKey);
                            } else if (sort.dir !== dir) {
                              onSort(sortKey);
                            }
                          }
                        : undefined
                    }
                  />
                  <ResizableHeaderCell
                    columnKey={key}
                    currentWidth={effectiveColumnWidth(key, columnWidths)}
                    minWidth={FILES_COLUMN_MIN_WIDTH}
                    onCommit={(k, w) =>
                      onColumnResize(k as FilesColumnKey, w)
                    }
                  />
                </th>
              );
            })}
          </tr>
        </thead>
        <tbody>
          {list.data.items.map((item) => (
            <FilesTableRow
              key={item.id}
              item={item}
              cols={cols}
              checked={selected.has(item.id)}
              onCheck={() => onToggleSel(item.id)}
              onOpen={() => onOpenDrawer(item)}
            />
          ))}
        </tbody>
      </table>
    </div>
  );
}

/**
 * Stage 02 — pointer-event-based resize handle.
 *
 * Stage 03 — extracted to ``@/components/ui/ResizableHeaderCell``
 * and shared between FilesTable and RulesTable. The Stage 02
 * implementation lived inline here; the new home preserves the
 * same contract (pointer events, ``setPointerCapture``,
 * data-col-key lookup against the closest table).
 */
function FilesTableRow({
  item,
  cols,
  checked,
  onCheck,
  onOpen,
}: {
  item: MediaFileSummary;
  cols: (typeof FILES_COLUMNS)[number][];
  checked: boolean;
  onCheck: () => void;
  onOpen: () => void;
}) {
  return (
    <tr
      className={cn("files-table-row", checked && "is-selected")}
      onClick={onOpen}
    >
      <td
        className="files-table-check"
        onClick={(e) => {
          e.stopPropagation();
        }}
      >
        <Checkbox
          checked={checked}
          onChange={onCheck}
          aria-label={`Select ${item.filename}`}
        />
      </td>
      {cols.map((c) => (
        <td key={c.key} className={"num" in c && c.num ? "num" : undefined}>
          {renderCell(c.key as FilesColumnKey, item)}
        </td>
      ))}
    </tr>
  );
}

function renderCell(key: FilesColumnKey, item: MediaFileSummary) {
  switch (key) {
    case "filename":
      return (
        <div className="min-w-0">
          <div className="flex items-center gap-1.5 truncate">
            {item.is_orphaned ? (
              <Icon
                name="alert"
                size={12}
                className="text-sev-warn shrink-0"
                aria-label="Orphaned"
              />
            ) : null}
            {/* Stage 27 rendered a "Quarantined" Pill here; Stage 05
                (v1.7) removed it along with the quarantine workflow. */}
            <span className="font-mono text-text truncate">{item.filename}</span>
          </div>
          <div className="font-mono text-[11px] text-muted-2 truncate">
            {item.path.split("/").slice(0, -1).join("/") || "/"}
          </div>
        </div>
      );
    case "category": {
      const tint = categoryColor(item.category);
      return (
        <span
          className="inline-flex items-center px-2 h-5 rounded-full text-[11.5px] font-medium"
          style={{
            color: tint.fg,
            background: tint.bg,
            border: `1px solid ${tint.fg}`,
          }}
        >
          {item.category}
        </span>
      );
    }
    case "severity":
      return <Pill sev={item.severity}>{item.severity}</Pill>;
    case "size":
      return <span className="font-mono">{fmtBytes(item.size_bytes)}</span>;
    case "codec":
      return (
        <span className="font-mono text-text-2 truncate">
          {item.video_codec ?? item.audio_codec ?? "—"}
        </span>
      );
    case "container":
      return (
        <span className="font-mono text-text-2 truncate">
          {item.container ?? "—"}
        </span>
      );
    case "resolution":
      return (
        <span className="font-mono text-text-2">
          {item.width && item.height ? `${item.width}×${item.height}` : "—"}
        </span>
      );
    case "subs":
      return item.has_subtitles ? (
        <Icon name="check" size={12} className="text-sev-ok" />
      ) : (
        <span className="text-muted-2">—</span>
      );
    case "updated":
      return (
        <span className="font-mono text-[11.5px] text-muted">
          {new Date(item.mtime).toLocaleDateString()}
        </span>
      );
    case "extension":
      return <Tag>{item.extension || "—"}</Tag>;
    case "matched_rules": {
      const rules = item.matched_rules ?? [];
      if (rules.length === 0) {
        return <span className="text-muted-2">—</span>;
      }
      const shown = rules.slice(0, 3);
      const overflow = rules.length - shown.length;
      return (
        <div className="flex flex-wrap gap-1">
          {shown.map((r) => (
            <Pill key={r.rule_id} sev={r.severity}>
              {r.rule_name}
            </Pill>
          ))}
          {overflow > 0 ? (
            <Pill aria-label={`${overflow} more matched rules`}>
              +{overflow}
            </Pill>
          ) : null}
        </div>
      );
    }
    case "tags": {
      const tags = item.tags ?? [];
      if (tags.length === 0) {
        return <span className="text-muted-2">—</span>;
      }
      const shown = tags.slice(0, 3);
      const overflow = tags.length - shown.length;
      return (
        <div className="flex flex-wrap gap-1">
          {shown.map((t) => (
            <Tag key={t}>{t}</Tag>
          ))}
          {overflow > 0 ? (
            <Tag aria-label={`${overflow} more tags`}>+{overflow}</Tag>
          ) : null}
        </div>
      );
    }
    case "vt_status": {
      // Sweep follow-up — surface the VirusTotal verdict per row.
      // Empty pill for rows that have never been looked up so the
      // operator can scan the column for missing results at a
      // glance instead of seeing "—" everywhere.
      const status = item.vt_status ?? null;
      if (!status) return <span className="text-muted-2">—</span>;
      const sev =
        status === "malicious"
          ? "error"
          : status === "suspicious"
            ? "warn"
            : status === "clean"
              ? "ok"
              : undefined;
      return <Pill sev={sev as never}>{status}</Pill>;
    }
  }
}

function Checkbox({
  checked,
  indeterminate,
  onChange,
  ...rest
}: {
  checked: boolean;
  indeterminate?: boolean;
  onChange: () => void;
} & Omit<
  InputHTMLAttributes<HTMLInputElement>,
  "onChange" | "checked" | "type"
>) {
  return (
    <input
      type="checkbox"
      checked={checked}
      ref={(el) => {
        if (el) el.indeterminate = !!indeterminate && !checked;
      }}
      onChange={onChange}
      className="files-checkbox"
      {...rest}
    />
  );
}
