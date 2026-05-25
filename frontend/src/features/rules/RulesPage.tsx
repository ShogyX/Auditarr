/**
 * Stage 4 — Rules page (slim orchestrator).
 *
 * State, derivations, and row-action handlers live in
 * ``useRulesPageState``. Sub-components live next to this file. The
 * page itself composes:
 *
 *   - ``PageHeader``        — title / subtitle / evaluate bar / New rule
 *   - ``RulesEvaluateBar``  — library picker + Evaluate button
 *   - ``RulesTabBar``       — Custom / Built-in / Suggestions / Automation
 *   - ``RulesToolbar``      — search + Import / Export (Custom tab only)
 *   - ``RulesTable``        — table + row rendering (both tabs)
 *   - ``SuggestionsCard``   — re-used from features/dashboard
 *   - ``AutomationTabContent`` — re-used from features/automation
 *   - ``ImportRulesDialog`` — bundle import
 *   - ``SuggestionReviewModal`` — re-used from features/dashboard
 *
 * Stage 10 audit fix (Issue 15): Automation merged in as a tab.
 * The previous standalone /automation route now redirects to
 * /rules?tab=automation. Tab state is URL-driven via
 * ``useRulesPageState`` so the redirect lands on the right tab.
 *
 * Pre-Stage-4:  720 LOC
 * Post-Stage-4: ~135 LOC (this file)
 */

import { useNavigate } from "react-router-dom";

import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { Icon } from "@/components/ui/Icon";
import { fmtNum } from "@/lib/format";
import { AutomationTabContent } from "@/features/automation/AutomationTabContent";
import { SuggestionReviewModal } from "@/features/dashboard/SuggestionReviewModal";
import { useHelpKey } from "@/hooks/useHelpKey";
import { useRuleTemplates } from "@/hooks/useRules";

import { ImportRulesDialog } from "./ImportRulesDialog";
import { RuleSuggestionsBanner } from "./RuleSuggestionsBanner";
import { RuleTemplatesTab } from "./RuleTemplatesTab";
import { RulesEvaluateBar } from "./RulesEvaluateBar";
import { RulesTabBar } from "./RulesTabBar";
import { RulesTable } from "./RulesTable";
import { RulesToolbar } from "./RulesToolbar";
import { SuggestionsGrid } from "./SuggestionsGrid";
import { useRulesPageState } from "./useRulesPageState";

export function RulesPage() {
  useHelpKey("rules.conditions");
  const navigate = useNavigate();
  const s = useRulesPageState();

  // v1.9 Stage 4.4 — surfaces the template count on the tab.
  // Kept out of useRulesPageState because the count is the only
  // thing the page-level component needs from templates, and
  // hoisting the whole query into that hook would couple it to a
  // feature that doesn't otherwise belong there.
  const templates = useRuleTemplates();

  // Stage 2: header actions split by tab.
  //   - non-automation tabs → RulesEvaluateBar + "New rule"
  //   - automation tab      → "New schedule"
  // Previously the entire header CTA block was suppressed on the
  // Automation tab, which left operators bouncing into the body to
  // find the New-schedule affordance and made the page look
  // half-empty. The body still renders its own "New schedule"
  // button when AutomationTabContent is used standalone via the
  // legacy /automation page; on the merged Rules surface we pass
  // ``hideInlineNewScheduleButton`` so the header copy is the only
  // one rendered.
  const isAutomationTab = s.tab === "automation";

  const totalRules = (s.customRules.length ?? 0) + (s.builtinRules.data?.length ?? 0);

  return (
    <div className="page page-wide" style={{ paddingBottom: 24 }}>
      <div
        style={{
          display: "flex",
          alignItems: "end",
          justifyContent: "space-between",
          marginBottom: 16,
          gap: 16,
          flexWrap: "wrap",
        }}
      >
        <div>
          <h1
            style={{
              margin: 0,
              fontSize: 26,
              fontWeight: 600,
              letterSpacing: "-0.02em",
              color: "var(--text)",
            }}
          >
            Rules
          </h1>
          <div
            className="mute"
            style={{ marginTop: 6, fontSize: 14, color: "var(--text-2)" }}
          >
            {fmtNum(totalRules)} rule{totalRules === 1 ? "" : "s"} ·{" "}
            {fmtNum(s.pendingSuggestionsCount ?? 0)} suggestion
            {(s.pendingSuggestionsCount ?? 0) === 1 ? "" : "s"}
          </div>
        </div>
        <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
          {isAutomationTab ? (
            <Button
              size="sm"
              variant="primary"
              onClick={() => s.setCreatingSchedule(true)}
              disabled={s.jobKindsLoading}
            >
              <Icon name="plus" size={12} />
              <span className="ml-1">New schedule</span>
            </Button>
          ) : (
            <>
              <RulesEvaluateBar
                libraries={s.libraries.data ?? []}
                selectedLibrary={s.selectedLibrary}
                onSelectLibrary={s.setSelectedLibrary}
                onEvaluate={() => s.evaluate.mutate(s.selectedLibrary)}
                isEvaluating={s.evaluate.isPending}
                onEvaluateAll={() => s.evaluateAll.mutate()}
                isEvaluatingAll={s.evaluateAll.isPending}
                onRerunRecommendations={s.onRerunRecommendations}
                isRerunningRecommendations={s.runAnalyzer.isPending}
              />
              <Button
                size="sm"
                variant="primary"
                onClick={() => navigate("/rules/new")}
              >
                <Icon name="plus" size={12} />
                <span className="ml-1">New rule</span>
              </Button>
            </>
          )}
        </div>
      </div>

      <div className="rules-page rules-page-wide" style={{ display: "flex", flexDirection: "column", gap: 16 }}>
        {/* Stage 19 — surface the top 3 pending suggestions as a
            top-of-page banner so operators don't have to drill into
            the Suggestions tab to discover them. The full review
            workflow still lives inside the tab. */}
        {s.tab !== "automation" ? (
          <RuleSuggestionsBanner
            suggestions={s.suggestions.data}
            onReview={(sug) => {
              s.setTab("suggestions");
              s.setReviewing(sug);
            }}
          />
        ) : null}

        {s.evaluate.data && s.tab !== "automation" ? (
          <Card>
            <div className="px-4 py-3 text-[13px]">
              Re-evaluated {s.evaluate.data.files_evaluated} file(s) in the
              selected library.
            </div>
          </Card>
        ) : null}

        {s.evaluateAll.data && s.tab !== "automation" ? (
          <Card>
            <div className="px-4 py-3 text-[13px]">
              Re-evaluated {s.evaluateAll.data.files_evaluated} file(s) across{" "}
              {s.evaluateAll.data.libraries_evaluated} librar
              {s.evaluateAll.data.libraries_evaluated === 1 ? "y" : "ies"}.
            </div>
          </Card>
        ) : null}

        <Card>
          {/* Tab strip + toolbar. The tabs use the same segmented vocab
              as the scope bar so the look is consistent across pages. */}
          <div className="rules-toolbar">
            <RulesTabBar
              tab={s.tab}
              onTab={s.setTab}
              customCount={s.customRules.length}
              builtinCount={s.builtinRules.data?.length ?? 0}
              templatesCount={templates.data?.length ?? 0}
              suggestionsCount={s.pendingSuggestionsCount}
            />

            {s.tab === "custom" ? (
              <RulesToolbar
                search={s.search}
                onSearch={s.setSearch}
                onImport={() => s.setImporting(true)}
                ruleCount={s.rules.data?.length ?? 0}
              />
            ) : null}
          </div>

          {s.tab === "custom" ? (
            <RulesTable
              variant="custom"
              query={s.rules}
              visibleRules={s.visibleRules}
              variantTotalCount={s.customRules.length}
              onEdit={(r) => navigate(`/rules/${r.id}/edit`)}
              onToggle={s.onToggle}
              onDuplicate={s.onDuplicate}
              onDelete={s.onDelete}
            />
          ) : null}

          {s.tab === "builtin" ? (
            <RulesTable
              variant="builtin"
              query={s.builtinRules}
              // Stage 30: built-in rows now navigate to the routed
              // editor in read-only mode. The editor's banner +
              // disabled inputs make the read-only status visible;
              // Duplicate is the primary CTA there.
              visibleRules={s.builtinRules.data ?? []}
              variantTotalCount={s.builtinRules.data?.length ?? 0}
              onEdit={(r) => navigate(`/rules/${r.id}/edit`)}
              onToggle={s.onToggle}
              onDuplicate={s.onDuplicate}
            />
          ) : null}

          {/* v1.9 Stage 4.4 — Templates tab: shipped rule bodies
              the operator can clone into editable operator-owned
              Rule rows. The component handles its own loading /
              error / empty states. */}
          {s.tab === "templates" ? <RuleTemplatesTab /> : null}

          {s.tab === "suggestions" ? (
            <SuggestionsGrid onReview={(sug) => s.setReviewing(sug)} />
          ) : null}

          {/* Stage 10 audit fix (Issue 15): Automation tab body.
              Reuses the same component the standalone /automation
              route renders, so the two surfaces stay in sync.
              Stage 2: controlled-mode — the header's "New schedule"
              button drives the dialog via URL state, and the body's
              inline button is suppressed so there's only one CTA. */}
          {isAutomationTab ? (
            <div className="p-4">
              <AutomationTabContent
                creating={s.creatingSchedule}
                onCreatingChange={s.setCreatingSchedule}
                hideInlineNewScheduleButton
              />
            </div>
          ) : null}
        </Card>
      </div>

      {/* Stage 30: the RuleDialog modal is gone. Rules edit / create
          lives at /rules/new and /rules/:ruleId/edit. */}
      {s.importing ? (
        <ImportRulesDialog onClose={() => s.setImporting(false)} />
      ) : null}
      {s.reviewing ? (
        <SuggestionReviewModal
          suggestion={s.reviewing}
          onClose={() => s.setReviewing(null)}
        />
      ) : null}
    </div>
  );
}
