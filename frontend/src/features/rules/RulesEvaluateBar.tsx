/**
 * Stage 4 — Rules page header "evaluate library" controls.
 *
 * Extracted from the inline JSX in the ``PageHeader`` ``actions``
 * prop. Renders the library picker + Evaluate button. The selected
 * library state lives in ``useRulesPageState``; this component is
 * purely presentational.
 */

import { Button } from "@/components/ui/Button";
import { Icon } from "@/components/ui/Icon";
import type { EvaluateAllRun, RulesClientTarget } from "@/hooks/useRules";
import { cn } from "@/lib/cn";

export interface RulesEvaluateBarProps {
  libraries: { id: string; name: string }[];
  selectedLibrary: string;
  onSelectLibrary: (id: string) => void;
  onEvaluate: () => void;
  isEvaluating: boolean;
  onEvaluateAll: () => void;
  isEvaluatingAll: boolean;
  /** v1.11.1 — latest evaluate-all-libraries JobRun, polled by
   *  the parent. When non-null and ``status === "running"`` the
   *  bar renders a live progress indicator next to the button
   *  and disables further clicks until the run finishes. */
  evaluateAllRun: EvaluateAllRun | null;
  /** Re-run the playback analyzer that generates rule
   *  recommendations. Surfaced here so the action is reachable
   *  from any Rules tab — pre-this-change the only triggers were
   *  buried inside the Suggestions tab grid and the Dashboard
   *  card, so operators on Custom / Built-in / Templates /
   *  Automation had no way to refresh recommendations without
   *  switching tabs. */
  onRerunRecommendations: () => void;
  isRerunningRecommendations: boolean;
  /** v1.10 — current `rules_client_target` setting. Drives the
   *  Plex / Jellyfin / Both segmented toggle.
   *
   *  · ``undefined`` while the setting query is in flight — toggle
   *    is rendered but disabled.
   *  · ``null`` when the caller doesn't have admin role (the
   *    backend endpoint is admin-gated). The toggle is hidden
   *    entirely because a non-admin can't change the setting
   *    anyway; surfacing a permanently-disabled toggle would be
   *    confusing.
   *  · A real value — toggle is rendered and interactive. */
  clientTarget: RulesClientTarget | undefined | null;
  onChangeClientTarget: (value: RulesClientTarget) => void;
  isClientTargetPending: boolean;
}

const CLIENT_TARGETS: { value: RulesClientTarget; label: string; title: string }[] = [
  {
    value: "both",
    label: "Both",
    title: "Evaluate every scoped rule (operator runs both servers).",
  },
  {
    value: "plex",
    label: "Plex",
    title: "Skip Jellyfin-only rules.",
  },
  {
    value: "jellyfin",
    label: "Jellyfin",
    title: "Skip Plex-only rules.",
  },
];

export function RulesEvaluateBar({
  libraries,
  selectedLibrary,
  onSelectLibrary,
  onEvaluate,
  isEvaluating,
  onEvaluateAll,
  isEvaluatingAll,
  onRerunRecommendations,
  isRerunningRecommendations,
  clientTarget,
  onChangeClientTarget,
  isClientTargetPending,
  evaluateAllRun,
}: RulesEvaluateBarProps) {
  // v1.11.1 — a running JobRun keeps the Evaluate-all button busy
  // even after the POST returns (the POST only enqueues; the actual
  // work happens in the worker over the next ~minutes). Without
  // this the spinner disappeared in ~70ms and the operator thought
  // the click did nothing.
  const evaluateAllRunning = evaluateAllRun?.status === "running";
  const busy =
    isEvaluating ||
    isEvaluatingAll ||
    isRerunningRecommendations ||
    evaluateAllRunning;
  const progress = evaluateAllRun?.progress ?? null;
  // Coarse percentage = libraries fully done / total. We deliberately
  // ignore in-flight file counts here because library sizes can vary
  // wildly (3 files vs 80k files) — a smooth file-weighted bar would
  // mislead more than it informs.
  const progressPct =
    progress && progress.libraries_total > 0
      ? Math.round(
          (progress.libraries_done / progress.libraries_total) * 100,
        )
      : null;
  // ``null`` = non-admin caller; hide the toggle entirely so the
  // header doesn't grow a permanently-disabled control. ``undefined``
  // = query in flight; render the disabled affordance so the layout
  // doesn't pop in once the response arrives.
  const showClientTarget = clientTarget !== null;
  return (
    <>
      {showClientTarget ? (
      <div
        role="radiogroup"
        aria-label="Rule client target"
        className="rules-client-target-toggle"
        style={{
          display: "inline-flex",
          alignItems: "center",
          gap: 0,
          border: "1px solid var(--border)",
          borderRadius: 6,
          overflow: "hidden",
          marginRight: 4,
        }}
      >
        {CLIENT_TARGETS.map((opt) => {
          const active = clientTarget === opt.value;
          return (
            <button
              key={opt.value}
              type="button"
              role="radio"
              aria-checked={active}
              aria-label={`Set rule client target to ${opt.label}`}
              title={opt.title}
              onClick={() => onChangeClientTarget(opt.value)}
              disabled={isClientTargetPending || busy}
              style={{
                padding: "4px 10px",
                fontSize: 12,
                background: active ? "var(--accent-soft)" : "transparent",
                color: active ? "var(--accent)" : "var(--muted)",
                border: "none",
                cursor:
                  isClientTargetPending || busy
                    ? "not-allowed"
                    : "pointer",
                fontWeight: active ? 600 : 400,
              }}
            >
              {opt.label}
            </button>
          );
        })}
      </div>
      ) : null}
      <select
        value={selectedLibrary}
        onChange={(e) => onSelectLibrary(e.target.value)}
        className="settings-input"
        aria-label="Library to evaluate"
        disabled={busy}
      >
        <option value="">Pick a library to evaluate…</option>
        {libraries.map((lib) => (
          <option key={lib.id} value={lib.id}>
            {lib.name}
          </option>
        ))}
      </select>
      <Button
        size="sm"
        variant="ghost"
        disabled={!selectedLibrary || busy}
        onClick={onEvaluate}
        title="Re-evaluate every file in the chosen library against all enabled rules"
      >
        <Icon name="refresh" size={12} />
        <span className="ml-1">{isEvaluating ? "Evaluating…" : "Evaluate"}</span>
      </Button>
      <Button
        size="sm"
        variant="ghost"
        disabled={busy || libraries.length === 0}
        onClick={onEvaluateAll}
        title={
          evaluateAllRunning && progress
            ? `Evaluating library ${progress.libraries_done + 1} of ${progress.libraries_total}: ${progress.current_library ?? "…"} (${progress.files_evaluated.toLocaleString()} files so far)`
            : "Re-evaluate every file in every library against all enabled rules"
        }
      >
        <Icon
          name="refresh"
          size={12}
          className={cn(
            (isEvaluatingAll || evaluateAllRunning) && "animate-spin",
          )}
        />
        <span className="ml-1">
          {evaluateAllRunning
            ? progress
              ? `Evaluating ${progress.libraries_done}/${progress.libraries_total}${progressPct !== null ? ` · ${progressPct}%` : ""}`
              : "Evaluating all…"
            : isEvaluatingAll
              ? "Evaluating all…"
              : "Evaluate all libraries"}
        </span>
      </Button>
      <Button
        size="sm"
        variant="ghost"
        disabled={busy}
        onClick={onRerunRecommendations}
        title="Re-run the playback analyzer to refresh rule recommendations"
      >
        <Icon
          name="refresh"
          size={12}
          className={cn(isRerunningRecommendations && "animate-spin")}
        />
        <span className="ml-1">
          {isRerunningRecommendations
            ? "Analyzing…"
            : "Re-run recommendations"}
        </span>
      </Button>
    </>
  );
}
