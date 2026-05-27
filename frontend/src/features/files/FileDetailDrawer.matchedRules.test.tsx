/**
 * FileDetailDrawer — matched rules active/inactive split.
 *
 * Pins the v1.10 behavior change to the drawer's "Matched rules"
 * section:
 *
 *   1. Header count reflects ACTIVE rules only (rules whose
 *      ``rule_enabled === true``). Inactive matches are NOT in the
 *      count.
 *   2. Active rules render in the main list above the fold.
 *   3. Inactive matches hide behind a "Show N inactive matches"
 *      disclosure when there are any AND at least one active match
 *      exists. Clicking the disclosure reveals them.
 *   4. When every match is inactive (every rule that ever fired on
 *      this file has been disabled since), a one-line note explains
 *      why the active list is empty and the inactive rows render
 *      directly below — no disclosure needed because there's
 *      nothing else to choose between.
 *   5. When there are no evaluations at all, the original
 *      "no rules matched" empty state still renders.
 */

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import {
  afterEach,
  beforeEach,
  describe,
  expect,
  it,
  vi,
} from "vitest";
import type { ReactNode } from "react";
import { MemoryRouter } from "react-router-dom";

const apiGet = vi.fn();

vi.mock("@/services/apiClient", () => ({
  apiClient: {
    get: (path: string) => apiGet(path),
    post: vi.fn(async () => null),
    put: vi.fn(async () => null),
    delete: vi.fn(async () => null),
    patch: vi.fn(async () => null),
  },
  ApiError: class extends Error {
    status = 500;
    code = "test";
  },
}));

vi.mock("@/stores/authStore", () => {
  const state = {
    tokens: {
      accessToken: "x",
      refreshToken: "x",
      expiresAt: Date.now() + 6e4,
    },
    user: { id: "u1", username: "tester", role: "admin" },
    isHydrated: true,
    setTokens: vi.fn(),
    setSession: vi.fn(),
    setUser: vi.fn(),
    clear: vi.fn(),
    hydrate: vi.fn(),
  };
  type S = typeof state;
  const useAuthStore = vi.fn((sel?: (s: S) => unknown) =>
    typeof sel === "function" ? sel(state) : state,
  ) as unknown as ((sel?: (s: S) => unknown) => unknown) & {
    getState: () => S;
    persist: { hasHydrated: () => boolean };
  };
  useAuthStore.getState = () => state;
  useAuthStore.persist = { hasHydrated: () => true };
  return { useAuthStore };
});

vi.mock("@/lib/toast", () => ({ toast: vi.fn() }));

import { FileDetailDrawer } from "@/features/files/FileDetailDrawer";

const SUMMARY = {
  id: "m-aaa",
  library_id: "lib-1",
  path: "/data/Movies/a.mkv",
  relative_path: "Movies/a.mkv",
  filename: "a.mkv",
  extension: "mkv",
  size_bytes: 1_000_000,
  mtime: "2026-05-10T12:00:00Z",
  category: "media",
  severity: "warn",
  severity_rank: 30,
  container: "matroska",
  video_codec: "h264",
  audio_codec: "aac",
  width: 1920,
  height: 1080,
  has_subtitles: false,
  is_orphaned: false,
};

const DETAIL = {
  ...SUMMARY,
  duration_seconds: 3600,
  bitrate_kbps: 8000,
  subtitle_codec: null,
  framerate: 23.976,
  subtitle_languages: null,
  audio_languages: ["eng"],
  probe: null,
  probe_failed: false,
  probe_error: null,
  last_scan_id: "scan-1",
  seen_at: "2026-05-10T12:00:00Z",
  created_at: "2026-05-01T00:00:00Z",
  updated_at: "2026-05-10T12:00:00Z",
};

function evaluation(opts: {
  rule_id: string;
  rule_name: string;
  rule_enabled: boolean;
  severity?: string;
  severity_rank?: number;
}) {
  return {
    media_file_id: SUMMARY.id,
    rule_id: opts.rule_id,
    rule_name: opts.rule_name,
    rule_enabled: opts.rule_enabled,
    severity: opts.severity ?? "warn",
    severity_rank: opts.severity_rank ?? 30,
    actions_summary: {},
    evaluated_at: "2026-05-10T12:00:00Z",
  };
}

function wrap(child: ReactNode): ReactNode {
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false, refetchOnWindowFocus: false } },
  });
  return (
    <QueryClientProvider client={qc}>
      <MemoryRouter>{child}</MemoryRouter>
    </QueryClientProvider>
  );
}

function mockGets(evaluations: ReturnType<typeof evaluation>[]) {
  apiGet.mockImplementation(async (path: string) => {
    if (path === `/media/${SUMMARY.id}`) return DETAIL;
    if (path === `/media/${SUMMARY.id}/evaluations`) return evaluations;
    if (path === `/media/${SUMMARY.id}/tags`) return [];
    if (path.startsWith("/playback/events?")) {
      return { items: [], total: 0, offset: 0, limit: 10 };
    }
    return null;
  });
}

beforeEach(() => {
  apiGet.mockReset();
});

afterEach(() => {
  vi.clearAllMocks();
});

describe("FileDetailDrawer — matched rules active/inactive split", () => {
  it("header count reflects ACTIVE matches only", async () => {
    mockGets([
      evaluation({
        rule_id: "r1",
        rule_name: "Active rule A",
        rule_enabled: true,
      }),
      evaluation({
        rule_id: "r2",
        rule_name: "Active rule B",
        rule_enabled: true,
      }),
      evaluation({
        rule_id: "r3",
        rule_name: "Inactive rule",
        rule_enabled: false,
      }),
    ]);

    render(wrap(<FileDetailDrawer file={SUMMARY} onClose={() => {}} />));

    // Wait for the matched-rules section to land. Count appears
    // next to the section header.
    const header = await screen.findByText("Matched rules");
    const section = header.closest(".file-drawer-section");
    expect(section).toBeTruthy();
    await waitFor(() => {
      expect(
        within(section as HTMLElement).getByText("2"),
      ).toBeInTheDocument();
    });
  });

  it("active rows render above the fold, inactive hide behind disclosure", async () => {
    mockGets([
      evaluation({
        rule_id: "r1",
        rule_name: "Active rule",
        rule_enabled: true,
      }),
      evaluation({
        rule_id: "r2",
        rule_name: "Inactive rule",
        rule_enabled: false,
      }),
    ]);

    render(wrap(<FileDetailDrawer file={SUMMARY} onClose={() => {}} />));

    // Active rule is in the DOM and not opacity-faded.
    await waitFor(() => {
      expect(screen.getByText("Active rule")).toBeInTheDocument();
    });
    // Inactive rule is NOT yet rendered.
    expect(screen.queryByText("Inactive rule")).toBeNull();
    // Disclosure button reflects the count.
    const toggle = screen.getByRole("button", {
      name: /show 1 inactive match/i,
    });
    expect(toggle).toHaveAttribute("aria-expanded", "false");

    fireEvent.click(toggle);

    // Inactive rule appears after click.
    await waitFor(() => {
      expect(screen.getByText("Inactive rule")).toBeInTheDocument();
    });
    expect(toggle).toHaveAttribute("aria-expanded", "true");
  });

  it("only-inactive matches surface as a single inline note + visible list", async () => {
    mockGets([
      evaluation({
        rule_id: "r1",
        rule_name: "Inactive rule A",
        rule_enabled: false,
      }),
      evaluation({
        rule_id: "r2",
        rule_name: "Inactive rule B",
        rule_enabled: false,
      }),
    ]);

    render(wrap(<FileDetailDrawer file={SUMMARY} onClose={() => {}} />));

    // The "no currently-enabled rules" note explains the empty
    // active list and references the inactive count.
    await waitFor(() => {
      expect(
        screen.getByText(/no currently-enabled rules/i),
      ).toBeInTheDocument();
    });
    // Both inactive rules render directly (no disclosure needed
    // because there's nothing else to compare them against).
    expect(screen.getByText("Inactive rule A")).toBeInTheDocument();
    expect(screen.getByText("Inactive rule B")).toBeInTheDocument();
    // And the disclosure button is NOT rendered in this case.
    expect(
      screen.queryByRole("button", { name: /show.*inactive/i }),
    ).toBeNull();
  });

  it("no-evaluations case still renders the original empty state", async () => {
    mockGets([]);

    render(wrap(<FileDetailDrawer file={SUMMARY} onClose={() => {}} />));

    await waitFor(() => {
      expect(
        screen.getByText(/no rules matched this file/i),
      ).toBeInTheDocument();
    });
  });
});
