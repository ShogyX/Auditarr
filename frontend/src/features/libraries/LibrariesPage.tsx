/**
 * Stage 18 — Libraries page.
 *
 * Lifts the LibrariesCard out of the Settings → Libraries sub-tab
 * and into its own /libraries route, laid out per the new design:
 *
 *   ┌───────────────────────────────────┬─────────────────────────┐
 *   │  LIBRARY  ROOT  FILES  SIZE  …    │  Storage by library     │
 *   │  Movies/4K  /mnt/…  412  28.4 TB  │  bars sized by relative │
 *   │  Movies/HD  /mnt/…  2104 14.2 TB  │  file_count             │
 *   │  TV/4K      /mnt/…  1844 22.1 TB  │                         │
 *   │  …                                │                         │
 *   └───────────────────────────────────┴─────────────────────────┘
 *
 * The backend doesn't currently expose total-size per library, so
 * the storage panel sizes its bars by ``file_count`` from the
 * ``/dashboard/libraries`` payload — the closest available real
 * metric. When the backend gains per-library size aggregation we
 * can swap the proxy in one place.
 *
 * The Settings → Libraries sub-tab remains as a deep-link target
 * (``/settings?tab=libraries``) for bookmarks.
 */

import { useMemo, useState, type FormEvent } from "react";

import { PageHeader } from "@/components/shell/PageHeader";
import { Button } from "@/components/ui/Button";
import { Card, CardBody, CardBodyFlush, CardHead } from "@/components/ui/Card";
import { Icon } from "@/components/ui/Icon";
import { Pill } from "@/components/ui/Pill";
import { EmptyState, LoadingState } from "@/components/ui/States";
import { useDashboardLibraries } from "@/hooks/useDashboard";
import { useHelpKey } from "@/hooks/useHelpKey";
import {
  useCreateLibrary,
  useLibraries,
  useTriggerScan,
  type Library,
} from "@/hooks/useMedia";
import { fmtAgo, fmtNum } from "@/lib/format";
import { useScanProgressStore } from "@/stores/scanProgressStore";

import { ExtensionFilterCard } from "@/features/libraries/ExtensionFilterCard";
import { HashStatusCard } from "@/features/libraries/HashStatusCard";
import { LibraryEditDialog } from "@/features/settings/LibraryEditDialog";
import { RuntimeSettingsPanel } from "@/features/settings/RuntimeSettingsPanel";

export function LibrariesPage() {
  useHelpKey("libraries.overview");

  const libraries = useLibraries();
  const dashLibs = useDashboardLibraries();
  const create = useCreateLibrary();
  const scan = useTriggerScan();
  // ID of the library currently being scanned (or null when idle).
  // Drives the per-row "Scanning…" indicator below — read from the
  // shared scan-progress store fed by ``useScanProgressWs`` mounted
  // at the AppShell. The store updates immediately on ``scan.started``
  // WS events, so the indicator appears as soon as the scan is
  // queued by the worker, not when the polled libraries list refreshes.
  const scanningLibraryId = useScanProgressStore((s) => s.libraryId);
  const scanRunId = useScanProgressStore((s) => s.runId);

  const [editing, setEditing] = useState<Library | null>(null);
  const [adding, setAdding] = useState(false);

  // Map library_id → file_count (proxy for storage size until the
  // backend exposes total_bytes_per_library).
  const fileCounts = useMemo(() => {
    const map = new Map<string, number>();
    for (const row of dashLibs.data ?? []) {
      map.set(row.library_id, row.file_count);
    }
    return map;
  }, [dashLibs.data]);

  const rows = libraries.data ?? [];
  const totalFiles = rows.reduce(
    (acc, l) => acc + (fileCounts.get(l.id) ?? l.last_scan_file_count ?? 0),
    0,
  );

  return (
    <>
      <PageHeader
        title="Libraries"
        sub="Roots Auditarr scans. Bind-mount these from your media filesystem into the app container."
        helpKey="libraries.overview"
        actions={
          <Button size="sm" variant="primary" onClick={() => setAdding(true)}>
            <Icon name="plus" size={12} />
            <span className="ml-1">Add library</span>
          </Button>
        }
      />
      {/* Stage 31 review fix — outer flex-column wraps the main
          grid + the Scanner settings card so both share the same
          page padding and stack predictably. The Scanner card
          used to live after the dialogs JSX inside its own
          ``px-6 pb-6`` block; that worked visually (the dialogs
          are portaled, so JSX order didn't matter for layout)
          but read as accidental. */}
      <div className="p-6 flex flex-col gap-6">
        <div className="grid grid-cols-1 xl:grid-cols-[minmax(0,1fr)_minmax(0,520px)] gap-6">
        {/* Left: library table */}
        <Card>
          <CardBodyFlush>
            {libraries.isLoading ? (
              <div className="px-4 py-12">
                <LoadingState label="Loading libraries…" />
              </div>
            ) : rows.length === 0 ? (
              <div className="px-4 py-12">
                <EmptyState
                  icon="folder"
                  title="No libraries yet"
                  description="Add a library to start scanning. Auditarr will index it on the next scan."
                />
              </div>
            ) : (
              <div style={{ overflowX: "auto" }}>
                <table className="tbl" style={{ tableLayout: "fixed" }}>
                  <colgroup>
                    <col style={{ width: "26%" }} />
                    <col style={{ width: "26%" }} />
                    <col style={{ width: "10%" }} />
                    <col style={{ width: "9%" }} />
                    <col style={{ width: "29%" }} />
                  </colgroup>
                  <thead>
                    <tr>
                      <th>Library</th>
                      <th>Root</th>
                      <th>Files</th>
                      <th title="Per-library size isn't aggregated yet — see the note under the storage chart.">
                        Size
                      </th>
                      <th>Last scan</th>
                    </tr>
                  </thead>
                  <tbody>
                    {rows.map((lib) => {
                      const count =
                        fileCounts.get(lib.id) ?? lib.last_scan_file_count ?? 0;
                      const isScanning =
                        scanRunId !== null && scanningLibraryId === lib.id;
                      return (
                        <tr
                          key={lib.id}
                          onClick={() => setEditing(lib)}
                          title="Click to edit"
                          data-scanning={isScanning ? "true" : undefined}
                        >
                          <td>
                            <div className="flex items-center gap-2 min-w-0">
                              <span className="truncate font-medium">
                                {lib.name}
                              </span>
                              <Pill>{lib.kind}</Pill>
                              {!lib.enabled ? <Pill>off</Pill> : null}
                              {isScanning ? (
                                <span
                                  className="lib-scanning"
                                  role="status"
                                  aria-label="Scanning"
                                >
                                  <Icon
                                    name="refresh"
                                    size={12}
                                    className="lib-scanning-spin"
                                  />
                                  Scanning
                                </span>
                              ) : null}
                            </div>
                          </td>
                          <td className="mono truncate" title={lib.root_path}>
                            {lib.root_path}
                          </td>
                          <td className="tnum">{fmtNum(count)}</td>
                          <td className="tnum text-muted-2">—</td>
                          <td className="text-[13px] text-muted">
                            <div className="flex items-center justify-between gap-2 min-w-0">
                              <span className="min-w-0 truncate">
                                {lib.last_scan_at ? (
                                  <>
                                    {fmtAgo(lib.last_scan_at)}
                                    {lib.last_scan_status ? (
                                      <>
                                        {" · "}
                                        <span
                                          style={{
                                            color:
                                              lib.last_scan_status === "failed"
                                                ? "var(--sev-error)"
                                                : undefined,
                                          }}
                                        >
                                          {lib.last_scan_status}
                                        </span>
                                      </>
                                    ) : null}
                                  </>
                                ) : (
                                  <span className="text-muted-2">never</span>
                                )}
                              </span>
                              <button
                                type="button"
                                className="btn btn-ghost btn-sm shrink-0"
                                onClick={(e) => {
                                  e.stopPropagation();
                                  scan.mutate({ libraryId: lib.id });
                                }}
                                disabled={scan.isPending || !lib.enabled}
                                title="Run scan"
                              >
                                <Icon name="refresh" size={12} />
                                <span className="ml-1">Scan</span>
                              </button>
                            </div>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </CardBodyFlush>
        </Card>

        {/* Right: storage-by-library bar chart */}
        <Card>
          <CardHead
            title="Storage by library"
            subtitle="bars sized by file count"
          />
          <CardBody>
            {rows.length === 0 ? (
              <div className="text-[12px] text-muted">
                Add a library to see distribution.
              </div>
            ) : (
              <div className="flex flex-col gap-3">
                {rows.map((lib) => {
                  const count =
                    fileCounts.get(lib.id) ?? lib.last_scan_file_count ?? 0;
                  const pct =
                    totalFiles > 0 ? (count / totalFiles) * 100 : 0;
                  return (
                    <div key={lib.id} className="flex flex-col gap-1">
                      <div className="flex items-baseline justify-between gap-2">
                        <span className="text-[14px] font-medium truncate">
                          {lib.name}
                        </span>
                        <span className="text-[12.5px] text-muted font-mono tabular-nums whitespace-nowrap">
                          {fmtNum(count)} · {pct.toFixed(0)}%
                        </span>
                      </div>
                      <div
                        className="rounded-full"
                        style={{
                          height: 8,
                          background: "var(--surface-sunk)",
                          border: "1px solid var(--border)",
                          overflow: "hidden",
                        }}
                      >
                        <div
                          style={{
                            width: `${Math.max(pct, count > 0 ? 2 : 0)}%`,
                            height: "100%",
                            background: "var(--accent)",
                          }}
                        />
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
            <div className="border-t border-border pt-3 mt-3 text-[11px] text-muted-2">
              Backend currently aggregates file counts only — total
              size will appear here once the per-library size stat
              lands. Use Settings → Housekeeping for storage trends.
            </div>
          </CardBody>
        </Card>
        </div>

        {/* Stage 31 — scanner runtime settings (ffprobe timeout,
            worker concurrency, max file size) live HERE now, not
            inside Settings → Runtime. Library operators get every
            knob they need on the same page.

            Stage 31 review fix — moved INSIDE the outer page
            container so it shares padding + spacing with the
            main grid; was previously rendered after the dialog
            JSX with its own ``px-6 pb-6`` wrapper. */}
        {/* v1.11 — Hash worker status. Lives directly above the
            Extension filter so the operator sees the *outcome* of
            the policy (how many files actually get hashed) right
            next to the policy editor. */}
        <HashStatusCard />

        {/* v1.11 — Extension filter card. Per-extension probe override
            + disposition editor sits between the storage chart and
            the runtime-settings panel because it's a *library-data*
            knob (what gets indexed / probed), not a host-level knob
            (concurrency / timeouts) like the panel below. */}
        <ExtensionFilterCard />

        <Card>
          <CardHead
            title="Scanner settings"
            subtitle="Per-host knobs for the library scanner — applied across every library."
          />
          <CardBody style={{ padding: 0 }}>
            {/* Sweep fix — hideHeader suppresses the panel's own
                CardHead so we don't get a double-header inside
                the wrapping "Scanner settings" card. */}
            <RuntimeSettingsPanel
              categoryFilter="scanner"
              hideHeader
            />
          </CardBody>
        </Card>
      </div>

      {/* Reuses the same edit + add dialog the Settings sub-tab
          uses so the flows stay identical. */}
      {adding ? (
        <AddLibraryDialog
          onCreate={async (payload) => {
            await create.mutateAsync(payload);
            setAdding(false);
          }}
          onCancel={() => setAdding(false)}
          isPending={create.isPending}
        />
      ) : null}
      <LibraryEditDialog
        library={editing}
        onOpenChange={(open) => {
          if (!open) setEditing(null);
        }}
      />
    </>
  );
}

/** Stage 18 — slim inline form. The Settings page's LibrariesCard
 *  rendered the form below the table; here it lives in a dialog
 *  triggered by the page header's Add library button. */
function AddLibraryDialog({
  onCreate,
  onCancel,
  isPending,
}: {
  onCreate: (payload: {
    name: string;
    root_path: string;
    kind: Library["kind"];
  }) => Promise<void>;
  onCancel: () => void;
  isPending: boolean;
}) {
  const [name, setName] = useState("");
  const [rootPath, setRootPath] = useState("");
  const [kind, setKind] = useState<Library["kind"]>("movies");
  const [error, setError] = useState<string | null>(null);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    try {
      await onCreate({ name, root_path: rootPath, kind });
    } catch (err) {
      setError((err as Error).message);
    }
  }

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center"
      style={{ background: "rgba(0,0,0,0.45)" }}
      role="dialog"
      aria-modal="true"
      onClick={onCancel}
    >
      <form
        onSubmit={submit}
        onClick={(e) => e.stopPropagation()}
        className="card"
        style={{ width: "min(560px, calc(100vw - 32px))" }}
      >
        <div className="card-h">
          <span className="ttl">Add library</span>
          <button
            type="button"
            className="tb-icon-btn"
            onClick={onCancel}
            aria-label="Close"
          >
            <Icon name="x" size={14} />
          </button>
        </div>
        <div className="card-b" style={{ display: "flex", flexDirection: "column", gap: 12 }}>
          <label className="field">
            <span className="field-l">Name</span>
            <input
              required
              className="input"
              placeholder="Movies"
              value={name}
              onChange={(e) => setName(e.target.value)}
            />
          </label>
          <label className="field">
            <span className="field-l">Root path</span>
            <input
              required
              className="input"
              style={{ fontFamily: "var(--font-mono)" }}
              placeholder="/data/media/movies"
              value={rootPath}
              onChange={(e) => setRootPath(e.target.value)}
            />
          </label>
          <label className="field">
            <span className="field-l">Kind</span>
            <select
              className="input"
              value={kind}
              onChange={(e) => setKind(e.target.value as Library["kind"])}
            >
              <option value="movies">Movies</option>
              <option value="tv">TV</option>
              <option value="music">Music</option>
              <option value="mixed">Mixed</option>
            </select>
          </label>
          {error ? (
            <div className="text-[12px]" style={{ color: "var(--sev-error)" }}>
              {error}
            </div>
          ) : null}
        </div>
        <div
          className="card-h"
          style={{ borderTop: "1px solid var(--border)", borderBottom: 0, justifyContent: "flex-end" }}
        >
          <Button type="button" variant="ghost" onClick={onCancel} size="sm">
            Cancel
          </Button>
          <Button type="submit" variant="primary" size="sm" disabled={isPending}>
            <Icon name="plus" size={12} />
            <span className="ml-1">{isPending ? "Adding…" : "Add library"}</span>
          </Button>
        </div>
      </form>
    </div>
  );
}
