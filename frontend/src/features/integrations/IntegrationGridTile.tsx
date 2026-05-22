/**
 * Stage 20 — Integration grid tile.
 *
 * Matches the new design's "Configured integrations" treatment:
 * each integration renders as a card tile inside a responsive
 * 2-to-4 column grid (instead of a vertical accordion row).
 *
 * Tile anatomy:
 *
 *   ┌────────────────────────────────────────────────┐
 *   │  [Pl] Plex                  plex   ok  Active  │
 *   │       https://plex.local:32400                  │
 *   │                                                 │
 *   │  Healthy                                        │
 *   │                                                 │
 *   │  SESSIONS 24H        TRANSCODES 24H             │
 *   │  26                  11                         │
 *   │                                                 │
 *   │  ↻ Sync now                          v1.40.4   │
 *   └────────────────────────────────────────────────┘
 *
 * The bottom row carries the sync icon + version. Edit / Pause /
 * Delete render as small icon buttons aligned right next to Sync
 * now.
 *
 * The "Connect a new service" tile lives at the end of the grid
 * and is its own variant — same card geometry, dashed border,
 * centred ``+`` glyph, three connector kind chips underneath.
 */

import { Icon } from "@/components/ui/Icon";
import { Pill, Tag } from "@/components/ui/Pill";
import type { Integration } from "@/hooks/useIntegrations";

import { HealthPill } from "./HealthPill";

export interface IntegrationGridTileProps {
  integration: Integration;
  onCheck: () => void;
  onEdit: () => void;
  onToggle: () => void;
  onDelete: () => void;
}

/** Per-kind avatar colour + 2-letter glyph. The design uses the
 *  brand-recognisable colour for each integration kind; anything
 *  unrecognised falls back to a muted grey. */
const KIND_TILE: Record<string, { bg: string; fg: string; code: string }> = {
  plex: { bg: "#e5a00d", fg: "#1a1a1a", code: "Pl" },
  jellyfin: { bg: "#00a4dc", fg: "#fff", code: "Je" },
  emby: { bg: "#52b54b", fg: "#fff", code: "Em" },
  sonarr: { bg: "#3a98d8", fg: "#fff", code: "So" },
  radarr: { bg: "#fdcb40", fg: "#1a1a1a", code: "Ra" },
  bazarr: { bg: "#8d56a2", fg: "#fff", code: "Ba" },
  tdarr: { bg: "#a64ce4", fg: "#fff", code: "Td" },
  virustotal: { bg: "#394eff", fg: "#fff", code: "Vi" },
  prowlarr: { bg: "#d63f3f", fg: "#fff", code: "Pr" },
  qbittorrent: { bg: "#2c5fa3", fg: "#fff", code: "qB" },
  webhook: { bg: "#737380", fg: "#fff", code: "Wh" },
  "ai-provider": { bg: "#444866", fg: "#fff", code: "AI" },
};

/** Pull a URL or host out of the integration's config blob. Different
 *  kinds store the endpoint under different keys (``base_url``,
 *  ``url``, ``host``). Returns null if nothing is configured. */
function urlFor(integration: Integration): string | null {
  const cfg = integration.config ?? {};
  const keys = ["base_url", "url", "endpoint", "host", "server"];
  for (const k of keys) {
    const v = cfg[k];
    if (typeof v === "string" && v.length > 0) return v;
  }
  return null;
}

/** Pull a version string from the integration's config, if present.
 *  v1.40.4, v10.9.7 etc surface in the bottom-right corner of the
 *  tile per the design. */
function versionFor(integration: Integration): string | null {
  const cfg = integration.config ?? {};
  const keys = ["version", "server_version", "app_version"];
  for (const k of keys) {
    const v = cfg[k];
    if (typeof v === "string" && v.length > 0) {
      return v.startsWith("v") ? v : `v${v}`;
    }
  }
  return null;
}

export function IntegrationGridTile({
  integration,
  onCheck,
  onEdit,
  onToggle,
  onDelete,
}: IntegrationGridTileProps) {
  const tile =
    KIND_TILE[integration.kind] ??
    { bg: "#3a3a3d", fg: "#fff", code: integration.kind.slice(0, 2).toUpperCase() };
  const url = urlFor(integration);
  const version = versionFor(integration);

  return (
    <div className="card" style={{ display: "flex", flexDirection: "column" }}>
      <div
        style={{
          display: "flex",
          alignItems: "flex-start",
          gap: 12,
          padding: "14px 14px 8px",
        }}
      >
        <div
          aria-hidden
          style={{
            width: 36,
            height: 36,
            borderRadius: 7,
            display: "grid",
            placeItems: "center",
            fontWeight: 700,
            fontSize: 13,
            letterSpacing: "-0.01em",
            background: tile.bg,
            color: tile.fg,
            flexShrink: 0,
          }}
        >
          {tile.code}
        </div>
        <div style={{ minWidth: 0, flex: 1 }}>
          <div
            style={{
              display: "flex",
              alignItems: "center",
              gap: 6,
              flexWrap: "wrap",
            }}
          >
            <span
              className="truncate"
              style={{ fontSize: 14, fontWeight: 500 }}
              title={integration.name}
            >
              {integration.name}
            </span>
            <Tag>{integration.kind}</Tag>
            <HealthPill status={integration.health_status} />
            {integration.enabled ? null : <Pill>Paused</Pill>}
          </div>
          {url ? (
            <div
              className="truncate"
              style={{
                fontFamily: "var(--font-mono)",
                fontSize: 11.5,
                color: "var(--muted)",
                marginTop: 4,
              }}
              title={url}
            >
              {url}
            </div>
          ) : null}
        </div>
      </div>

      <div
        style={{
          padding: "0 14px 14px",
          fontSize: 13,
          color: "var(--text-2)",
          flex: 1,
        }}
      >
        {integration.health_detail ?? (integration.enabled ? "Healthy" : "Paused")}
      </div>

      <div
        style={{
          display: "flex",
          alignItems: "center",
          gap: 6,
          padding: "10px 12px",
          borderTop: "1px solid var(--border)",
          background: "var(--surface-2)",
        }}
      >
        <button
          type="button"
          onClick={onCheck}
          className="btn btn-ghost btn-sm"
          title="Sync now (run healthcheck)"
          aria-label={`Sync ${integration.name}`}
        >
          <Icon name="refresh" size={12} />
          <span>Sync now</span>
        </button>
        <button
          type="button"
          onClick={onEdit}
          className="btn btn-ghost btn-sm"
          title="Edit"
          aria-label={`Edit ${integration.name}`}
        >
          <Icon name="edit" size={12} />
        </button>
        <button
          type="button"
          onClick={onToggle}
          className="btn btn-ghost btn-sm"
          title={integration.enabled ? "Pause" : "Activate"}
          aria-label={
            integration.enabled
              ? `Pause ${integration.name}`
              : `Activate ${integration.name}`
          }
        >
          <Icon name={integration.enabled ? "pause" : "play"} size={12} />
        </button>
        <button
          type="button"
          onClick={onDelete}
          className="btn btn-ghost btn-sm btn-danger"
          title="Delete"
          aria-label={`Delete ${integration.name}`}
        >
          <Icon name="trash" size={12} />
        </button>
        <span
          style={{
            marginLeft: "auto",
            fontFamily: "var(--font-mono)",
            fontSize: 11,
            color: "var(--muted-2)",
          }}
        >
          {version ?? "—"}
        </span>
      </div>
    </div>
  );
}

/** Stage 20 — empty "Connect a new service" tile that lives at the
 *  end of the grid. Same card geometry as the configured tiles but
 *  with a dashed border and a centred ``+`` glyph. */
export function IntegrationConnectTile({
  onClick,
  hintKinds = ["qBittorrent", "Prowlarr", "Custom webhook"],
}: {
  onClick: () => void;
  hintKinds?: string[];
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      className="card"
      style={{
        background: "transparent",
        border: "1px dashed var(--border-strong)",
        cursor: "pointer",
        textAlign: "center",
        padding: "24px 16px",
        display: "flex",
        flexDirection: "column",
        alignItems: "center",
        justifyContent: "center",
        gap: 8,
        color: "var(--muted)",
        minHeight: 188,
      }}
      aria-label="Connect a new service"
    >
      <span
        aria-hidden
        style={{
          width: 36,
          height: 36,
          borderRadius: "50%",
          border: "1px solid var(--border-strong)",
          display: "grid",
          placeItems: "center",
        }}
      >
        <Icon name="plus" size={16} />
      </span>
      <div style={{ fontSize: 13.5, fontWeight: 500, color: "var(--text-2)" }}>
        Connect a new service
      </div>
      <div style={{ fontSize: 11.5, color: "var(--muted-2)" }}>
        {hintKinds.join(" · ")}
      </div>
    </button>
  );
}
