/**
 * Stage 33 — Configured notification channels card.
 *
 * Replaces the Stage-6 ``NotificationChannelsCard`` (a flat list
 * row table) with the same grid-of-tiles design Stage 32 brought
 * to Integrations. The grid uses the shared ``.integrations-grid``
 * CSS class so both pages step down 5→4→3→2→1 at the same
 * breakpoints.
 */

import {
  EmptyState,
  ErrorState,
  LoadingState,
} from "@/components/ui/States";
import {
  type NotificationChannel,
  type useNotificationChannels,
} from "@/hooks/useNotifications";

import {
  NotificationChannelTile,
  NotificationConnectTile,
} from "./NotificationChannelTile";

export interface ConfiguredChannelsCardProps {
  channels: ReturnType<typeof useNotificationChannels>;
  onTest: (channel: NotificationChannel) => void;
  onToggle: (channel: NotificationChannel) => void;
  onDelete: (channel: NotificationChannel) => void;
  onAddChannel?: () => void;
}

export function ConfiguredChannelsCard({
  channels,
  onTest,
  onToggle,
  onDelete,
  onAddChannel,
}: ConfiguredChannelsCardProps) {
  if (channels.isLoading) {
    return (
      <div className="card">
        <div className="card-b">
          <LoadingState label="Loading…" />
        </div>
      </div>
    );
  }
  if (channels.isError) {
    return (
      <div className="card">
        <div className="card-b">
          <ErrorState
            title="Failed to load channels"
            description={(channels.error as Error)?.message}
          />
        </div>
      </div>
    );
  }
  if (!channels.data || channels.data.length === 0) {
    return (
      <div className="card">
        <div className="card-b">
          <EmptyState
            icon="notifications"
            title="No channels configured"
            description="Click 'Add channel' above to start delivering rule alerts."
          />
        </div>
      </div>
    );
  }

  return (
    <div className="integrations-grid" style={{ display: "grid", gap: 16 }}>
      {channels.data.map((c) => (
        <NotificationChannelTile
          key={c.id}
          channel={c}
          onTest={() => onTest(c)}
          onToggle={() => onToggle(c)}
          onDelete={() => onDelete(c)}
        />
      ))}
      {onAddChannel ? (
        <NotificationConnectTile onClick={onAddChannel} />
      ) : null}
    </div>
  );
}
