/**
 * Stage 6 — Configured integrations card.
 *
 * Extracted from the inline ``ConfiguredCard`` in
 * ``IntegrationsPage``. Standard 4-way state branch (loading /
 * error / empty / data); each row is an ``IntegrationRow`` with its
 * own expandable discovery panel.
 */

import {
  EmptyState,
  ErrorState,
  LoadingState,
} from "@/components/ui/States";
import { type useIntegrations, type Integration } from "@/hooks/useIntegrations";

import {
  IntegrationConnectTile,
  IntegrationGridTile,
} from "./IntegrationGridTile";

export interface ConfiguredIntegrationsCardProps {
  integrations: ReturnType<typeof useIntegrations>;
  onCheck: (id: string) => void;
  /** Stage 9 audit fix (Issue 13): open the edit dialog for this row. */
  onEdit: (i: Integration) => void;
  onToggle: (i: Integration) => void;
  onDelete: (i: Integration) => void;
  /** Stage 20 — operator clicked the "Connect a new service" tile.
   *  Wired up by the IntegrationsPage so the connector directory
   *  popover opens. Optional so existing call-sites (tests) still
   *  type-check without supplying it. */
  onConnectNew?: () => void;
}

export function ConfiguredIntegrationsCard({
  integrations,
  onCheck,
  onEdit,
  onToggle,
  onDelete,
  onConnectNew,
}: ConfiguredIntegrationsCardProps) {
  if (integrations.isLoading) {
    return (
      <div className="card">
        <div className="card-b">
          <LoadingState label="Loading…" />
        </div>
      </div>
    );
  }
  if (integrations.isError) {
    return (
      <div className="card">
        <div className="card-b">
          <ErrorState
            title="Failed to load integrations"
            description={(integrations.error as Error)?.message}
          />
        </div>
      </div>
    );
  }
  if (!integrations.data || integrations.data.length === 0) {
    return (
      <div className="card">
        <div className="card-b">
          <EmptyState
            icon="integrations"
            title="No integrations configured"
            description="Click 'Add integration' above to get started."
          />
        </div>
      </div>
    );
  }

  return (
    <div
      style={{
        display: "grid",
        gridTemplateColumns: "repeat(auto-fill, minmax(360px, 1fr))",
        gap: 16,
      }}
    >
      {integrations.data.map((i) => (
        <IntegrationGridTile
          key={i.id}
          integration={i}
          onCheck={() => onCheck(i.id)}
          onEdit={() => onEdit(i)}
          onToggle={() => onToggle(i)}
          onDelete={() => onDelete(i)}
        />
      ))}
      {onConnectNew ? (
        <IntegrationConnectTile onClick={onConnectNew} />
      ) : null}
    </div>
  );
}
