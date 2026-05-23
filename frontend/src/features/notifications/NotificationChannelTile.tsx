/**
 * Stage 33 — Notification channel grid tile.
 *
 * Mirrors the Stage-32 ``IntegrationGridTile`` design: each
 * configured channel is rendered as a card-shaped tile with a
 * coloured swatch holding the provider's brand SVG, the channel
 * name + kind tag + enable state, a one-line subtitle summarising
 * threshold + last delivery, and a bottom action bar with Test /
 * Toggle / Delete.
 */

import { useMemo } from "react";

import { Icon } from "@/components/ui/Icon";
import { Pill, Tag } from "@/components/ui/Pill";
import type { NotificationChannel } from "@/hooks/useNotifications";

import { iconForNotificationKind, tileForKind } from "./notificationIcons";
import { SEVERITY_RANK_OPTIONS, statusClass } from "./notificationsShared";

export interface NotificationChannelTileProps {
  channel: NotificationChannel;
  onTest: () => void;
  onToggle: () => void;
  onDelete: () => void;
  onEdit?: () => void;
}

export function NotificationChannelTile({
  channel,
  onTest,
  onToggle,
  onDelete,
  onEdit,
}: NotificationChannelTileProps) {
  const tile = tileForKind(channel.kind);
  const BrandIcon = iconForNotificationKind(channel.kind);

  const thresholdLabel = useMemo(() => {
    const found = SEVERITY_RANK_OPTIONS.find(
      (o) => o.value === channel.min_severity_rank,
    );
    return found?.label ?? `rank ≥ ${channel.min_severity_rank}`;
  }, [channel.min_severity_rank]);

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
              title={channel.name}
            >
              {channel.name}
            </span>
            <Tag>{channel.kind}</Tag>
            {channel.enabled ? null : <Pill>disabled</Pill>}
            {channel.last_delivery_status ? (
              <Pill className={statusClass(channel.last_delivery_status)}>
                {channel.last_delivery_status}
              </Pill>
            ) : null}
          </div>
          <div
            style={{
              fontSize: 12,
              color: "var(--muted)",
              marginTop: 4,
            }}
          >
            Threshold: {thresholdLabel}
          </div>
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
        {channel.last_delivery_error ? (
          <span style={{ color: "var(--sev-error)" }} title={channel.last_delivery_error}>
            {channel.last_delivery_error}
          </span>
        ) : channel.last_delivery_at ? (
          <>
            Last delivery {new Date(channel.last_delivery_at).toLocaleString()}
          </>
        ) : (
          <span style={{ color: "var(--muted-2)" }}>
            No deliveries yet — test the channel to verify it's wired.
          </span>
        )}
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
        <button
          type="button"
          onClick={onTest}
          className="btn btn-ghost btn-sm"
          title="Send a test notification"
          aria-label={`Send test to ${channel.name}`}
        >
          <Icon name="refresh" size={12} />
          <span>Send test</span>
        </button>
        {onEdit ? (
          <button
            type="button"
            onClick={onEdit}
            className="btn btn-ghost btn-sm"
            title="Edit"
            aria-label={`Edit ${channel.name}`}
          >
            <Icon name="edit" size={12} />
          </button>
        ) : null}
        <button
          type="button"
          onClick={onToggle}
          className="btn btn-ghost btn-sm"
          title={channel.enabled ? "Disable" : "Enable"}
          aria-label={
            channel.enabled
              ? `Disable ${channel.name}`
              : `Enable ${channel.name}`
          }
        >
          <Icon name={channel.enabled ? "pause" : "play"} size={12} />
        </button>
        <button
          type="button"
          onClick={onDelete}
          className="btn btn-ghost btn-sm btn-danger"
          title="Delete"
          aria-label={`Delete ${channel.name}`}
        >
          <Icon name="trash" size={12} />
        </button>
      </div>
    </div>
  );
}

/** Stage 33 — empty "Connect a new channel" tile. */
export function NotificationConnectTile({
  onClick,
  hintKinds = ["Discord", "Slack", "Email"],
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
      aria-label="Add a new channel"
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
        Add a notification channel
      </div>
      <div style={{ fontSize: 12, color: "var(--muted-2)" }}>
        {hintKinds.join(" · ")}
      </div>
    </button>
  );
}
