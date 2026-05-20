/**
 * Files toolbar — v1.9.x slimmed for the column-filter redesign.
 *
 * The pre-redesign toolbar carried the full filter surface: library
 * picker, category picker, codec/container popover, "Advanced"
 * popover (tags / rules / subs / resolution), and the per-column
 * filter-row toggle. All of those moved INTO the column-header
 * popovers in v1.9.x — every column header now has its own
 * search-and-include/exclude dialog, so the toolbar's job shrinks
 * to:
 *
 *   * Global path search (fast scan across every column)
 *   * Library scope select (page-level, not a column)
 *   * Column visibility menu
 *   * Result count
 *   * Selection action bar (delete, optimise, tag, …)
 *
 * Per-column axes — category, codec, container, severity, codec,
 * tags, rules, subs, resolution, extension, filename — are now
 * filtered exclusively via the FilesColumnFilter popover on each
 * column header. The toolbar no longer needs handlers for them.
 *
 * Selection actions are unchanged from the pre-redesign shape.
 */

import { Icon } from "@/components/ui/Icon";
import { fmtNum } from "@/lib/format";
import {
  FILES_COLUMNS,
  type FilesColumnKey,
} from "@/stores/filesPrefsStore";

import { ColumnVisibilityMenu } from "./ColumnVisibilityMenu";
import { FilesSelectionActions } from "./FilesSelectionActions";

export interface FilesToolbarProps {
  libraries: { id: string; name: string }[];
  libraryId: string;
  onLibrary: (v: string) => void;
  search: string;
  onSearch: (v: string) => void;
  visibleColumns: FilesColumnKey[];
  onToggleColumn: (key: FilesColumnKey) => void;
  onResetColumns: () => void;
  total: number;
  shown: number;
  selectionCount: number;
  selectedIds: Set<string>;
  /** v1.9 Stage 2.4 — id→filename map for the delete-confirmation
   *  dialog so it can show real names instead of placeholders.
   *  Optional so callers without names on hand still work. */
  selectedNames?: Map<string, string>;
  onClearSelection: () => void;
}

export function FilesToolbar(props: FilesToolbarProps) {
  const {
    libraries,
    libraryId,
    onLibrary,
    search,
    onSearch,
    visibleColumns,
    onToggleColumn,
    onResetColumns,
    total,
    shown,
    selectionCount,
    selectedIds,
    onClearSelection,
  } = props;

  return (
    <div className="files-toolbar">
      <div className="files-toolbar-search">
        <Icon
          name="search"
          size={14}
          className="absolute left-2.5 top-1/2 -translate-y-1/2 text-muted pointer-events-none"
        />
        <input
          type="search"
          value={search}
          onChange={(e) => onSearch(e.target.value)}
          placeholder="Search path or filename…"
          className="settings-input pl-7"
          style={{ width: "100%" }}
        />
      </div>

      <select
        className="settings-input"
        value={libraryId}
        onChange={(e) => onLibrary(e.target.value)}
        aria-label="Library filter"
      >
        <option value="">All libraries</option>
        {libraries.map((lib) => (
          <option key={lib.id} value={lib.id}>
            {lib.name}
          </option>
        ))}
      </select>

      <div className="flex-1" />

      <span className="text-[12px] text-muted whitespace-nowrap">
        {fmtNum(shown)} of {fmtNum(total)} files
      </span>

      <ColumnVisibilityMenu
        columns={FILES_COLUMNS}
        visible={visibleColumns}
        onToggle={(k) => onToggleColumn(k as FilesColumnKey)}
        onReset={onResetColumns}
      />

      {selectionCount > 0 ? (
        <FilesSelectionActions
          count={selectionCount}
          selectedIds={selectedIds}
          selectedNames={props.selectedNames}
          onClear={onClearSelection}
        />
      ) : null}
    </div>
  );
}
