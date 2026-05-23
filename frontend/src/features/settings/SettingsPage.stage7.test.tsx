/**
 * SettingsPage layout tests.
 *
 * Pre-Sprint-1: pinned the 3-tab × 4-sub-tab segmented structure.
 *
 * v1.9 UI/UX Sprint 1 (3a): the page is now driven by a single
 * URL-backed left rail with grouped sections. These tests now pin
 * the rail's behaviour:
 *   1. The rail renders the three section groups (Workspace /
 *      Server / Security) with their canonical members.
 *   2. Clicking a rail item switches the active section and
 *      reflects in aria-selected.
 *   3. The Audit log rail item is a navigation link to
 *      /settings/audit (the standalone page).
 *   4. The Account-security section surfaces the existing
 *      AccountSecurityCard with its /account link.
 *
 * Networking is mocked at apiClient so the page can render the
 * full section tree without 404s.
 */

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  fireEvent,
  render,
  screen,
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

import { SettingsPage } from "@/features/settings/SettingsPage";

function wrap(child: ReactNode, initialPath = "/settings"): ReactNode {
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false, refetchOnWindowFocus: false } },
  });
  return (
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[initialPath]}>{child}</MemoryRouter>
    </QueryClientProvider>
  );
}

beforeEach(() => {
  apiGet.mockReset();
  apiGet.mockImplementation(async (path: string) => {
    if (path === "/libraries") return [];
    if (path.startsWith("/system/runtime-settings/describe")) {
      return { fields: [], categories: [] };
    }
    if (path.startsWith("/system/runtime-settings/values")) return {};
    if (path.startsWith("/system/runtime-settings/secrets")) return [];
    if (path.startsWith("/system/path-mappings")) {
      return { integrations: [] };
    }
    if (path.startsWith("/system/config")) {
      return { sections: [] };
    }
    return null;
  });
});

afterEach(() => {
  vi.clearAllMocks();
});

describe("v1.9 UI/UX Sprint 1 (3a) — Settings flat rail", () => {
  it("renders the three section groups in the rail", () => {
    render(wrap(<SettingsPage />));
    const rail = screen.getByRole("tablist", { name: /settings sections/i });
    // Group headings are visible inside the rail
    expect(within(rail).getByText(/^workspace$/i)).toBeInTheDocument();
    expect(within(rail).getByText(/^server$/i)).toBeInTheDocument();
    expect(within(rail).getByText(/^security$/i)).toBeInTheDocument();
  });

  it("rail surfaces canonical workspace + server sections", () => {
    // Stage 25 — Libraries moved to /libraries, Path mappings lives
    // inside Integrations tiles, Secrets removed. The new canonical
    // set surfaces Dashboard / Runtime / Housekeeping / Updates.
    render(wrap(<SettingsPage />));
    const rail = screen.getByRole("tablist", { name: /settings sections/i });
    expect(
      within(rail).getByRole("tab", { name: /^dashboard$/i }),
    ).toBeInTheDocument();
    expect(
      within(rail).getByRole("tab", { name: /^runtime$/i }),
    ).toBeInTheDocument();
    expect(
      within(rail).getByRole("tab", { name: /^housekeeping$/i }),
    ).toBeInTheDocument();
    expect(
      within(rail).getByRole("tab", { name: /^updates$/i }),
    ).toBeInTheDocument();
  });

  it("defaults to the Dashboard section (aria-selected=true)", () => {
    // Stage 25 — default section is now Dashboard.
    render(wrap(<SettingsPage />));
    const rail = screen.getByRole("tablist", { name: /settings sections/i });
    const dashTab = within(rail).getByRole("tab", { name: /^dashboard$/i });
    expect(dashTab.getAttribute("aria-selected")).toBe("true");
  });

  it("clicking a rail item flips aria-selected", () => {
    render(wrap(<SettingsPage />));
    const rail = screen.getByRole("tablist", { name: /settings sections/i });
    fireEvent.click(
      within(rail).getByRole("tab", { name: /^housekeeping$/i }),
    );
    expect(
      within(rail)
        .getByRole("tab", { name: /^housekeeping$/i })
        .getAttribute("aria-selected"),
    ).toBe("true");
    expect(
      within(rail)
        .getByRole("tab", { name: /^dashboard$/i })
        .getAttribute("aria-selected"),
    ).toBe("false");
  });

  it("URL ?section=runtime preselects the Runtime section", () => {
    render(wrap(<SettingsPage />, "/settings?section=runtime"));
    const rail = screen.getByRole("tablist", { name: /settings sections/i });
    expect(
      within(rail)
        .getByRole("tab", { name: /^runtime$/i })
        .getAttribute("aria-selected"),
    ).toBe("true");
  });

  it("Audit log rail item is a link to /settings/audit", () => {
    render(wrap(<SettingsPage />));
    const link = screen.getByRole("link", { name: /^audit log$/i });
    expect(link.getAttribute("href")).toBe("/settings/audit");
  });

  it("Account-security section renders the AccountSecurityCard with a link to /account", () => {
    render(wrap(<SettingsPage />, "/settings?section=account-security"));
    expect(screen.getByText(/account security/i)).toBeInTheDocument();
    const link = screen.getByRole("link", { name: /open account settings/i });
    expect(link.getAttribute("href")).toBe("/account");
  });

  it("rail search filters items by label", () => {
    render(wrap(<SettingsPage />));
    const search = screen.getByLabelText(/search settings/i);
    fireEvent.change(search, { target: { value: "runt" } });
    const rail = screen.getByRole("tablist", { name: /settings sections/i });
    expect(
      within(rail).getByRole("tab", { name: /^runtime$/i }),
    ).toBeInTheDocument();
    expect(
      within(rail).queryByRole("tab", { name: /^dashboard$/i }),
    ).toBeNull();
  });
});
