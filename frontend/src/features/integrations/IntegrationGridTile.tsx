/**
 * Stage 20–21 — Integration grid tile.
 * Stage 32 — SVG provider icons, auto-shown drill-in, bigger text,
 *            clickable VT queue rows that open a side drawer.
 *
 * The new design renders configured integrations as larger card
 * tiles in a responsive grid. Each tile is the single home for
 * one connector's settings — kind-specific drill-in content is
 * always visible (no more chevron toggle), so an operator can
 * see at a glance what each connector exposes:
 *
 *   • Plex / Jellyfin / Emby  → library discovery + promote panel
 *   • Sonarr / Radarr / Bazarr → per-integration path mappings
 *   • VirusTotal              → quota windows + lookup queue size
 *                                (clickable → VT queue drawer)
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
import { iconForKind } from "./integrationIcons";
import { VirustotalQueueDrawer } from "./VirustotalQueueDrawer";

export interface IntegrationGridTileProps {
  integration: Integration;
  onCheck: () => void;
  onEdit: () => void;
  onToggle: () => void;
  onDelete: () => void;
}

/** Per-kind avatar background + foreground colour. The glyph is
 *  the brand SVG from ``integrationIcons.tsx`` (Stage 32 — was a
 *  2-letter code in Stages 20–21). */
const KIND_TILE: Record<string, { bg: string; fg: string }> = {
  plex: { bg: "#e5a00d", fg: "#1a1a1a" },
  jellyfin: { bg: "#00a4dc", fg: "#fff" },
  emby: { bg: "#52b54b", fg: "#fff" },
  sonarr: { bg: "#3a98d8", fg: "#fff" },
  radarr: { bg: "#fdcb40", fg: "#1a1a1a" },
  bazarr: { bg: "#8d56a2", fg: "#fff" },
  tdarr: { bg: "#a64ce4", fg: "#fff" },
  virustotal: { bg: "#394eff", fg: "#fff" },
  prowlarr: { bg: "#d63f3f", fg: "#fff" },
  qbittorrent: { bg: "#2c5fa3", fg: "#fff" },
  webhook: { bg: "#737380", fg: "#fff" },
  "ai-provider": { bg: "#444866", fg: "#fff" },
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
  const tile = KIND_TILE[integration.kind] ?? { bg: "#3a3a3d", fg: "#fff" };
  const url = urlFor(integration);
  const version = versionFor(integration);
  const BrandIcon = iconForKind(integration.kind);

  return (
    <div className="card" style={{ display: "flex", flexDirection: "column" }}>
      <div
        style={{
          display: "flex",
          alignItems: "flex-start",
          gap: 14,
          padding: "20px 20px 12px",
        }}
      >
        <div
          aria-hidden
          style={{
            width: 48,
            height: 48,
            borderRadius: 10,
            display: "grid",
            placeItems: "center",
            background: tile.bg,
            color: tile.fg,
            flexShrink: 0,
          }}
        >
          <BrandIcon size={28} color={tile.fg} />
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
              style={{ fontSize: 16, fontWeight: 600 }}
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
                fontSize: 12,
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
          padding: "0 20px 16px",
          fontSize: 13.5,
          color: "var(--text-2)",
          flex: 1,
          minHeight: 36,
        }}
      >
        {integration.health_detail ?? (integration.enabled ? "Healthy" : "Paused")}
      </div>

      <DrillIn integration={integration} />

      <div
        style={{
          // Stage 32 review fix — wrap action buttons + version
          // label so a tile at phone widths (≤480px) doesn't
          // clip the trailing version pill or overflow horizontally.
          display: "flex",
          alignItems: "center",
          flexWrap: "wrap",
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

function DrillIn({ integration }: { integration: Integration }) {
  if (MEDIA_SERVERS.has(integration.kind)) {
    return (
      <div
        style={{
          borderTop: "1px solid var(--border)",
          background: "var(--surface-sunk)",
          padding: "14px 16px",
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
          padding: "14px 16px",
        }}
      >
        <InlinePathMappings integrationId={integration.id} />
      </div>
    );
  }
  if (integration.kind === "virustotal") {
    return <VirusTotalDrillIn />;
  }
  // Stage 32 review fix — every other kind (tdarr / prowlarr /
  // qbittorrent / webhook / ai-provider) now also surfaces a
  // generic config summary so the spec's "configured settings
  // for the integrations should be auto displayed under the
  // integration" applies to every tile, not just the well-known
  // ones.
  return <GenericConfigDrillIn integration={integration} />;
}

/** Stage 32 review fix — fallback drill-in that lists the non-
 *  secret entries from ``integration.config`` so the operator can
 *  see at a glance what's configured (host, port, base path,
 *  custom endpoints, etc.) without opening the edit dialog.
 *  Hides empty / null values + anything that looks like a secret. */
function GenericConfigDrillIn({ integration }: { integration: Integration }) {
  const cfg = integration.config ?? {};
  const entries = Object.entries(cfg).filter(([k, v]) => {
    if (v === null || v === undefined || v === "") return false;
    if (/secret|token|api[_-]?key|password|webhook[_-]?secret/i.test(k)) {
      return false;
    }
    return true;
  });
  if (entries.length === 0) {
    return (
      <div
        style={{
          borderTop: "1px solid var(--border)",
          background: "var(--surface-sunk)",
          padding: "12px 16px",
          fontSize: 12,
          color: "var(--muted)",
        }}
      >
        No additional configuration. Edit to add settings.
      </div>
    );
  }
  // Sweep fix — at 5-up tile widths (~225px on a 1440 viewport)
  // a 2-column key/value grid forced both columns to wrap mid-
  // word and looked terrible (``provider_k`` + ``ollama``
  // overlapping etc.). Switched to a stacked layout: key on its
  // own line, value below in a slightly bigger weight. Reads
  // cleanly at any tile width.
  return (
    <div
      style={{
        borderTop: "1px solid var(--border)",
        background: "var(--surface-sunk)",
        padding: "12px 16px",
        display: "flex",
        flexDirection: "column",
        gap: 8,
        fontSize: 12,
      }}
    >
      {entries.map(([k, v]) => (
        <div
          key={k}
          style={{
            display: "flex",
            flexDirection: "column",
            gap: 2,
            minWidth: 0,
          }}
        >
          <span
            style={{
              color: "var(--muted-2)",
              fontFamily: "var(--font-mono)",
              fontSize: 10.5,
              textTransform: "uppercase",
              letterSpacing: "0.04em",
            }}
          >
            {k}
          </span>
          <span
            style={{
              color: "var(--text-2)",
              fontFamily: "var(--font-mono)",
              fontSize: 12.5,
              overflowWrap: "anywhere",
              minWidth: 0,
            }}
            title={String(v)}
          >
            {formatConfigValue(v)}
          </span>
        </div>
      ))}
    </div>
  );
}

function formatConfigValue(v: unknown): string {
  if (v === null || v === undefined) return "—";
  if (typeof v === "boolean") return v ? "true" : "false";
  if (Array.isArray(v)) return v.length === 0 ? "[]" : v.join(", ");
  if (typeof v === "object") {
    // Review fix — JSON.stringify throws on cyclic structures.
    // Config payloads should never carry cycles but errors here
    // would crash the whole tile, so guard defensively.
    try {
      return JSON.stringify(v);
    } catch {
      return "[unserializable]";
    }
  }
  return String(v);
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
 *  page-level VT card so its information lives inside the
 *  VirusTotal tile rather than in a separate card below the grid.
 *
 *  Stage 32 — the quota rows and the "Files awaiting lookup"
 *  summary are now clickable; each opens a side drawer with the
 *  full pending / looked-up file feed. */
function VirusTotalDrillIn() {
  const status = useVirustotalStatus();
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [drawerTab, setDrawerTab] = useState<"pending" | "done">("pending");

  function openDrawer(tab: "pending" | "done") {
    setDrawerTab(tab);
    setDrawerOpen(true);
  }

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
    <>
      <div
        style={{
          borderTop: "1px solid var(--border)",
          background: "var(--surface-sunk)",
          padding: 16,
          display: "flex",
          flexDirection: "column",
          gap: 12,
        }}
      >
        {/* Stage 32 review fix — per-window quota rows are now
            informational only. Clicking "Per-minute" to see a
            file list never made sense; the dedicated "Files
            looked up" link at the bottom opens the done feed. */}
        {rows.map((r) => {
          const pct = r.cap > 0 ? Math.min(100, Math.round((r.used / r.cap) * 100)) : 0;
          const sev = pct >= 90 ? "var(--sev-error)" : pct >= 60 ? "var(--sev-warn)" : "var(--accent)";
          return (
            <div
              key={r.label}
              style={{
                display: "flex",
                flexDirection: "column",
                gap: 4,
              }}
            >
              <div style={{ display: "flex", alignItems: "baseline", justifyContent: "space-between", gap: 8 }}>
                <div>
                  <div style={{ fontSize: 12.5, fontWeight: 500 }}>{r.label}</div>
                  <div style={{ fontSize: 11.5, color: "var(--muted-2)" }}>{r.help}</div>
                </div>
                <div style={{ fontSize: 12.5, fontVariantNumeric: "tabular-nums", color: "var(--muted)" }}>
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
        <button
          type="button"
          onClick={() => openDrawer("pending")}
          title="Open the VirusTotal lookup queue"
          // Review fix — kept ``all: unset`` to strip the default
          // button chrome but re-added an accessible focus-visible
          // outline so keyboard users can still see focus on this
          // tile-spanning trigger. Same pattern as the other
          // ``all: unset`` buttons on the dashboard.
          className="focus-visible:outline focus-visible:outline-2 focus-visible:outline-accent focus-visible:outline-offset-2 focus-visible:rounded"
          style={{
            all: "unset",
            display: "flex",
            alignItems: "baseline",
            justifyContent: "space-between",
            borderTop: "1px solid var(--border)",
            paddingTop: 10,
            cursor: "pointer",
          }}
        >
          <div>
            <div style={{ fontSize: 13, fontWeight: 500 }}>Files awaiting lookup</div>
            <div style={{ fontSize: 11.5, color: "var(--muted-2)" }}>
              Click to inspect the pending queue
            </div>
          </div>
          <div
            style={{
              fontSize: 20,
              fontWeight: 600,
              fontVariantNumeric: "tabular-nums",
              color: data.queue_size > 0 ? "var(--sev-warn)" : "var(--text)",
            }}
          >
            {fmtNum(data.queue_size)}
          </div>
        </button>
        <div
          style={{
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            gap: 8,
            fontSize: 11.5,
            color: "var(--muted-2)",
          }}
        >
          <span>
            {data.last_check_at
              ? `Last lookup: ${new Date(data.last_check_at).toLocaleString()}`
              : "No lookups yet"}
          </span>
          <button
            type="button"
            onClick={() => openDrawer("done")}
            className="btn btn-ghost btn-sm"
            title="View files VirusTotal has already looked up"
          >
            View looked-up files →
          </button>
        </div>
      </div>
      <VirustotalQueueDrawer
        open={drawerOpen}
        onOpenChange={setDrawerOpen}
        initialTab={drawerTab}
      />
    </>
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
          width: 48,
          height: 48,
          borderRadius: "50%",
          border: "1px solid var(--border-strong)",
          display: "grid",
          placeItems: "center",
        }}
      >
        <Icon name="plus" size={20} />
      </span>
      <div style={{ fontSize: 14.5, fontWeight: 500, color: "var(--text-2)" }}>
        Connect a new service
      </div>
      <div style={{ fontSize: 12, color: "var(--muted-2)" }}>
        {hintKinds.join(" · ")}
      </div>
    </button>
  );
}
