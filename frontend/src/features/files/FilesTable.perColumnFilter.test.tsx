/**
 * v1.9.x Files-page column filter — popover wiring.
 *
 * Replaces the Stage-02 "per-column filter row" test (which
 * pinned the now-removed input row beneath the column headers).
 * The redesign mounts a ``FilesColumnFilter`` popover next to
 * every sortable column header; clicking the filter icon opens
 * it. This test asserts that the popover renders, and that the
 * filename column's search input writes through the parent's
 * ``setFilenameSearch`` callback.
 */
import type { ReactNode } from "react";
import { describe, expect, it, beforeEach } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";

import { FilesTable } from "./FilesTable";
import { EMPTY_FILTER_STATE, NOOP_FILTER_ACTIONS } from "./_testFixtures";
import { useFilesPrefs } from "@/stores/filesPrefsStore";

function makeListMock() {
  const items = [
    {
      id: "1",
      filename: "a.mkv",
      path: "/m/a.mkv",
      extension: "mkv",
      severity: "ok",
      category: "media",
      size_bytes: 1024,
      mtime: "2025-01-01T00:00:00Z",
      seen_at: "2025-01-01T00:00:00Z",
      library_id: "lib1",
      library_name: "Lib",
      video_codec: "hevc",
      container: "matroska",
      width: 1920,
      height: 1080,
      has_subtitles: true,
      is_orphaned: false,
      matched_rules: [],
      tags: [],
    },
  ];
  return {
    isLoading: false,
    isError: false,
    data: { items, total: items.length, offset: 0, limit: 50 },
    error: undefined,
  };
}

function wrap(node: ReactNode) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return <QueryClientProvider client={client}>{node}</QueryClientProvider>;
}

describe("FilesTable — v1.9.x column filter popover", () => {
  beforeEach(() => {
    useFilesPrefs.setState({ columnWidths: {} });
    window.localStorage.clear();
  });

  it("renders a filter button on each filterable column header", () => {
    const noop = () => {};
    render(
      wrap(
        <FilesTable
          list={makeListMock() as never}
          visibleColumns={["filename", "codec", "severity", "size"]}
          sort={{ key: "severity", dir: "desc" }}
          onSort={noop}
          selected={new Set()}
          onToggleSel={noop}
          onToggleAll={noop}
          allVisibleSelected={false}
          someVisibleSelected={false}
          onOpenDrawer={noop}
          columnWidths={{}}
          onColumnResize={noop}
          filterState={EMPTY_FILTER_STATE}
          filterActions={NOOP_FILTER_ACTIONS}
        />,
      ),
    );

    // Filename, codec, and severity all have filter affordances.
    expect(screen.getByLabelText(/^Filter File$/i)).toBeInTheDocument();
    expect(screen.getByLabelText(/^Filter Codec$/i)).toBeInTheDocument();
    expect(screen.getByLabelText(/^Filter Severity$/i)).toBeInTheDocument();
    // Size has no filter UI yet (range pickers land later).
    expect(screen.queryByLabelText(/^Filter Size$/i)).not.toBeInTheDocument();
  });

  it("filename column popover wires search input to setFilenameSearch", () => {
    const writes: string[] = [];
    const noop = () => {};
    render(
      wrap(
        <FilesTable
          list={makeListMock() as never}
          visibleColumns={["filename", "codec"]}
          sort={{ key: "severity", dir: "desc" }}
          onSort={noop}
          selected={new Set()}
          onToggleSel={noop}
          onToggleAll={noop}
          allVisibleSelected={false}
          someVisibleSelected={false}
          onOpenDrawer={noop}
          columnWidths={{}}
          onColumnResize={noop}
          filterState={EMPTY_FILTER_STATE}
          filterActions={{
            ...NOOP_FILTER_ACTIONS,
            setFilenameSearch: (v) => {
              writes.push(v);
            },
          }}
        />,
      ),
    );

    // Open the filename popover.
    fireEvent.click(screen.getByLabelText(/^Filter File$/i));

    // The popover's search input has aria-label "Filter by text".
    const input = screen.getByLabelText("Filter by text");
    fireEvent.change(input, { target: { value: "movies/" } });

    expect(writes).toEqual(["movies/"]);
  });
});
