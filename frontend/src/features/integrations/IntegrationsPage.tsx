/**
 * Stage 6 — Integrations page (slim orchestrator).
 *
 * Composes:
 *   - ``PageHeader``                      — title / subtitle
 *   - ``ConnectorDirectoryCard``          — pick a kind to add
 *   - ``ConfiguredIntegrationsCard``      — existing integrations
 *   - ``IntegrationConnectDialog``        — create (Stage 1 Modal)
 *
 * Stage 9 audit fix (Issue 13): the connect dialog now also serves
 * the edit flow. We keep two transient pieces of state:
 *   - ``connectingKind``    — set when the operator picked a new
 *                              connector kind from the directory
 *   - ``editingIntegration`` — set when the operator clicked Edit
 *                              on a configured row
 * Exactly one is set at a time; the dialog binds to whichever is
 * non-null. For the edit path, we resolve the matching IntegrationKind
 * from the kinds list so the dialog can re-use the schema-driven
 * inputs without re-querying.
 *
 * Pre-Stage-6:  556 LOC
 * Post-Stage-6: ~65 LOC (this file)
 */

import { useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";

import { PageHeader } from "@/components/shell/PageHeader";
import { Icon } from "@/components/ui/Icon";
import { useHelpKey } from "@/hooks/useHelpKey";
import { fmtAgo, fmtNum } from "@/lib/format";
import {
  useDeleteIntegration,
  useIntegrationKinds,
  useIntegrations,
  useTriggerHealthcheck,
  useUpdateIntegration,
  type Integration,
  type IntegrationKind,
} from "@/hooks/useIntegrations";

import { cn } from "@/lib/cn";

import { ConfiguredIntegrationsCard } from "./ConfiguredIntegrationsCard";
import { ConnectorDirectoryPopover } from "./ConnectorDirectoryPopover";
import { IntegrationConnectDialog } from "./IntegrationConnectDialog";
import { VirusTotalCard } from "./VirusTotalCard";
// v1.9 Stage 2.1 — path-mappings editor moved here from
// Settings → Integrations. The Settings tab is gone; this is now
// the canonical home for the surface (and the page is the natural
// place: path mappings exist BECAUSE integrations exist).
import { PathMappingsPanel } from "@/features/settings/PathMappingsPanel";

type HealthFilter = "all" | "ok" | "degraded" | "error";
const HEALTH_FILTERS: { key: HealthFilter; label: string }[] = [
  { key: "all", label: "All" },
  { key: "ok", label: "Healthy" },
  { key: "degraded", label: "Degraded" },
  { key: "error", label: "Error" },
];

export function IntegrationsPage() {
  useHelpKey("integrations.overview");

  const allIntegrations = useIntegrations();
  const kinds = useIntegrationKinds();
  const remove = useDeleteIntegration();
  const update = useUpdateIntegration();
  const healthcheck = useTriggerHealthcheck();
  const [connectingKind, setConnectingKind] = useState<IntegrationKind | null>(
    null,
  );
  const [editingIntegration, setEditingIntegration] =
    useState<Integration | null>(null);

  /* v1.9 UI/UX Sprint 3 (4c): URL-driven health filter. Picking a
     chip pushes ``?health=degraded`` so links from the dashboard
     can pre-filter the page (e.g. an "Integration health" tile
     drilling into degraded-only). The integrations query stays
     un-filtered (we still want counts for "All"); we filter the
     data client-side. */
  const [params, setParams] = useSearchParams();
  const healthParam = (params.get("health") as HealthFilter | null) ?? "all";
  const activeHealth: HealthFilter = HEALTH_FILTERS.some(
    (f) => f.key === healthParam,
  )
    ? healthParam
    : "all";

  const setActiveHealth = (next: HealthFilter) => {
    const sp = new URLSearchParams(params);
    if (next === "all") sp.delete("health");
    else sp.set("health", next);
    setParams(sp, { replace: false });
  };

  const filteredIntegrations = useMemo(() => {
    if (!allIntegrations.data) return allIntegrations;
    if (activeHealth === "all") return allIntegrations;
    const rows = allIntegrations.data.filter(
      (i) => i.health_status === activeHealth,
    );
    // Return the same query-like shape ConfiguredIntegrationsCard
    // expects but with filtered ``data``.
    return { ...allIntegrations, data: rows };
  }, [allIntegrations, activeHealth]);

  const counts = useMemo(() => {
    const rows = allIntegrations.data ?? [];
    return {
      all: rows.length,
      ok: rows.filter((r) => r.health_status === "ok").length,
      degraded: rows.filter((r) => r.health_status === "degraded").length,
      error: rows.filter((r) => r.health_status === "error").length,
    };
  }, [allIntegrations.data]);

  // Stage 17 — derive the "last event" stat from the most recent
  // health_checked_at across all integrations. The new design's
  // tile reads e.g. "22s ago"; we render the same relative timestamp.
  const lastEventAt = useMemo(() => {
    const rows = allIntegrations.data ?? [];
    const checked = rows
      .map((r) => r.health_checked_at)
      .filter((s): s is string => Boolean(s))
      .map((s) => new Date(s).getTime())
      .filter((t) => !Number.isNaN(t));
    if (!checked.length) return null;
    return new Date(Math.max(...checked));
  }, [allIntegrations.data]);

  // Resolve the kind metadata for the integration the operator is
  // editing. Returns null if the kinds list hasn't loaded or the
  // integration's kind isn't recognized — in either case we don't
  // render the dialog (the row's Edit button stays inert until the
  // kinds query resolves, which is usually within milliseconds of
  // the page load thanks to React Query caching).
  const editingKind: IntegrationKind | null = editingIntegration
    ? (kinds.data ?? []).find((k) => k.kind === editingIntegration.kind) ?? null
    : null;

  return (
    <>
      <PageHeader
        title="Integrations"
        sub="Connect to Plex, Sonarr, Radarr, and other services"
        helpKey="integrations.overview"
        actions={
          /* v1.9 UI/UX Sprint 2 (4a): the "Available connectors"
             directory Card is gone — kinds list moves into a popover
             triggered from this header button. Frees ~350px of top
             viewport so the operator's CONFIGURED integrations are
             the first content on the page, not the catalog. */
          <ConnectorDirectoryPopover
            kinds={kinds.data ?? []}
            isLoading={kinds.isLoading}
            onPick={setConnectingKind}
          />
        }
      />
      {/* v1.9 Stage 9.5.5 (OP-5) — drop the ``max-w-4xl`` cap
          and rearrange into a 2-column grid on xl.
          v1.9 UI/UX Sprint 2 (4a): the directory card was the first
          child here; it's now in the header (above) as a popover. */}
      <div className="p-6 flex flex-col gap-6 max-w-4xl xl:max-w-none">
        {/* Stage 17 — top-of-page stat tile row matching the new
            design package. Four .pulse-cell tiles share a 1px grid
            gap so they read as one connected strip. */}
        {(allIntegrations.data?.length ?? 0) > 0 ? (
          <div
            className="pulse-strip"
            style={{
              marginBottom: 0,
              gridTemplateColumns: "repeat(4, 1fr)",
            }}
          >
            <div className="pulse-cell">
              <div className="pulse-label">Healthy</div>
              <div className="pulse-value" style={{ color: "var(--sev-ok)" }}>
                {fmtNum(counts.ok)}
              </div>
            </div>
            <div className="pulse-cell">
              <div className="pulse-label">Need attention</div>
              <div
                className="pulse-value"
                style={{ color: counts.degraded + counts.error > 0 ? "var(--sev-warn)" : undefined }}
              >
                {fmtNum(counts.degraded + counts.error)}
              </div>
            </div>
            <div className="pulse-cell">
              <div className="pulse-label">Configured</div>
              <div className="pulse-value">{fmtNum(counts.all)}</div>
            </div>
            <div className="pulse-cell">
              <div className="pulse-label">Last event</div>
              <div className="pulse-value">{fmtAgo(lastEventAt)}</div>
            </div>
          </div>
        ) : null}

        {/* v1.9 UI/UX Sprint 3 (4c): health filter chip row. Hidden
            when there are 0 integrations — chips of zeros are noise. */}
        {(allIntegrations.data?.length ?? 0) > 0 ? (
          <div
            role="tablist"
            aria-label="Integration health filter"
            className="flex items-center gap-2 flex-wrap"
          >
            {HEALTH_FILTERS.map((f) => {
              const active = activeHealth === f.key;
              const count = counts[f.key];
              return (
                <button
                  key={f.key}
                  type="button"
                  role="tab"
                  aria-selected={active}
                  onClick={() => setActiveHealth(f.key)}
                  className={cn(
                    "inline-flex items-center gap-1.5 px-2.5 h-7 rounded-full",
                    "border text-[12px] transition-colors",
                    active
                      ? "bg-[var(--active)] border-border-strong text-text font-medium"
                      : "bg-transparent border-border text-text-2 hover:bg-[var(--hover)]",
                  )}
                >
                  {f.key === "ok" ? (
                    <span className="h-1.5 w-1.5 rounded-full bg-sev-ok" />
                  ) : f.key === "degraded" ? (
                    <span className="h-1.5 w-1.5 rounded-full bg-sev-warn" />
                  ) : f.key === "error" ? (
                    <span className="h-1.5 w-1.5 rounded-full bg-sev-error" />
                  ) : null}
                  <span>{f.label}</span>
                  <span className="font-mono text-[10.5px] text-muted-2">
                    {count}
                  </span>
                </button>
              );
            })}
            {activeHealth !== "all" ? (
              <button
                type="button"
                onClick={() => setActiveHealth("all")}
                className="inline-flex items-center gap-1 px-2 h-7 rounded text-[11.5px] text-muted hover:text-text hover:bg-[var(--hover)] transition-colors"
                aria-label="Clear filter"
              >
                <Icon name="x" size={11} />
                Clear
              </button>
            ) : null}
          </div>
        ) : null}

        <ConfiguredIntegrationsCard
          integrations={filteredIntegrations}
          onCheck={(id) => healthcheck.mutate(id)}
          onEdit={(integration) => setEditingIntegration(integration)}
          onToggle={(integration) =>
            update.mutate({
              id: integration.id,
              patch: { enabled: !integration.enabled },
            })
          }
          onDelete={(integration) => {
            if (confirm(`Delete integration "${integration.name}"?`)) {
              remove.mutate(integration.id);
            }
          }}
          onConnectNew={() => {
            // Open the connector kinds directory popover. The page
            // header already hosts it; click-driving the trigger keeps
            // the picker UX consistent regardless of entry point.
            const trigger = document.querySelector(
              '[aria-label="Add integration"], [aria-label="+ Add integration"], [data-connector-trigger]',
            ) as HTMLElement | null;
            trigger?.click();
          }}
        />

        {/* VirusTotal and Path Mappings are independent panels;
            on xl they sit side-by-side. */}
        <div className="grid grid-cols-1 xl:grid-cols-2 gap-6">
          {/* Stage 10 (v1.7) — VirusTotal quota + queue card. */}
          <VirusTotalCard />

          {/* v1.9 Stage 2.1 — path-mappings editor. Moved from
              Settings → Integrations sub-tab; this is now its only
              home. The panel surfaces every integration's
              ``config.path_mappings`` and the global mapping layer
              in one editor. */}
          <PathMappingsPanel />
        </div>
      </div>

      {connectingKind ? (
        <IntegrationConnectDialog
          kind={connectingKind}
          onClose={() => setConnectingKind(null)}
        />
      ) : null}

      {editingIntegration && editingKind ? (
        <IntegrationConnectDialog
          kind={editingKind}
          integration={editingIntegration}
          onClose={() => setEditingIntegration(null)}
        />
      ) : null}
    </>
  );
}
