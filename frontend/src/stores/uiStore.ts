import { create } from "zustand";
import { persist } from "zustand/middleware";

import { applyAccent, applyTheme, type AccentName } from "@/lib/accent";

export type Theme = "light" | "dark";
export type NavLayout = "sidebar" | "top";
export type RulesBuilderStyle = "form" | "visual";
/**
 * v1.9 UI/UX Sprint 2 (5b) — table row density. ``comfortable``
 * keeps the original 40px rows from the design package; ``compact``
 * flips ``--row-h`` to the existing ``--row-h-dense`` 32px token.
 * Setting is per-user and persisted alongside theme/accent.
 */
export type Density = "comfortable" | "compact";

/**
 * Stage 13 (plan §606) — canonical list of dashboard card
 * keys. The order here is the DEFAULT order operators see on
 * a fresh install / before they reorder anything.
 *
 * Used by:
 *   * The persist ``migrate`` callback (addendum B.10) to
 *     populate ``dashboardOrder`` for existing operators who
 *     don't have the key in their persisted state yet.
 *   * The DashboardPage card-rail rendering loop.
 *   * The card-reorder test to assert default semantics.
 *
 * If a future stage adds a new card, append the key here.
 * Existing operators' persisted ``dashboardOrder`` will not
 * contain the new key; the DashboardPage renderer falls
 * back to "render any card from this list that isn't in
 * dashboardOrder" so the new card surfaces by default.
 */
export const DASHBOARD_CARD_KEYS = [
  "severity",
  "libraries",
  "integrations",
  "categories",
  "live_now",
  "top-rules",
  "suggestions",
  "recent-scans",
  "recent-jobs",
] as const;

export type DashboardCardKey = (typeof DASHBOARD_CARD_KEYS)[number];

/**
 * v1.9.x dashboard IA redesign — top-level tab the operator last
 * looked at. Persisted so returning to the dashboard restores the
 * same view (the "Activity" tab is sticky for ops checking job
 * runs; "Library" is the default for a fresh visit).
 *
 * Adding a new tab? Append the key here and update
 * ``DashboardPage``'s tab list. Existing operators with an older
 * persisted value still get a valid (typed) fallback because the
 * page resolves unknown values to the default.
 */
export const DASHBOARD_TABS = [
  "library",
  "activity",
  "playback",
  "suggestions",
] as const;

export type DashboardTab = (typeof DASHBOARD_TABS)[number];

export interface UiPreferences {
  theme: Theme;
  accent: AccentName;
  nav: NavLayout;
  rulesBuilder: RulesBuilderStyle;
  /** v1.9 UI/UX Sprint 2 (5b) — table row density. */
  density: Density;
  /**
   * Stage 11 audit fix (Issue 16): keys of dashboard sections the
   * operator has collapsed. Stored as ``string[]`` rather than
   * ``Set<string>`` because zustand/persist serializes the store
   * to JSON and Sets become empty objects in transit. Helpers on
   * the store keep the semantic Set-like (toggle / reset).
   */
  dashboardHidden: string[];
  /**
   * Stage 13 (plan §606) — operator-defined card order. When
   * empty (fresh install or pre-Stage-13 persisted state),
   * the page renders ``DASHBOARD_CARD_KEYS`` directly. The
   * persist migrate callback below populates this on first
   * rehydrate so existing operators don't see their layout
   * jump.
   */
  dashboardOrder: string[];
  /**
   * Stage 13 (plan §606) — explicit "disabled" column. A
   * card in this list is hidden from the main grid and
   * appears in the collapsible "Disabled cards" rail.
   * Semantically different from ``dashboardHidden`` (which
   * is the existing "collapsed but still in the grid"
   * concept) — the rail surface is for cards the operator
   * has actively removed from their dashboard.
   */
  dashboardDisabled: string[];
  /**
   * v1.9.x dashboard IA redesign — currently active top-level
   * tab. ``library`` is the at-a-glance default; ``activity``,
   * ``playback``, ``suggestions`` group the dense drill-in
   * sections.
   */
  dashboardTab: DashboardTab;
}

interface UiStore extends UiPreferences {
  setTheme: (theme: Theme) => void;
  toggleTheme: () => void;
  setAccent: (accent: AccentName) => void;
  setNav: (nav: NavLayout) => void;
  setRulesBuilder: (style: RulesBuilderStyle) => void;
  setDensity: (density: Density) => void;
  setMany: (patch: Partial<UiPreferences>) => void;
  /** Toggle a dashboard section's collapsed/expanded state. */
  toggleDashboardSection: (key: string) => void;
  /** Restore every dashboard section to expanded. */
  resetDashboardLayout: () => void;
  /** Stage 13 — move a card to the disabled rail. */
  disableDashboardCard: (key: string) => void;
  /** Stage 13 — restore a disabled card to the active grid. */
  enableDashboardCard: (key: string) => void;
  /** Stage 13 — replace ``oldKey`` with ``newKey``: ``oldKey``
   *  goes to the disabled rail and ``newKey`` takes its
   *  position in ``dashboardOrder``. If ``newKey`` was
   *  already in the order, the two cards swap positions
   *  instead. */
  replaceDashboardCard: (oldKey: string, newKey: string) => void;
  /** v1.9.x dashboard IA redesign — switch the active top-level
   *  tab. */
  setDashboardTab: (tab: DashboardTab) => void;
}

const DEFAULTS: UiPreferences = {
  theme: "light",
  accent: "indigo",
  nav: "sidebar",
  rulesBuilder: "form",
  density: "comfortable",
  dashboardHidden: [],
  // Stage 13: default to the canonical order. The persist
  // migrate callback below also sets this when an existing
  // operator's persisted state is missing the key — addendum
  // B.10 mandates we don't break their layout.
  dashboardOrder: [...DASHBOARD_CARD_KEYS],
  dashboardDisabled: [],
  dashboardTab: "library",
};

/**
 * v1.9 UI/UX Sprint 2 (5b): apply the density preference to the
 * document root as a data attribute. CSS reads ``[data-density=...]``
 * to flip the ``--row-h`` token between 40px (comfortable) and the
 * existing 32px ``--row-h-dense`` (compact).
 */
function applyDensity(density: Density): void {
  if (typeof document === "undefined") return;
  document.documentElement.setAttribute("data-density", density);
}

export const useUiStore = create<UiStore>()(
  persist(
    (set, get) => ({
      ...DEFAULTS,
      setTheme: (theme) => {
        applyTheme(theme);
        applyAccent(get().accent, theme);
        set({ theme });
      },
      toggleTheme: () => get().setTheme(get().theme === "dark" ? "light" : "dark"),
      setAccent: (accent) => {
        applyAccent(accent, get().theme);
        set({ accent });
      },
      setNav: (nav) => set({ nav }),
      setRulesBuilder: (rulesBuilder) => set({ rulesBuilder }),
      setDensity: (density) => {
        applyDensity(density);
        set({ density });
      },
      setMany: (patch) => {
        const next = { ...get(), ...patch };
        applyTheme(next.theme);
        applyAccent(next.accent, next.theme);
        applyDensity(next.density);
        set(patch);
      },
      toggleDashboardSection: (key) => {
        const current = get().dashboardHidden;
        const next = current.includes(key)
          ? current.filter((k) => k !== key)
          : [...current, key];
        set({ dashboardHidden: next });
      },
      resetDashboardLayout: () =>
        set({
          dashboardHidden: [],
          dashboardOrder: [...DASHBOARD_CARD_KEYS],
          dashboardDisabled: [],
          dashboardTab: "library",
        }),
      disableDashboardCard: (key) => {
        const state = get();
        const order = state.dashboardOrder.filter((k) => k !== key);
        const disabled = state.dashboardDisabled.includes(key)
          ? state.dashboardDisabled
          : [...state.dashboardDisabled, key];
        set({ dashboardOrder: order, dashboardDisabled: disabled });
      },
      enableDashboardCard: (key) => {
        const state = get();
        const disabled = state.dashboardDisabled.filter((k) => k !== key);
        const order = state.dashboardOrder.includes(key)
          ? state.dashboardOrder
          : [...state.dashboardOrder, key];
        set({ dashboardOrder: order, dashboardDisabled: disabled });
      },
      replaceDashboardCard: (oldKey, newKey) => {
        const state = get();
        if (oldKey === newKey) return;

        const order = [...state.dashboardOrder];
        const disabled = [...state.dashboardDisabled];

        const oldIdx = order.indexOf(oldKey);
        if (oldIdx === -1) return; // nothing to replace.

        const newIdxInOrder = order.indexOf(newKey);
        if (newIdxInOrder !== -1) {
          // Both currently in the grid → swap positions.
          order[oldIdx] = newKey;
          order[newIdxInOrder] = oldKey;
          set({ dashboardOrder: order });
          return;
        }

        // ``newKey`` is coming from the disabled rail.
        // Replace ``oldKey`` with ``newKey`` in the order;
        // ``oldKey`` moves to the rail.
        order[oldIdx] = newKey;
        const newDisabled = disabled.filter((k) => k !== newKey);
        if (!newDisabled.includes(oldKey)) newDisabled.push(oldKey);
        set({
          dashboardOrder: order,
          dashboardDisabled: newDisabled,
        });
      },
      setDashboardTab: (tab) => set({ dashboardTab: tab }),
    }),
    {
      name: "auditarr.ui",
      // Stage 13 (addendum B.10) — version 1 introduced
      // ``dashboardOrder`` + ``dashboardDisabled``.
      // v1.9.x dashboard IA redesign — version 2 introduces
      // ``dashboardTab``. Existing persisted state is missing
      // the key; the migrate callback defaults it to the
      // at-a-glance ``library`` tab.
      version: 3,
      migrate: (persistedState: unknown, fromVersion: number) => {
        const s = (persistedState ?? {}) as Partial<UiPreferences>;
        if (fromVersion < 1) {
          // Compute the order from current visible cards.
          // Visible = every canonical card NOT in
          // ``dashboardHidden``. Existing operators see their
          // collapsed sections preserved AND a sensible
          // default order matching what they're already
          // looking at.
          const hidden = new Set(s.dashboardHidden ?? []);
          const visible = DASHBOARD_CARD_KEYS.filter(
            (k) => !hidden.has(k),
          );
          // Cards in ``hidden`` are still in the grid (just
          // collapsed). They should also be in
          // ``dashboardOrder`` — collapse and disable are
          // different concepts. Re-add them at the end so
          // the operator-visible cards stay first.
          const collapsedAtEnd = DASHBOARD_CARD_KEYS.filter((k) =>
            hidden.has(k),
          );
          return {
            ...s,
            dashboardOrder: s.dashboardOrder ?? [
              ...visible,
              ...collapsedAtEnd,
            ],
            dashboardDisabled: s.dashboardDisabled ?? [],
            dashboardTab: s.dashboardTab ?? "library",
          };
        }
        if (fromVersion < 2) {
          return { ...s, dashboardTab: s.dashboardTab ?? "library" };
        }
        if (fromVersion < 3) {
          // v1.10 redesign: the operator-facing "Disable this card"
          // affordance is gone (DashboardCardMenu only mounts inside
          // drawers now). Operators upgrading from v1.9 with cards
          // disabled would see those drawers silently render empty.
          // Clear the disabled set so every drawer drill-in works
          // out of the box. The hidden / order state is harmless
          // (the new dashboard doesn't read it) so we keep it.
          return { ...s, dashboardDisabled: [] };
        }
        return s;
      },
      // Stage 20: re-apply theme + accent to the DOM after rehydrate.
      // Without this, a page reload that reads a persisted dark theme
      // out of localStorage would update the store but leave the
      // <html data-theme=""> attribute unset, and the user would see
      // light tokens until the first manual toggle.
      onRehydrateStorage: () => (state) => {
        if (!state) return;
        applyTheme(state.theme);
        applyAccent(state.accent, state.theme);
        applyDensity(state.density ?? "comfortable");
      },
    },
  ),
);

/** Initialize CSS variables on app boot from the persisted state. */
export function bootstrapUi(): void {
  const { theme, accent, density } = useUiStore.getState();
  applyTheme(theme);
  applyAccent(accent, theme);
  applyDensity(density);
}
