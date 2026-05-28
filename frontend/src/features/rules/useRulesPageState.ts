/**
 * Stage 4 — Rules page state hook.
 *
 * Owns every piece of RulesPage state that used to live as inline
 * ``useState`` / ``useMemo`` in the page component:
 *
 *   - tab selection (custom / builtin / suggestions)
 *   - search box value
 *   - selected library for the Evaluate action (header)
 *   - import dialog open state
 *   - currently-reviewing suggestion (modal state)
 *
 * Also exposes the React Query results + mutation hooks the page
 * consumes so the orchestrator can stay declarative.
 *
 * Returns one big object because the page itself is the only
 * consumer; splitting into sub-hooks would just relocate the
 * boilerplate. Behaviour is preserved exactly so the existing tests
 * (``RulesPage.test.tsx``, ``RulesPage.stage29.test.tsx``) continue
 * to pass without modification.
 */

import { useMemo, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";

import { useConfirm } from "@/components/ui/ConfirmDialog";
import { useJobKinds } from "@/hooks/useAutomation";
import { useLibraries } from "@/hooks/useMedia";
import {
  useDeleteRule,
  useDuplicateRule,
  useEvaluateAllLibraries,
  useEvaluateAllProgress,
  useEvaluateLibrary,
  useRuleSuggestions,
  useRules,
  useRulesClientTarget,
  useRunAnalyzer,
  useSetRulesClientTarget,
  useUpdateRule,
  type EvaluateAllRun,
  type Rule,
  type RuleSuggestion,
  type RulesClientTarget,
} from "@/hooks/useRules";
import { toast } from "@/lib/toast";

import type { RulesTab } from "./rulesShared";

export interface UseRulesPageState {
  /* Queries. */
  rules: ReturnType<typeof useRules>;
  suggestions: ReturnType<typeof useRuleSuggestions>;
  libraries: ReturnType<typeof useLibraries>;

  /* Mutations. */
  remove: ReturnType<typeof useDeleteRule>;
  update: ReturnType<typeof useUpdateRule>;
  duplicate: ReturnType<typeof useDuplicateRule>;
  evaluate: ReturnType<typeof useEvaluateLibrary>;
  evaluateAll: ReturnType<typeof useEvaluateAllLibraries>;
  /** v1.11.1 — latest evaluate-all-libraries JobRun snapshot.
   *  Polled every 2s while running, 30s once terminal. The header
   *  renders a progress bar + per-library status when this is
   *  non-null. */
  evaluateAllRun: EvaluateAllRun | null;
  /** Playback analyzer re-run (refreshes rule recommendations).
   *  Already mounted on the Suggestions tab + Dashboard card; we
   *  expose it here so the Rules page header can surface a
   *  always-visible trigger that doesn't require switching to
   *  the Suggestions tab first. */
  runAnalyzer: ReturnType<typeof useRunAnalyzer>;
  onRerunRecommendations: () => void;
  /** v1.10 — current rules_client_target setting + setter. Drives
   *  the Plex / Jellyfin / Both toggle on the Rules page header.
   *  ``null`` when the caller isn't admin (the hook collapses the
   *  403 from the runtime-settings endpoint into a stable null so
   *  the toggle can hide). */
  clientTarget: RulesClientTarget | undefined | null;
  setClientTarget: (v: RulesClientTarget) => void;
  isClientTargetPending: boolean;
  /** v1.10 — quick-filter for the merged rules list. "all" shows
   *  every rule; "custom" filters to operator-authored; "builtin"
   *  filters to seeded rows. */
  ruleKindFilter: "all" | "custom" | "builtin";
  setRuleKindFilter: (v: "all" | "custom" | "builtin") => void;

  /* Tab + search + library-eval state. */
  tab: RulesTab;
  setTab: (t: RulesTab) => void;
  search: string;
  setSearch: (s: string) => void;
  selectedLibrary: string;
  setSelectedLibrary: (id: string) => void;

  /* Modal/dialog state. */
  importing: boolean;
  setImporting: (v: boolean) => void;
  reviewing: RuleSuggestion | null;
  setReviewing: (s: RuleSuggestion | null) => void;
  /* Stage 2: Automation "New schedule" dialog state lifted to URL.
   * ``?new=schedule`` opens the create dialog. The Rules page header
   * sets this when the user clicks New schedule on the Automation
   * tab; ``AutomationTabContent`` consumes it so the dialog state
   * isn't owned by either parent in isolation. URL-driven so a
   * refresh on ``/rules?tab=automation&new=schedule`` reopens the
   * dialog where the operator left it. */
  creatingSchedule: boolean;
  setCreatingSchedule: (v: boolean) => void;
  /* Stage 2: the header's "New schedule" button on the Automation
   * tab must disable while the job-kinds list is still loading
   * (clicking it would open a dialog whose kind-picker is empty).
   * Exposed here so the page-level header CTA can react without
   * importing the hook directly. */
  jobKindsLoading: boolean;

  /* Derived lists. */
  customRules: Rule[];
  visibleRules: Rule[];
  pendingSuggestionsCount: number;

  /** v1.11 — rule ids whose toggle PATCH is in flight. Rows in
   *  this set render a spinner instead of a switch and ignore
   *  further click events. The toggle handler also chains all
   *  enabled→disabled requests through a single Promise queue
   *  so the backend's recompute pass never races against itself.
   */
  pendingRuleIds: ReadonlySet<string>;

  /* Row-action handlers (single source so tests can stub mutations
   * without re-implementing the error/toast contract). */
  onDuplicate: (rule: Rule) => Promise<void>;
  onToggle: (rule: Rule) => void;
  onDelete: (rule: Rule) => void;
}

export function useRulesPageState(): UseRulesPageState {
  const confirm = useConfirm();
  const rules = useRules();
  const suggestions = useRuleSuggestions();
  const libraries = useLibraries();
  // Stage 2: we need to know whether the Automation kinds list is
  // still loading so the header's "New schedule" button can disable
  // until the kind-picker can be populated.
  const jobKinds = useJobKinds();

  const remove = useDeleteRule();
  const update = useUpdateRule();
  const duplicate = useDuplicateRule();
  const evaluate = useEvaluateLibrary();
  const evaluateAll = useEvaluateAllLibraries();
  const evaluateAllProgress = useEvaluateAllProgress();
  const runAnalyzer = useRunAnalyzer();
  const clientTargetQuery = useRulesClientTarget();
  const clientTargetMutation = useSetRulesClientTarget();

  const [tab, setTab] = useTabFromUrl();
  const [creatingSchedule, setCreatingSchedule] = useCreatingScheduleFromUrl();
  const [importing, setImporting] = useState(false);
  const [selectedLibrary, setSelectedLibrary] = useState<string>("");
  const [search, setSearch] = useState<string>("");
  const [reviewing, setReviewing] = useState<RuleSuggestion | null>(null);
  const [ruleKindFilter, setRuleKindFilter] = useState<
    "all" | "custom" | "builtin"
  >("all");

  // v1.10 — the Custom + Built-in tabs were merged into a single
  // Rules tab. Custom-only is now a quick-filter on the merged
  // list, not a separate query. ``customRules`` is kept for the
  // dashboard count badge (operator-authored row total).
  const customRules = useMemo(
    () => (rules.data ?? []).filter((r) => !r.is_builtin),
    [rules.data],
  );

  const visibleRules = useMemo(() => {
    let pool = rules.data ?? [];
    if (ruleKindFilter === "custom") {
      pool = pool.filter((r) => !r.is_builtin);
    } else if (ruleKindFilter === "builtin") {
      pool = pool.filter((r) => r.is_builtin);
    }
    const q = search.trim().toLowerCase();
    if (!q) return pool;
    return pool.filter(
      (r) =>
        r.name.toLowerCase().includes(q) ||
        (r.description ?? "").toLowerCase().includes(q),
    );
  }, [rules.data, ruleKindFilter, search]);

  const pendingSuggestionsCount = (suggestions.data ?? []).length;

  async function onDuplicate(rule: Rule) {
    try {
      const copy = await duplicate.mutateAsync(rule.id);
      toast(`Duplicated as ${copy.name}`, "ok");
    } catch (err) {
      toast(
        `Could not duplicate ${rule.name}: ${
          err instanceof Error ? err.message : String(err)
        }`,
        "error",
        5000,
      );
    }
  }

  // v1.11 — per-rule toggle state + FIFO queue.
  //
  // The PATCH that toggles ``enabled`` runs ``cleanup_tags_for_rule``
  // + ``recompute_severity_from_evaluations`` on every file the rule
  // ever matched, which on a 100k-file library takes multiple
  // seconds. Pre-fix the UI fired the request and stayed
  // interactive: an impatient operator could click the same switch
  // again (firing a second toggle that races the first) or fan
  // toggles across many rows in parallel, both of which produced
  // out-of-order rule_evaluations + tag drift.
  //
  // Two guards land here:
  //   1. ``pendingRuleIds`` — per-rule lock. The row renders a
  //      spinner while its id is in the set; toggle / edit / delete
  //      are no-ops for that row.
  //   2. ``toggleQueueRef`` — a single Promise chain. Each
  //      ``onToggle`` call appends a ``.then`` that awaits the
  //      mutation; rule N+1 doesn't start until rule N has
  //      committed + the React Query invalidation has run. Two
  //      operators or scripts hammering /rules toggles in parallel
  //      still get serialized client-side, which matches what the
  //      backend's "recompute then commit" loop expects.
  const [pendingRuleIds, setPendingRuleIds] = useState<Set<string>>(
    () => new Set(),
  );
  const toggleQueueRef = useRef<Promise<void>>(Promise.resolve());

  function onToggle(rule: Rule) {
    if (pendingRuleIds.has(rule.id)) {
      // Already in flight for this row — ignore the click so the
      // operator can't fire a second toggle that races the first.
      return;
    }
    setPendingRuleIds((prev) => {
      const next = new Set(prev);
      next.add(rule.id);
      return next;
    });
    const desiredEnabled = !rule.enabled;
    toggleQueueRef.current = toggleQueueRef.current.then(async () => {
      try {
        await update.mutateAsync({
          id: rule.id,
          patch: { enabled: desiredEnabled },
        });
      } catch (err) {
        toast(
          `Could not ${desiredEnabled ? "enable" : "disable"} ${rule.name}: ${
            err instanceof Error ? err.message : String(err)
          }`,
          "error",
          5000,
        );
      } finally {
        setPendingRuleIds((prev) => {
          if (!prev.has(rule.id)) return prev;
          const next = new Set(prev);
          next.delete(rule.id);
          return next;
        });
      }
    });
  }

  async function onDelete(rule: Rule) {
    if (await confirm({ title: `Delete rule "${rule.name}"?`, confirmLabel: "Delete" })) {
      remove.mutate(rule.id);
    }
  }

  async function onRerunRecommendations() {
    try {
      const result = await runAnalyzer.mutateAsync();
      const created = result.suggestions_created ?? 0;
      const examined =
        result.examined_events_total ?? result.examined_events ?? 0;
      toast(
        created > 0
          ? `Analyzer found ${created} new suggestion${created === 1 ? "" : "s"} from ${examined} playback event${examined === 1 ? "" : "s"}.`
          : `Analyzer examined ${examined} playback event${examined === 1 ? "" : "s"} — no new suggestions.`,
        "ok",
      );
    } catch (err) {
      toast(
        `Could not re-run analyzer: ${
          err instanceof Error ? err.message : String(err)
        }`,
        "error",
        5000,
      );
    }
  }

  return {
    rules,
    suggestions,
    libraries,
    remove,
    update,
    duplicate,
    evaluate,
    evaluateAll,
    evaluateAllRun: evaluateAllProgress.data ?? null,
    runAnalyzer,
    onRerunRecommendations,
    clientTarget: clientTargetQuery.data,
    setClientTarget: (v: RulesClientTarget) => {
      clientTargetMutation.mutate(v, {
        onError: (err: unknown) =>
          toast(
            `Could not update client target: ${
              err instanceof Error ? err.message : String(err)
            }`,
            "error",
            5000,
          ),
      });
    },
    isClientTargetPending: clientTargetMutation.isPending,
    ruleKindFilter,
    setRuleKindFilter,
    tab,
    setTab,
    search,
    setSearch,
    selectedLibrary,
    setSelectedLibrary,
    importing,
    setImporting,
    reviewing,
    setReviewing,
    creatingSchedule,
    setCreatingSchedule,
    jobKindsLoading: jobKinds.isLoading,
    customRules,
    visibleRules,
    pendingSuggestionsCount,
    pendingRuleIds,
    onDuplicate,
    onToggle,
    onDelete,
  };
}

// Stage 10 audit fix (Issue 15): the tab is derived from the
// URL ``?tab=`` query param so /rules?tab=automation lands
// directly on the Automation tab — that's what the /automation
// redirect relies on, and bookmarks/share links benefit too.
// Reading from URL also means refresh stays on the current tab
// without needing a separate persistence store.
const VALID_TABS: ReadonlySet<RulesTab> = new Set<RulesTab>([
  "custom",
  "templates",
  "suggestions",
  "automation",
]);

function isValidTab(value: string | null): value is RulesTab {
  return value !== null && (VALID_TABS as ReadonlySet<string>).has(value);
}

function useTabFromUrl(): [RulesTab, (next: RulesTab) => void] {
  const [searchParams, setSearchParams] = useSearchParams();
  const raw = searchParams.get("tab");
  // v1.10 — legacy "builtin" deep links land on the merged Rules tab.
  // Operators can then narrow via the kind-filter quick-toggle.
  const tab: RulesTab =
    raw === "builtin" ? "custom" : isValidTab(raw) ? raw : "custom";
  function setTab(next: RulesTab) {
    // ``replace`` so back-button doesn't accumulate one history
    // entry per tab click — that's noise the user doesn't want.
    const params = new URLSearchParams(searchParams);
    params.set("tab", next);
    setSearchParams(params, { replace: true });
  }
  return [tab, setTab];
}

// Stage 2: ``?new=schedule`` opens the New-schedule dialog on the
// Automation tab. URL-driven so the page header (which lives outside
// AutomationTabContent) and the body component can share the
// open/close signal without prop-drilling or a shared context. The
// dialog is closed by clearing the param, which also leaves a clean
// URL for sharing.
function useCreatingScheduleFromUrl(): [boolean, (v: boolean) => void] {
  const [searchParams, setSearchParams] = useSearchParams();
  const open = searchParams.get("new") === "schedule";
  function setOpen(next: boolean) {
    const params = new URLSearchParams(searchParams);
    if (next) {
      params.set("new", "schedule");
    } else {
      params.delete("new");
    }
    setSearchParams(params, { replace: true });
  }
  return [open, setOpen];
}
