/**
 * Stage 3 — Files page.
 *
 * Slim orchestrator. State, derivations, and handlers live in
 * ``useFilesPageState``. The page itself composes:
 *
 *   - ``PageHeader``           — title / subtitle / scan progress / Run scan
 *   - ``FilesScopeBar``        — severity scope toggle + chip row
 *   - ``FilesToolbar``         — filters + selection action bar
 *   - ``FilesTable``           — the sortable, selectable table
 *   - ``FilesPager``           — page navigation
 *   - ``FileDetailDrawer``     — per-file detail panel
 *
 * The Stage-1 ``DataGrid`` primitive is intentionally NOT adopted in
 * this stage. Adopting it would change the rendered table DOM and
 * require updating 30+ tests across four files. That migration is
 * Stage 3b, gated on a Playwright visual-diff baseline.
 *
 * Stage 1 ``Page`` primitive is also not adopted yet because the
 * existing ``test-pages.test.tsx`` smoke-tests assume the page renders
 * a ``PageHeader`` directly. Migrating to ``Page`` will land alongside
 * the Stage 3b table refactor.
 *
 * Pre-Stage-3:  1318 LOC
 * Post-Stage-3:  ~85 LOC (this file)
 * Sub-modules:   filesShared, useFilesPageState, FilesScopeBar,
 *                FilesToolbar, FilesSelectionActions,
 *                FilesOptimizeProfilePicker, FilesTable,
 *                FilesPager, FilesRunScanButton
 */

import { Card, CardBody } from "@/components/ui/Card";
import { ScanProgressBar } from "@/components/ui/ScanProgressBar";
import { EmptyState } from "@/components/ui/States";
import { useHelpKey } from "@/hooks/useHelpKey";
import { fmtBytes, fmtNum } from "@/lib/format";

import { FileDetailDrawer } from "./FileDetailDrawer";
import { FilesPager } from "./FilesPager";
import { SEVERITY_KEYS } from "./filesShared";
import { FilesRunScanButton } from "./FilesRunScanButton";
import { FilesScanErrorBanner } from "./FilesScanErrorBanner";
import { FilesScopeBar } from "./FilesScopeBar";
import { FilesTable } from "./FilesTable";
import { FilesToolbar } from "./FilesToolbar";
import { useFilesPageState } from "./useFilesPageState";

export function FilesPage() {
  // Stage 04 (v1.7) — was ``useHelpKey("rules.conditions")``,
  // which made the in-app help drawer surface the rules-DSL
  // condition reference when an operator hit "?" on the Files
  // page. Files-page help should describe the Files page; this
  // key resolves to ``docs/files/overview.md``.
  useHelpKey("files.overview");
  const s = useFilesPageState();
  const totalFiles = s.list.data?.total ?? 0;
  const visibleFiles = s.list.data?.items.length ?? 0;
  // v1.11 — surface when filter narrows the displayed total. The
  // existing "50 of 157 files" header is technically correct, but
  // 157 here means "157 files MATCHING the active severity filter"
  // — on libraries with 100k+ rows that's a tiny slice and the
  // header reads like "the library has 157 files". Detect any
  // non-default chip / search state and switch the label to
  // "50 of 157 files matching filters" so the operator's eye
  // catches the discrepancy.
  // Severity scope (Media vs Non-media vs All) doesn't itself
  // mean "filter active" — it's the page's primary lens. We only
  // flag chip toggles, library scope, search, or codec/container
  // filters as making the count partial.
  const isFilterActive =
    s.activeSevs.size !== SEVERITY_KEYS.length
    || (s.libraryId ?? "").length > 0
    || (s.search ?? "").trim().length > 0
    || (s.activeCodecs?.size ?? 0) > 0
    || (s.activeContainers?.size ?? 0) > 0;
  const visibleSize = (s.list.data?.items ?? []).reduce(
    (acc, item) => acc + (item.size_bytes ?? 0),
    0,
  );

  return (
    <>
      <div className="page page-wide" style={{ paddingBottom: 24 }}>
        {/* Page heading — the Topbar carries the breadcrumb, this
            block carries the big title + result count + the
            row-level action cluster the design package surfaces
            at the top right (search · export · re-evaluate). */}
        <div
          style={{
            display: "flex",
            alignItems: "end",
            justifyContent: "space-between",
            marginBottom: 16,
            gap: 16,
            flexWrap: "wrap",
          }}
        >
          <div>
            <h1
              style={{
                margin: 0,
                fontSize: 24,
                fontWeight: 500,
                letterSpacing: "-0.02em",
              }}
            >
              Files
            </h1>
            <div
              className="mute"
              style={{ marginTop: 6, fontSize: 13.5, color: "var(--muted)" }}
            >
              {fmtNum(visibleFiles)} of {fmtNum(totalFiles)} files
              {isFilterActive ? " matching filters" : null}
              {s.selected.size > 0 ? ` · ${s.selected.size} selected` : null}
            </div>
          </div>
          <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
            <ScanProgressBar />
            <FilesRunScanButton
              libraryId={s.libraryId}
              disabled={!s.libraryId || s.triggerScan.isPending}
              onRun={(id) => s.triggerScan.mutate({ libraryId: id })}
              onScanAll={() => s.triggerScanAll.mutate({})}
              isPending={s.triggerScan.isPending || s.triggerScanAll.isPending}
            />
          </div>
        </div>

        <div className="files-page" style={{ display: "flex", flexDirection: "column", gap: 16 }}>
          {/* v1.8.1: 409 banner with "Unstick library" action. */}
        <FilesScanErrorBanner
          error={s.triggerScan.error}
          libraryId={s.libraryId}
          resetting={s.resetLibraryScans.isPending}
          onReset={(id) => s.resetLibraryScans.mutate(id)}
        />
        <FilesScopeBar
          scope={s.scope}
          onScope={s.setScope}
          activeSevs={s.activeSevs}
          onToggleSev={s.toggleSev}
          onAll={s.allSevs}
          onNone={s.noSevs}
        />

        {(s.libraries.data?.length ?? 0) === 0 ? (
          <Card>
            <CardBody>
              <EmptyState
                icon="files"
                title="No libraries configured"
                description="Add a library in Settings to start scanning. Auditarr indexes files, classifies them, and runs ffprobe on media candidates."
              />
            </CardBody>
          </Card>
        ) : (
          <Card>
            {/* v1.9 Stage 2.4 — build an id→filename map for the
                currently-rendered rows so the delete-confirmation
                dialog can show real names instead of placeholders.
                We map all visible rows (not just selected ones)
                because the selection set may include ids the
                operator selected on a previous page; missing
                entries fall back to a placeholder in the dialog. */}
            <FilesToolbar
              libraries={s.libraries.data ?? []}
              libraryId={s.libraryId}
              onLibrary={s.setLibraryId}
              search={s.search}
              onSearch={s.setSearch}
              visibleColumns={s.visibleColumns}
              onToggleColumn={s.toggleColumn}
              onResetColumns={s.resetColumns}
              total={s.list.data?.total ?? 0}
              shown={s.list.data?.items.length ?? 0}
              selectionCount={s.selected.size}
              onClearSelection={s.clearSelection}
              selectedIds={s.selected}
              selectedNames={
                new Map(
                  (s.list.data?.items ?? []).map((item) => [
                    item.id,
                    item.filename,
                  ]),
                )
              }
            />

            <FilesTable
              list={s.list}
              visibleColumns={s.visibleColumns}
              sort={s.sort}
              onSort={s.clickSort}
              selected={s.selected}
              onToggleSel={s.toggleSel}
              onToggleAll={s.toggleAllVisible}
              allVisibleSelected={s.allVisibleSelected}
              someVisibleSelected={s.someVisibleSelected}
              onOpenDrawer={s.setDrawerFile}
              columnWidths={s.columnWidths}
              onColumnResize={s.setColumnWidth}
              filterState={{
                libraryId: s.libraryId,
                activeSevs: s.activeSevs,
                sevsExclude: s.sevsExclude,
                activeCodecs: s.activeCodecs,
                codecsExclude: s.codecsExclude,
                activeContainers: s.activeContainers,
                containersExclude: s.containersExclude,
                categoryInclude: s.categoryInclude,
                categoryExclude: s.categoryExclude,
                extensionInclude: s.extensionInclude,
                extensionExclude: s.extensionExclude,
                tagsInclude: s.tagsInclude,
                tagsExclude: s.tagsExclude,
                rulesInclude: s.rulesInclude,
                rulesExclude: s.rulesExclude,
                hasSubtitles: s.hasSubtitles,
                resolutionBucket: s.resolutionBucket,
                filenameSearch: s.perColumnFilters.filename ?? "",
                scope: s.scope,
              }}
              filterActions={{
                cycleSeverity: s.cycleSeverity,
                cycleCodec: s.cycleCodec,
                cycleContainer: s.cycleContainer,
                cycleCategory: s.cycleCategory,
                cycleExtension: s.cycleExtension,
                cycleTag: s.cycleTag,
                cycleRule: s.cycleRule,
                setHasSubtitles: s.setHasSubtitles,
                setResolutionBucket: s.setResolutionBucket,
                setFilenameSearch: (v) => s.setPerColumnFilter("filename", v),
                clearColumnFilter: s.clearColumnFilter,
              }}
            />
            {s.totalPages > 1 ? (
              <FilesPager
                page={s.page}
                totalPages={s.totalPages}
                onPage={s.setPage}
              />
            ) : null}
          </Card>
        )}

        {/* Design package's sticky footer — shows the Σ size + Σ
            transcode count for the visible row set so operators
            don't have to scroll to know what they're looking at. */}
        {visibleFiles > 0 ? (
          <div
            style={{
              position: "sticky",
              bottom: 0,
              marginTop: 8,
              padding: "10px 16px",
              background: "var(--surface)",
              border: "1px solid var(--border)",
              borderRadius: "var(--radius)",
              display: "flex",
              justifyContent: "space-between",
              alignItems: "center",
              fontSize: 12,
              color: "var(--muted)",
              fontFamily: "var(--font-mono)",
            }}
          >
            <span>
              {fmtNum(visibleFiles)} row{visibleFiles === 1 ? "" : "s"}
              {s.sort?.key
                ? ` · sorted by ${s.sort.key} (${s.sort.dir})`
                : null}
            </span>
            <span>
              Σ size {fmtBytes(visibleSize)}
              {totalFiles > visibleFiles
                ? ` · showing page ${s.page + 1} of ${Math.max(1, s.totalPages)}`
                : null}
            </span>
          </div>
        ) : null}
        </div>
      </div>

      {s.drawerFile ? (
        <FileDetailDrawer
          file={s.drawerFile}
          onClose={() => s.setDrawerFile(null)}
        />
      ) : null}
    </>
  );
}
