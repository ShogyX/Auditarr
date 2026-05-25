/**
 * Stage 29 — Built-in rule row behavior tests (post v1.10 redesign).
 *
 * Pre-v1.10 the Built-in rules lived in a dedicated tab. v1.10 merged
 * the Custom + Built-in tabs into a single "Rules" tab with an
 * All / Custom / Built-in quick-filter in the toolbar. These tests
 * pin what survived the merge:
 *
 *   - The merged tab count reflects the union (custom + built-in).
 *   - The kind-filter "Built-in" narrows the visible rows to seeded
 *     ones without firing a new request — the union response already
 *     carries both.
 *   - Built-in rows still render the "Built-in" badge.
 *   - Delete on built-in rows is disabled with the "disable instead"
 *     tooltip.
 *   - Duplicate on built-in rows is enabled with the "as custom"
 *     framing.
 *   - Duplicate POSTs the right endpoint.
 *   - Toggle PATCHes only the enabled field.
 *
 * The full edit/delete protection contract is covered by the backend
 * integration tests in ``test_rules_builtin_stage29.py``; these
 * frontend tests verify the UI surfaces the protection correctly
 * rather than re-asserting the same contract twice.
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
const apiPost = vi.fn();
const apiPatch = vi.fn();
const apiDelete = vi.fn();

vi.mock("@/services/apiClient", () => ({
  apiClient: {
    get: (path: string) => apiGet(path),
    post: (path: string, body?: unknown) => apiPost(path, body),
    put: vi.fn(async () => null),
    delete: (path: string) => apiDelete(path),
    patch: (path: string, body?: unknown) => apiPatch(path, body),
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

import { RulesPage } from "@/features/rules/RulesPage";

// ── Fixtures ─────────────────────────────────────────────────
const CUSTOM_RULE = {
  id: "r-cust",
  name: "Custom rule",
  description: "An operator-authored rule",
  enabled: true,
  priority: 100,
  is_builtin: false,
  last_evaluated_at: null,
  last_match_count: 0,
  created_at: "2026-05-01T00:00:00Z",
  updated_at: "2026-05-01T00:00:00Z",
  definition: {
    match: { field: "video_codec", op: "eq", value: "h264" },
    actions: [{ type: "add_tag", tag: "h264" }],
  },
};

const BUILTIN_RULE = {
  id: "r-builtin",
  name: "Orphaned files",
  description: "Flag files the scanner can no longer find on disk.",
  enabled: true,
  priority: 10,
  is_builtin: true,
  last_evaluated_at: null,
  last_match_count: 5,
  created_at: "2026-05-01T00:00:00Z",
  updated_at: "2026-05-01T00:00:00Z",
  definition: {
    match: { all: [{ field: "is_orphaned", op: "eq", value: true }] },
    actions: [
      { type: "set_severity", severity: "warn" },
      { type: "add_tag", tag: "orphaned" },
    ],
  },
};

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

beforeEach(() => {
  apiGet.mockReset();
  apiPost.mockReset();
  apiPatch.mockReset();
  apiDelete.mockReset();

  apiGet.mockImplementation(async (path: string) => {
    // The merged Rules tab queries the union; both rows come back
    // in a single payload (no separate /rules?is_builtin=true call
    // is needed any more).
    if (path === "/rules") return [CUSTOM_RULE, BUILTIN_RULE];
    if (path === "/rules?is_builtin=true") return [BUILTIN_RULE];
    if (path === "/rules/suggestions") return [];
    if (path === "/libraries") return [];
    if (path === "/system/runtime-settings") {
      return { rules_client_target: { value: "both", is_override: false } };
    }
    if (path === "/rules/vocabulary") {
      return {
        fields: [],
        operators: [],
        severity_levels: [],
        actions: [],
      };
    }
    return null;
  });
});

afterEach(() => {
  vi.clearAllMocks();
});

// ── Tests ────────────────────────────────────────────────────

describe("Stage 29 — Built-in rule rows on the merged Rules tab", () => {
  it("merged Rules tab count reflects the union", async () => {
    render(wrap(<RulesPage />));

    await waitFor(() => {
      const tab = screen.getByRole("tab", { name: /rules/i });
      // Custom (1) + built-in (1) = 2 rows in the union.
      expect(tab.textContent).toMatch(/rules.*2/i);
    });
  });

  it("kind-filter 'Built-in' narrows the visible rows to seeded ones", async () => {
    render(wrap(<RulesPage />));
    await screen.findByText("Custom rule");
    expect(screen.getByText("Orphaned files")).toBeInTheDocument();

    fireEvent.click(
      screen.getByRole("radio", { name: /filter rules: built-in/i }),
    );

    await waitFor(() => {
      expect(screen.queryByText("Custom rule")).not.toBeInTheDocument();
    });
    expect(screen.getByText("Orphaned files")).toBeInTheDocument();
  });

  it("renders a Built-in badge on built-in rows", async () => {
    render(wrap(<RulesPage />));
    await screen.findByText("Orphaned files");

    const row = screen.getByText("Orphaned files").closest("tr");
    expect(row).toBeTruthy();
    expect(
      within(row as HTMLElement).getByText(/built-in/i),
    ).toBeInTheDocument();
  });

  it("Delete button on a built-in row is disabled with helpful tooltip", async () => {
    render(wrap(<RulesPage />));
    await screen.findByText("Orphaned files");

    const row = screen.getByText("Orphaned files").closest("tr");
    const deleteBtn = within(row as HTMLElement).getByRole("button", {
      name: /delete orphaned files/i,
    });
    expect(deleteBtn).toBeDisabled();
    expect(deleteBtn.getAttribute("title")).toMatch(/disable instead/i);
  });

  it("Duplicate button on a built-in row is enabled with 'as custom' framing", async () => {
    render(wrap(<RulesPage />));
    await screen.findByText("Orphaned files");

    const row = screen.getByText("Orphaned files").closest("tr");
    const dupBtn = within(row as HTMLElement).getByRole("button", {
      name: /duplicate orphaned files as a custom rule/i,
    });
    expect(dupBtn).not.toBeDisabled();
    expect(dupBtn.getAttribute("title")).toMatch(/duplicate as a custom rule/i);
  });

  it("Duplicate on a built-in POSTs the duplicate endpoint", async () => {
    apiPost.mockImplementation(async (path: string) => {
      if (path === `/rules/${BUILTIN_RULE.id}/duplicate`) {
        return {
          ...BUILTIN_RULE,
          id: "r-newcopy",
          name: "Orphaned files (copy)",
          is_builtin: false,
          enabled: false,
        };
      }
      return null;
    });

    render(wrap(<RulesPage />));
    await screen.findByText("Orphaned files");
    const row = screen.getByText("Orphaned files").closest("tr");
    const dupBtn = within(row as HTMLElement).getByRole("button", {
      name: /duplicate orphaned files as a custom rule/i,
    });
    fireEvent.click(dupBtn);

    await waitFor(() => {
      expect(apiPost).toHaveBeenCalledWith(
        `/rules/${BUILTIN_RULE.id}/duplicate`,
        undefined,
      );
    });
  });

  it("toggling enabled on a built-in row PATCHes only the enabled field", async () => {
    apiPatch.mockImplementation(async () => ({
      ...BUILTIN_RULE,
      enabled: false,
    }));

    render(wrap(<RulesPage />));
    await screen.findByText("Orphaned files");

    const row = screen.getByText("Orphaned files").closest("tr");
    const toggle = within(row as HTMLElement).getByRole("switch");
    fireEvent.click(toggle);

    await waitFor(() => {
      expect(apiPatch).toHaveBeenCalledWith(
        `/rules/${BUILTIN_RULE.id}`,
        { enabled: false },
      );
    });
  });
});
