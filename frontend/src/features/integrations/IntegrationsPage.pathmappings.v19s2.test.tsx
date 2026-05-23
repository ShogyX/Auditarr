/**
 * PathMappingsPanel location tests.
 *
 * v1.9 Stage 2.1 originally moved the panel to /integrations and
 * replaced the in-Settings editor with a summary card linking back.
 *
 * v1.9 UI/UX Sprint 1 (3a): with the new flat Settings rail, the
 * Path mappings editor is now ALSO available as a first-class
 * section in Settings (?section=path-mappings). The summary card
 * is retired — the rail entry makes the surface discoverable.
 * /integrations still hosts the editor (the canonical-home choice
 * is intentionally deferred; both routes work).
 *
 * Pins:
 *   1. PathMappingsPanel renders on /integrations.
 *   2. PathMappingsPanel renders on /settings (default rail
 *      contains Path mappings as a first-class section).
 *
 * The panel itself reads from /system/path-mappings. We mock the API
 * to return a single integration with no mappings so the panel
 * renders its empty-state heading and we can locate it by accessible
 * text.
 */

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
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
    tokens: { accessToken: "x", refreshToken: "x", expiresAt: Date.now() + 6e4 },
    user: { id: "u1", username: "admin", role: "admin" },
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

import { IntegrationsPage } from "@/features/integrations/IntegrationsPage";
import { SettingsPage } from "@/features/settings/SettingsPage";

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
  apiGet.mockImplementation(async (path: string) => {
    if (path === "/libraries") return [];
    if (path === "/integrations") return [];
    if (path === "/integrations/kinds") return [];
    if (path.startsWith("/system/runtime-settings/describe")) {
      return { fields: [], categories: [] };
    }
    if (path.startsWith("/system/runtime-settings/values")) return {};
    if (path.startsWith("/system/runtime-settings/secrets")) return [];
    if (path.startsWith("/system/path-mappings/suggestions")) {
      return {
        library_roots: [],
        integration_paths: [],
        global_paths: [],
      };
    }
    if (path.startsWith("/system/path-mappings/global")) {
      return [];
    }
    if (path.startsWith("/system/path-mappings")) {
      return { integrations: [] };
    }
    if (path.startsWith("/system/config")) return { sections: [] };
    return null;
  });
});

afterEach(() => {
  vi.clearAllMocks();
});

describe("PathMappingsPanel home", () => {
  it("IntegrationsPage no longer renders the page-level Path-mappings panel", () => {
    // Stage 21 — per-integration path mappings now live inside
    // each integration tile's chevron drill-in. The full editor
    // is reachable via Settings → Path mappings (next test).
    render(wrap(<IntegrationsPage />));
    // Empty integrations + no global panel = no "Path mappings"
    // heading text on the page at all.
    expect(screen.queryByText(/path mappings/i)).not.toBeInTheDocument();
  });

  it("SettingsPage no longer exposes a Path mappings rail item", () => {
    // Stage 25 — Path mappings was removed from Settings entirely;
    // the per-integration editor lives inside each Integration
    // tile's drill-in. There is no global editor surface anymore.
    render(wrap(<SettingsPage />));
    expect(
      screen.queryByRole("tab", { name: /^path mappings$/i }),
    ).toBeNull();
  });
});
