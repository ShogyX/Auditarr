/**
 * Stage 36 — Card-based grid for the Rules → Suggestions tab.
 *
 * The dashboard variant in ``features/dashboard/SuggestionsCard``
 * is a compact list-of-rows tuned for the dashboard's vertical
 * slot. The Rules page's Suggestions tab has the whole page width
 * to play with, so per the design (3 cards across — see the
 * Rules.png reference) we render a responsive card grid instead.
 *
 * Each card surfaces:
 *   - heuristic pill + AI badge
 *   - title (the rule name the analyzer wants to deploy)
 *   - reason / rationale text from ``suggestion.rationale``
 *   - 3 stats: Files affected · Est. runtime · Confidence
 *   - Action row: Deploy · Review → · Dismiss
 *
 * Actions delegate to the same hooks as the dashboard variant.
 */

import { Card } from "@/components/ui/Card";
import { Button } from "@/components/ui/Button";
import { useConfirm } from "@/components/ui/ConfirmDialog";
import { Icon } from "@/components/ui/Icon";
import { Pill } from "@/components/ui/Pill";
import {
  EmptyState,
  ErrorState,
  LoadingState,
} from "@/components/ui/States";
import {
  useDeploySuggestion,
  useDismissSuggestion,
  useRunAnalyzer,
  useRuleSuggestions,
  type RuleSuggestion,
} from "@/hooks/useRules";
import { cn } from "@/lib/cn";
import { fmtNum } from "@/lib/format";
import { toast } from "@/lib/toast";

const HEURISTIC_LABEL: Record<string, string> = {
  high_transcode_codec: "Transcode codec",
  bitrate_ceiling: "Bitrate ceiling",
  container_compat: "Container compat",
  resolution_mismatch: "Resolution",
  failed_playback: "Failed playback",
};

export interface SuggestionsGridProps {
  onReview: (s: RuleSuggestion) => void;
}

export function SuggestionsGrid({ onReview }: SuggestionsGridProps) {
  const suggestions = useRuleSuggestions();
  const runAnalyzer = useRunAnalyzer();

  return (
    <div className="p-4 flex flex-col gap-4">
      {/* Stage 36 — priority explainer banner. Spec mandates
          that the suggestions surface communicates that rule
          priority is the triage/filter mechanic so later, more
          targeted rules can leverage tags from earlier ones. */}
      <PriorityExplainer />

      <div
        style={{
          display: "flex",
          alignItems: "baseline",
          justifyContent: "space-between",
          gap: 8,
          flexWrap: "wrap",
        }}
      >
        <div>
          <h3
            style={{
              margin: 0,
              fontSize: 16,
              fontWeight: 600,
              letterSpacing: "-0.01em",
            }}
          >
            Rule suggestions from playback
          </h3>
          <div style={{ fontSize: 13, color: "var(--muted)", marginTop: 4 }}>
            {suggestions.data && suggestions.data.length > 0
              ? `${fmtNum(suggestions.data.length)} pending — Deploy to add as a rule, Review to tweak first, Dismiss to ignore for 30 days.`
              : "Data-driven recommendations from Plex/Jellyfin playback. Re-run the analyzer to refresh."}
          </div>
        </div>
        <Button
          size="sm"
          variant="ghost"
          onClick={() => runAnalyzer.mutate()}
          disabled={runAnalyzer.isPending}
          title="Re-run the analyzer now"
        >
          <Icon
            name="refresh"
            size={12}
            className={cn(runAnalyzer.isPending && "animate-spin")}
          />
          <span className="ml-1">
            {runAnalyzer.isPending ? "Analyzing…" : "Run analyzer"}
          </span>
        </Button>
      </div>

      {suggestions.isLoading ? (
        <Card>
          <div className="px-4 py-8">
            <LoadingState label="Loading suggestions…" />
          </div>
        </Card>
      ) : suggestions.isError ? (
        <Card>
          <div className="px-4 py-8">
            <ErrorState
              title="Couldn't load suggestions"
              description={(suggestions.error as Error)?.message}
            />
          </div>
        </Card>
      ) : !suggestions.data || suggestions.data.length === 0 ? (
        <Card>
          <div className="px-4 py-8">
            <EmptyState
              icon="rules"
              title="No suggestions yet"
              description="Run the analyzer once Plex/Jellyfin playback has accumulated. Suggestions are derived from your operators' actual playback patterns."
            />
          </div>
        </Card>
      ) : (
        <div
          className="suggestions-grid"
          style={{
            display: "grid",
            gridTemplateColumns: "repeat(auto-fill, minmax(340px, 1fr))",
            gap: 14,
          }}
        >
          {suggestions.data.map((s) => (
            <SuggestionCard
              key={s.id}
              suggestion={s}
              onReview={() => onReview(s)}
            />
          ))}
        </div>
      )}
    </div>
  );
}

function PriorityExplainer() {
  return (
    <div
      style={{
        display: "flex",
        alignItems: "flex-start",
        gap: 12,
        padding: "12px 14px",
        borderRadius: 8,
        border: "1px solid var(--border)",
        background: "var(--surface-sunk)",
      }}
    >
      <div
        aria-hidden
        style={{
          width: 28,
          height: 28,
          borderRadius: 6,
          background: "var(--accent)",
          color: "var(--accent-fg)",
          display: "grid",
          placeItems: "center",
          flexShrink: 0,
        }}
      >
        <Icon name="info" size={14} />
      </div>
      <div style={{ minWidth: 0 }}>
        <div style={{ fontSize: 14, fontWeight: 600, marginBottom: 4 }}>
          How rule priority works
        </div>
        <div
          style={{ fontSize: 13, color: "var(--text-2)", lineHeight: 1.55 }}
        >
          Priority decides the order rules evaluate in. Use low-priority rules
          to triage and tag broadly — e.g. "anything &gt; 25 Mbps" gets a{" "}
          <code style={{ fontFamily: "var(--font-mono)", fontSize: 12 }}>
            tag: heavy-bitrate
          </code>{" "}
          mark. Then higher-priority, more targeted rules can use{" "}
          <code style={{ fontFamily: "var(--font-mono)", fontSize: 12 }}>
            tag:
          </code>{" "}
          filters to act only on the buckets earlier rules already sorted —
          re-encoding heavy-bitrate movies on a different profile than
          heavy-bitrate TV, for instance. Lower numbers run first; rules sharing
          a priority evaluate in insertion order.
        </div>
      </div>
    </div>
  );
}

function SuggestionCard({
  suggestion,
  onReview,
}: {
  suggestion: RuleSuggestion;
  onReview: () => void;
}) {
  const confirm = useConfirm();
  const deploy = useDeploySuggestion();
  const dismiss = useDismissSuggestion();
  const isPending = deploy.isPending || dismiss.isPending;

  const confidencePct = Math.round(suggestion.confidence * 100);
  const confidenceColor =
    confidencePct >= 80
      ? "var(--sev-ok)"
      : confidencePct >= 50
        ? "var(--sev-info)"
        : "var(--muted-2)";

  const isAI = suggestion.heuristic.startsWith("ai_");
  const heuristicLabel =
    HEURISTIC_LABEL[suggestion.heuristic] ?? suggestion.heuristic;

  return (
    <Card>
      <div
        style={{
          padding: "14px 16px 12px",
          display: "flex",
          flexDirection: "column",
          gap: 8,
        }}
      >
        <div
          style={{
            display: "flex",
            alignItems: "center",
            gap: 6,
            flexWrap: "wrap",
          }}
        >
          <Pill className="text-[11px]">{heuristicLabel}</Pill>
          {isAI ? (
            <Pill sev="info" className="text-[11px]">
              AI
            </Pill>
          ) : null}
          <span
            style={{
              fontFamily: "var(--font-mono)",
              fontSize: 11.5,
              marginLeft: "auto",
              color: confidenceColor,
            }}
          >
            {confidencePct}% confidence
          </span>
        </div>
        <button
          type="button"
          onClick={onReview}
          className="text-left"
          style={{
            background: "transparent",
            border: 0,
            padding: 0,
            cursor: "pointer",
            fontSize: 15,
            fontWeight: 600,
            color: "var(--text)",
          }}
          title="Review this suggestion"
        >
          {suggestion.name}
        </button>
        {(() => {
          const desc = describeSuggestion(suggestion);
          if (!desc) return null;
          return (
            <div
              style={{
                fontSize: 13,
                color: "var(--text-2)",
                lineHeight: 1.5,
                display: "-webkit-box",
                WebkitLineClamp: 3,
                WebkitBoxOrient: "vertical",
                overflow: "hidden",
              }}
              title={desc}
            >
              {desc}
            </div>
          );
        })()}
        <div
          style={{
            display: "flex",
            alignItems: "center",
            gap: 14,
            fontSize: 12,
            color: "var(--muted)",
            paddingTop: 4,
          }}
        >
          <span>
            <span style={{ color: "var(--muted-2)" }}>Files</span>{" "}
            <span
              style={{
                fontFamily: "var(--font-mono)",
                color: "var(--text)",
              }}
            >
              {fmtNum(suggestion.files_affected)}
            </span>
          </span>
          {suggestion.est_runtime_s != null ? (
            <span>
              <span style={{ color: "var(--muted-2)" }}>Runtime</span>{" "}
              <span
                style={{
                  fontFamily: "var(--font-mono)",
                  color: "var(--text)",
                }}
              >
                {fmtRuntime(suggestion.est_runtime_s)}
              </span>
            </span>
          ) : null}
        </div>
      </div>
      <div
        style={{
          display: "flex",
          alignItems: "center",
          gap: 6,
          padding: "10px 14px",
          borderTop: "1px solid var(--border)",
          background: "var(--surface-2)",
        }}
      >
        <Button
          size="sm"
          variant="primary"
          disabled={isPending}
          onClick={() =>
            deploy.mutate(
              { id: suggestion.id, patch: {} },
              {
                onSuccess: () =>
                  toast(`Deployed rule "${suggestion.name}"`, "ok"),
                onError: (err) =>
                  toast(
                    `Deploy failed: ${(err as Error).message}`,
                    "error",
                    5000,
                  ),
              },
            )
          }
          title="Deploy this suggestion as a rule, verbatim"
        >
          <Icon name="check" size={12} />
          <span className="ml-1">Apply</span>
        </Button>
        <Button
          size="sm"
          variant="ghost"
          onClick={onReview}
          title="Review and tweak before deploying"
        >
          Review
        </Button>
        <Button
          size="sm"
          variant="ghost"
          disabled={isPending}
          onClick={async () => {
            if (
              await confirm({
                title: `Dismiss "${suggestion.name}"? Auditarr won't suggest this pattern again for 30 days.`,
                confirmLabel: "Dismiss",
                destructive: false,
              })
            ) {
              dismiss.mutate(
                { id: suggestion.id },
                {
                  onSuccess: () =>
                    toast(`Dismissed "${suggestion.name}"`, "ok"),
                  onError: (err) =>
                    toast(
                      `Dismiss failed: ${(err as Error).message}`,
                      "error",
                      5000,
                    ),
                },
              );
            }
          }}
          title="Dismiss (sticky for 30 days)"
        >
          Dismiss
        </Button>
        <span
          style={{
            marginLeft: "auto",
            fontSize: 11.5,
            color: "var(--muted-2)",
          }}
        >
          {fmtNum(suggestion.files_affected)} files match
        </span>
      </div>
    </Card>
  );
}

/** Build a short human-readable rationale from a suggestion's
 *  heuristic + evidence payload. The backend doesn't emit a
 *  prose rationale field; we derive one so the card body has
 *  something concrete to read instead of just stats. */
function describeSuggestion(s: RuleSuggestion): string | null {
  const ev = s.evidence ?? {};
  switch (s.heuristic) {
    case "high_transcode_codec": {
      const codec = (ev.source_codec as string) ?? "this codec";
      const count = (ev.transcode_count as number) ?? s.files_affected;
      return `Detected ${fmtNum(count)} transcodes from ${codec}. Re-encoding the source would let your clients direct-play.`;
    }
    case "bitrate_ceiling": {
      const cap = (ev.bitrate_threshold_kbps as number) ?? null;
      return cap
        ? `Files above ${(cap / 1000).toFixed(1)} Mbps repeatedly trip the network ceiling — capping their bitrate reduces transcode load.`
        : "Files above a high bitrate ceiling repeatedly trip the network — capping helps.";
    }
    case "container_compat": {
      const fmt = (ev.container as string) ?? "an unsupported container";
      return `Clients can't direct-play ${fmt}. Suggest remuxing into a friendlier container so transcoding isn't needed.`;
    }
    case "resolution_mismatch": {
      return "Source resolution outpaces what clients can decode locally — downscaling cuts transcodes.";
    }
    case "failed_playback": {
      const count = (ev.failure_count as number) ?? s.files_affected;
      return `${fmtNum(count)} playback failures in window — re-encoding usually fixes the underlying decode issue.`;
    }
    default: {
      if (s.heuristic.startsWith("ai_")) {
        return "An LLM analyzed your playback log and proposed this rule. Review the definition before deploying.";
      }
      return null;
    }
  }
}

function fmtRuntime(seconds: number): string {
  if (seconds < 60) return `${seconds}s`;
  const mins = Math.round(seconds / 60);
  if (mins < 60) return `${mins}m`;
  const hours = Math.floor(mins / 60);
  const rem = mins % 60;
  return rem === 0 ? `${hours}h` : `${hours}h ${rem}m`;
}
