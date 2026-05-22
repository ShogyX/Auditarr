/**
 * Stage 20–21 — Integration grid tile.
 *
 * The new design renders configured integrations as larger card
 * tiles in a responsive grid. Each tile is the single home for
 * one connector's settings — clicking the chevron reveals
 * kind-specific drill-in content:
 *
 *   • Plex / Jellyfin / Emby  → library discovery + promote panel
 *   • Sonarr / Radarr / Bazarr → per-integration path mappings
 *   • VirusTotal              → quota windows + lookup queue size
 *
 * The bottom action bar holds Sync now / Edit / Pause / Delete.
 */

import { useState } from "react";

import { Icon } from "@/components/ui/Icon";
import { Pill, Tag } from "@/components/ui/Pill";
import type { Integration } from "@/hooks/useIntegrations";
import { usePathMappings } from "@/hooks/useRuntimeSettings";
import { useVirustotalStatus } from "@/hooks/useIntegrations";
import { fmtNum } from "@/lib/format";

import { HealthPill } from "./HealthPill";
import { IntegrationDiscoverPanel } from "./IntegrationDiscoverPanel";
import { PathMappingsForIntegration } from "@/features/settings/PathMappingsPanel";

export interface IntegrationGridTileProps {
  integration: Integration;
  onCheck: () => void;
  onEdit: () => void;
  onToggle: () => void;
  onDelete: () => void;
}

/** Per-kind avatar colour + 2-letter glyph. */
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

const MEDIA_SERVERS = new Set(["plex", "jellyfin", "emby"]);
const ARR_STACK = new Set(["sonarr", "radarr", "bazarr"]);

function urlFor(integration: Integration): string | null {
  const cfg = integration.config ?? {};
  const keys = ["base_url", "url", "endpoint", "host", "server"];
  for (const k of keys) {
    const v = cfg[k];
    if (typeof v === "string" && v.length > 0) return v;
  }
  return null;
}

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

  const [expanded, setExpanded] = useState(false);
  const drillInLabel = drillInLabelFor(integration.kind);

  return (
    <div className="card" style={{ display: "flex", flexDirection: "column" }}>
      <div
        style={{
          display: "flex",
          alignItems: "flex-start",
          gap: 14,
          padding: "18px 18px 10px",
        }}
      >
        <div
          aria-hidden
          style={{
            width: 44,
            height: 44,
            borderRadius: 9,
            display: "grid",
            placeItems: "center",
            fontWeight: 700,
            fontSize: 15,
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
              style={{ fontSize: 15, fontWeight: 500 }}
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
          padding: "0 18px 14px",
          fontSize: 13,
          color: "var(--text-2)",
          flex: 1,
          minHeight: 36,
        }}
      >
        {integration.health_detail ?? (integration.enabled ? "Healthy" : "Paused")}
      </div>

      {drillInLabel ? (
        <button
          type="button"
          onClick={() => setExpanded((v) => !v)}
          aria-expanded={expanded}
          style={{
            display: "flex",
            alignItems: "center",
            gap: 8,
            padding: "8px 18px",
            borderTop: "1px solid var(--border)",
            background: "transparent",
            cursor: "pointer",
            fontSize: 12,
            color: "var(--muted)",
            textAlign: "left",
            transition: "color 120ms ease",
          }}
        >
          <Icon name={expanded ? "chev_down" : "chev_right"} size={12} />
          <span>{drillInLabel}</span>
        </button>
      ) : null}

      {expanded ? (
        <DrillIn integration={integration} />
      ) : null}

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

function drillInLabelFor(kind: string): string | null {
  if (MEDIA_SERVERS.has(kind)) return "Libraries & path mappings";
  if (ARR_STACK.has(kind)) return "Path mappings";
  if (kind === "virustotal") return "Quota & queue";
  return null;
}

function DrillIn({ integration }: { integration: Integration }) {
  if (MEDIA_SERVERS.has(integration.kind)) {
    return (
      <div
        style={{
          borderTop: "1px solid var(--border)",
          background: "var(--surface-sunk)",
          padding: "12px 14px",
          display: "flex",
          flexDirection: "column",
          gap: 12,
        }}
      >
        <IntegrationDiscoverPanel integration={integration} />
        <InlinePathMappings integrationId={integration.id} />
      </div>
    );
  }
  if (ARR_STACK.has(integration.kind)) {
    return (
      <div
        style={{
          borderTop: "1px solid var(--border)",
          background: "var(--surface-sunk)",
          padding: "12px 14px",
        }}
      >
        <InlinePathMappings integrationId={integration.id} />
      </div>
    );
  }
  if (integration.kind === "virustotal") {
    return <VirusTotalDrillIn />;
  }
  return null;
}

/** Stage 21 — per-integration path mapping editor wrapped in the
 *  drill-in surface. Reuses the same component the Settings page
 *  mounts in PathMappingsPanel, but scoped to one integration. */
function InlinePathMappings({ integrationId }: { integrationId: string }) {
  const pm = usePathMappings();
  if (pm.isLoading) {
    return (
      <div className="text-[12px] text-muted">Loading path mappings…</div>
    );
  }
  const found = pm.data?.integrations.find(
    (i) => i.integration_id === integrationId,
  );
  if (!found) {
    return (
      <div className="text-[12px] text-muted">
        No path-mapping slot for this integration yet — save the
        connector first.
      </div>
    );
  }
  return <PathMappingsForIntegration integration={found} />;
}

/** Stage 21 — inline VT quota + queue display, lifted from the
 *  page-level VirusTotalCard so its information lives inside the
 *  VirusTotal tile rather than in a separate card below the grid. */
function VirusTotalDrillIn() {
  const status = useVirustotalStatus();
  if (status.isLoading) {
    return (
      <div
        style={{
          borderTop: "1px solid var(--border)",
          background: "var(--surface-sunk)",
          padding: 14,
          fontSize: 12,
          color: "var(--muted)",
        }}
      >
        Loading quota…
      </div>
    );
  }
  if (status.isError || !status.data) return null;
  const data = status.data;
  if (!data.configured) return null;
  const rows: { label: string; help: string; used: number; cap: number }[] = [
    {
      label: "Per-minute",
      help: "VT's physical free-tier ceiling",
      used: data.minute_used,
      cap: data.minute_cap,
    },
    {
      label: "Per-day",
      help: "Resets at UTC midnight",
      used: data.day_used,
      cap: data.day_cap,
    },
    {
      label: "Per-month",
      help: "Resets on the 1st of each UTC month",
      used: data.month_used,
      cap: data.month_cap,
    },
  ];
  return (
    <div
      style={{
        borderTop: "1px solid var(--border)",
        background: "var(--surface-sunk)",
        padding: 14,
        display: "flex",
        flexDirection: "column",
        gap: 12,
      }}
    >
      {rows.map((r) => {
        const pct = r.cap > 0 ? Math.min(100, Math.round((r.used / r.cap) * 100)) : 0;
        const sev = pct >= 90 ? "var(--sev-error)" : pct >= 60 ? "var(--sev-warn)" : "var(--accent)";
        return (
          <div key={r.label} style={{ display: "flex", flexDirection: "column", gap: 4 }}>
            <div style={{ display: "flex", alignItems: "baseline", justifyContent: "space-between", gap: 8 }}>
              <div>
                <div style={{ fontSize: 12, fontWeight: 500 }}>{r.label}</div>
                <div style={{ fontSize: 11, color: "var(--muted-2)" }}>{r.help}</div>
              </div>
              <div style={{ fontSize: 12, fontVariantNumeric: "tabular-nums", color: "var(--muted)" }}>
                {fmtNum(r.used)} / {fmtNum(r.cap)}
              </div>
            </div>
            <div
              style={{
                height: 6,
                width: "100%",
                background: "var(--surface)",
                border: "1px solid var(--border)",
                borderRadius: 99,
                overflow: "hidden",
              }}
            >
              <div
                style={{ width: `${pct}%`, height: "100%", background: sev }}
                role="progressbar"
                aria-valuenow={r.used}
                aria-valuemin={0}
                aria-valuemax={r.cap}
              />
            </div>
          </div>
        );
      })}
      <div
        style={{
          display: "flex",
          alignItems: "baseline",
          justifyContent: "space-between",
          borderTop: "1px solid var(--border)",
          paddingTop: 10,
        }}
      >
        <div>
          <div style={{ fontSize: 12, fontWeight: 500 }}>Files awaiting lookup</div>
          <div style={{ fontSize: 11, color: "var(--muted-2)" }}>
            Hashed files with no VT result yet
          </div>
        </div>
        <div style={{ fontSize: 18, fontWeight: 600, fontVariantNumeric: "tabular-nums" }}>
          {fmtNum(data.queue_size)}
        </div>
      </div>
      {data.last_check_at ? (
        <div style={{ fontSize: 11, color: "var(--muted-2)" }}>
          Last lookup: {new Date(data.last_check_at).toLocaleString()}
        </div>
      ) : null}
    </div>
  );
}

/** Stage 20 — empty "Connect a new service" tile. */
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
        padding: "32px 16px",
        display: "flex",
        flexDirection: "column",
        alignItems: "center",
        justifyContent: "center",
        gap: 10,
        color: "var(--muted)",
        minHeight: 232,
      }}
      aria-label="Connect a new service"
    >
      <span
        aria-hidden
        style={{
          width: 44,
          height: 44,
          borderRadius: "50%",
          border: "1px solid var(--border-strong)",
          display: "grid",
          placeItems: "center",
        }}
      >
        <Icon name="plus" size={18} />
      </span>
      <div style={{ fontSize: 14, fontWeight: 500, color: "var(--text-2)" }}>
        Connect a new service
      </div>
      <div style={{ fontSize: 11.5, color: "var(--muted-2)" }}>
        {hintKinds.join(" · ")}
      </div>
    </button>
  );
}
