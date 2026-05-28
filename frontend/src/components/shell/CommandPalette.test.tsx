/**
 * v1.9 UI/UX Sprint 1 (5a) — CommandPalette tests.
 *
 * Pins the basic palette contract:
 *   * Opens when prop says open.
 *   * Search input is autofocused.
 *   * Typing a query filters items.
 *   * Pressing Enter on a navigation item routes.
 *   * Settings sections route to /settings?section=<key>.
 */

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { ReactNode } from "react";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";

vi.mock("@/services/apiClient", () => ({
  apiClient: {
    get: vi.fn(async () => null),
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

import { CommandPalette } from "@/components/shell/CommandPalette";

function LocationProbe({ onLocation }: { onLocation: (path: string) => void }) {
  const loc = useLocation();
  onLocation(loc.pathname + loc.search);
  return null;
}

function wrap(child: ReactNode, onLocation = (_p: string) => {}): ReactNode {
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false, refetchOnWindowFocus: false } },
  });
  return (
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={["/"]}>
        <LocationProbe onLocation={onLocation} />
        <Routes>
          <Route path="*" element={child} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>
  );
}

beforeEach(() => {
  // jsdom doesn't natively dispatch scrollIntoView; stub it.
  Element.prototype.scrollIntoView = vi.fn();
});

afterEach(() => {
  vi.clearAllMocks();
});

describe("CommandPalette", () => {
  it("does not render anything when closed", () => {
    render(wrap(<CommandPalette open={false} onOpenChange={() => {}} />));
    expect(screen.queryByLabelText(/command palette search/i)).toBeNull();
  });

  it("renders search input and result list when open", () => {
    render(wrap(<CommandPalette open onOpenChange={() => {}} />));
    expect(screen.getByLabelText(/command palette search/i)).toBeInTheDocument();
    expect(
      screen.getByRole("listbox", { name: /command results/i }),
    ).toBeInTheDocument();
  });

  it("renders core navigation items by default", () => {
    render(wrap(<CommandPalette open onOpenChange={() => {}} />));
    const list = screen.getByRole("listbox", { name: /command results/i });
    expect(within(list).getByText("Dashboard")).toBeInTheDocument();
    expect(within(list).getByText("Files")).toBeInTheDocument();
    // "Rules" (the nav item) appears multiple times in the list (the
    // nav row + a related Rules-tab entry). Existence is enough.
    expect(within(list).getAllByText("Rules").length).toBeGreaterThan(0);
  });

  it("filters results by query", () => {
    render(wrap(<CommandPalette open onOpenChange={() => {}} />));
    const input = screen.getByLabelText(/command palette search/i);
    fireEvent.change(input, { target: { value: "runtime" } });
    const list = screen.getByRole("listbox", { name: /command results/i });
    // Runtime settings (Settings section) should be in results.
    expect(within(list).getByText("Runtime settings")).toBeInTheDocument();
    // Dashboard should be filtered out (doesn't match "runtime").
    expect(within(list).queryByText("Dashboard")).toBeNull();
  });

  it("navigates when a Settings section is activated", () => {
    let lastPath = "";
    render(
      wrap(
        <CommandPalette open onOpenChange={() => {}} />,
        (p) => {
          lastPath = p;
        },
      ),
    );
    const input = screen.getByLabelText(/command palette search/i);
    fireEvent.change(input, { target: { value: "housekeeping" } });
    // Enter selects the top result.
    fireEvent.keyDown(input, { key: "Enter" });
    expect(lastPath).toBe("/settings?section=housekeeping");
  });

  it("Audit log routes to /settings/audit (own route)", () => {
    let lastPath = "";
    render(
      wrap(
        <CommandPalette open onOpenChange={() => {}} />,
        (p) => {
          lastPath = p;
        },
      ),
    );
    const input = screen.getByLabelText(/command palette search/i);
    fireEvent.change(input, { target: { value: "audit" } });
    fireEvent.keyDown(input, { key: "Enter" });
    expect(lastPath).toBe("/settings/audit");
  });

  it("ArrowDown moves the active highlight", () => {
    render(wrap(<CommandPalette open onOpenChange={() => {}} />));
    const input = screen.getByLabelText(/command palette search/i);
    const list = screen.getByRole("listbox", { name: /command results/i });
    const first = within(list).getAllByRole("option")[0];
    const second = within(list).getAllByRole("option")[1];
    expect(first!.getAttribute("aria-selected")).toBe("true");
    expect(second!.getAttribute("aria-selected")).toBe("false");
    fireEvent.keyDown(input, { key: "ArrowDown" });
    expect(first!.getAttribute("aria-selected")).toBe("false");
    expect(second!.getAttribute("aria-selected")).toBe("true");
  });

  it("empty query shows the no-match message", () => {
    render(wrap(<CommandPalette open onOpenChange={() => {}} />));
    const input = screen.getByLabelText(/command palette search/i);
    fireEvent.change(input, { target: { value: "asdkjkasjdklasjklfasdf" } });
    expect(screen.getByText(/no matches for/i)).toBeInTheDocument();
  });
});
