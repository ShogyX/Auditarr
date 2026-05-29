/**
 * Stage 19 — Rule suggestions banner.
 *
 * Compact horizontal banner that surfaces up to three pending rule
 * suggestions at the top of the Rules page. Matches the new design's
 * "Rule suggestions from this week's playback" treatment: a yellow-
 * accented headline, a short blurb, and one card per draft rule
 * with Apply / Review / Dismiss buttons.
 *
 * The full suggestion review experience still lives in the Rules
 * page's Suggestions tab (SuggestionsCard + SuggestionReviewModal);
 * this banner is the top-of-page nudge so operators don't miss them.
 */

import { useMemo } from "react";

import { Icon } from "@/components/ui/Icon";
import { Pill } from "@/components/ui/Pill";
import { toast } from "@/lib/toast";
import {
  useDeploySuggestion,
  useDismissSuggestion,
  type RuleSuggestion,
} from "@/hooks/useRules";
import { SuggestionSourceBadge } from "./suggestionDisplay";

export interface RuleSuggestionsBannerProps {
  suggestions: RuleSuggestion[] | undefined;
  /** Open the dedicated Suggestions tab + review modal. */
  onReview: (s: RuleSuggestion) => void;
  /** Hide the banner entirely (e.g. the operator dismissed the whole tray). */
  onDismissAll?: () => void;
}

export function RuleSuggestionsBanner({
  suggestions,
  onReview,
  onDismissAll,
}: RuleSuggestionsBannerProps) {
  const deploy = useDeploySuggestion();
  const dismiss = useDismissSuggestion();

  const top3 = useMemo(
    () =>
      (suggestions ?? [])
        .filter((s) => s.status === "pending")
        .slice(0, 3),
    [suggestions],
  );

  if (top3.length === 0) return null;

  function severityFor(s: RuleSuggestion): string {
    // Each suggestion's actions array carries an optional
    // set_severity action; surface its severity as the banner's
    // pill. The Action union has ``severity`` flat at the top
    // (``{type:"set_severity", severity:"warn"}``), not nested
    // under ``params``. Fallback: "info".
    for (const a of s.definition?.actions ?? []) {
      if (
        a &&
        typeof a === "object" &&
        (a as { type?: string }).type === "set_severity"
      ) {
        const sev = (a as { severity?: string }).severity;
        if (typeof sev === "string" && sev.length > 0) return sev;
      }
    }
    return "info";
  }

  return (
    <div
      className="card"
      style={{
        borderColor: "color-mix(in oklch, var(--sev-warn) 35%, var(--border))",
        background:
          "color-mix(in oklch, var(--sev-warn) 6%, var(--surface))",
      }}
    >
      <div
        className="card-h"
        style={{
          borderBottomColor:
            "color-mix(in oklch, var(--sev-warn) 25%, var(--border))",
        }}
      >
        <span className="ttl" style={{ display: "flex", alignItems: "center", gap: 8 }}>
          <Icon name="bolt" size={14} className="text-sev-warn" />
          Rule suggestions from this week's playback
        </span>
        <span className="sub">
          {top3.length} draft {top3.length === 1 ? "rule" : "rules"} ·
          auto-generated nightly
          {onDismissAll ? (
            <>
              {" · "}
              <button
                type="button"
                onClick={onDismissAll}
                className="underline hover:text-text"
              >
                Dismiss all
              </button>
            </>
          ) : null}
        </span>
      </div>
      <div
        className="card-b"
        style={{
          display: "grid",
          gridTemplateColumns: `repeat(${Math.min(top3.length, 3)}, minmax(0, 1fr))`,
          gap: 12,
          padding: 14,
        }}
      >
        {top3.map((s) => {
          const sev = severityFor(s);
          return (
            <div
              key={s.id}
              className="card"
              style={{ background: "var(--surface)" }}
            >
              <div
                style={{
                  display: "flex",
                  alignItems: "baseline",
                  justifyContent: "space-between",
                  gap: 8,
                  padding: "10px 12px 6px",
                }}
              >
                <span
                  className="truncate"
                  style={{ fontSize: 13.5, fontWeight: 500 }}
                  title={s.name}
                >
                  {s.name}
                </span>
                <span
                  style={{
                    display: "flex",
                    alignItems: "center",
                    gap: 4,
                    flexShrink: 0,
                  }}
                >
                  <SuggestionSourceBadge suggestion={s} />
                  <Pill sev={sev}>{sev}</Pill>
                </span>
              </div>
              <div
                style={{
                  padding: "0 12px 8px",
                  fontSize: 11.5,
                  color: "var(--muted)",
                }}
              >
                {s.files_affected} file
                {s.files_affected === 1 ? "" : "s"} match
                {s.confidence > 0 ? ` · ${Math.round(s.confidence * 100)}% confidence` : ""}
              </div>
              <div
                style={{
                  display: "flex",
                  alignItems: "center",
                  gap: 4,
                  padding: "8px 10px",
                  borderTop: "1px solid var(--border)",
                  background: "var(--surface-2)",
                }}
              >
                <button
                  type="button"
                  className="btn btn-primary btn-sm"
                  disabled={deploy.isPending}
                  onClick={() =>
                    deploy.mutate(
                      { id: s.id, patch: {} },
                      {
                        onSuccess: () =>
                          toast(`Created rule "${s.name}"`, "ok"),
                        onError: (err) =>
                          toast(
                            `Apply failed: ${(err as Error).message}`,
                            "error",
                          ),
                      },
                    )
                  }
                >
                  Apply
                </button>
                <button
                  type="button"
                  className="btn btn-ghost btn-sm"
                  onClick={() => onReview(s)}
                >
                  Review
                </button>
                <button
                  type="button"
                  className="btn btn-ghost btn-sm"
                  disabled={dismiss.isPending}
                  onClick={() =>
                    dismiss.mutate(
                      { id: s.id },
                      {
                        onSuccess: () =>
                          toast(`Dismissed "${s.name}"`, "ok"),
                      },
                    )
                  }
                  style={{ marginLeft: "auto" }}
                  title="Dismiss this suggestion"
                >
                  Dismiss
                </button>
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}
