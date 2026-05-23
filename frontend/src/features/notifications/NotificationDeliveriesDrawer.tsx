/**
 * Stage 33 — Notification deliveries side drawer.
 *
 * Opens from the "Recent deliveries" stat tile on the
 * Notifications page header. Lists every recent delivery
 * attempt: channel name + kind + severity, attempted_at +
 * duration, error if any, and the rendered subject + body so the
 * operator can see what actually went out.
 *
 * The deliveries log itself is read-only — this drawer just
 * surfaces the existing ``useNotificationDeliveries`` feed in a
 * scrollable side panel instead of the old card at the bottom of
 * the page.
 */

import {
  Drawer,
  DrawerBody,
  DrawerFoot,
  DrawerHead,
} from "@/components/ui/Drawer";
import {
  EmptyState,
  ErrorState,
  LoadingState,
} from "@/components/ui/States";
import { Pill, Tag } from "@/components/ui/Pill";
import {
  useNotificationDeliveries,
  type NotificationDelivery,
} from "@/hooks/useNotifications";

import { formatDuration, statusClass } from "./notificationsShared";

export interface NotificationDeliveriesDrawerProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  /** Page size mirrors the count shown on the trigger tile. */
  limit?: number;
}

export function NotificationDeliveriesDrawer({
  open,
  onOpenChange,
  limit = 50,
}: NotificationDeliveriesDrawerProps) {
  // Stage 33 — only fire the query while the drawer is open so the
  // page doesn't pre-fetch a 50-row log on every visit.
  const deliveries = useNotificationDeliveries(open ? { limit } : undefined);

  const items = deliveries.data ?? [];

  return (
    <Drawer
      open={open}
      onOpenChange={onOpenChange}
      ariaLabel="Recent notification deliveries"
      ariaDescription="Every recent attempt to deliver a notification to a configured channel."
    >
      <DrawerHead
        title="Recent deliveries"
        subtitle="Append-only log of notification attempts"
        onClose={() => onOpenChange(false)}
      />

      <DrawerBody>
        {!open ? null : deliveries.isLoading ? (
          <LoadingState label="Loading deliveries…" />
        ) : deliveries.isError ? (
          <ErrorState
            title="Failed to load deliveries"
            description={(deliveries.error as Error)?.message}
          />
        ) : items.length === 0 ? (
          <EmptyState
            icon="notifications"
            title="No deliveries yet"
            description="Once a rule fires a notify action, deliveries appear here."
          />
        ) : (
          <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
            {items.map((d) => (
              <DeliveryCard key={d.id} delivery={d} />
            ))}
          </div>
        )}
      </DrawerBody>

      <DrawerFoot>
        <span style={{ marginRight: "auto", fontSize: 12, color: "var(--muted)" }}>
          {deliveries.data ? `${items.length} shown` : ""}
        </span>
        <button
          type="button"
          className="btn btn-ghost btn-sm"
          onClick={() => deliveries.refetch()}
          disabled={deliveries.isFetching}
        >
          {deliveries.isFetching ? "Refreshing…" : "Refresh"}
        </button>
        <button
          type="button"
          className="btn btn-sm"
          onClick={() => onOpenChange(false)}
        >
          Close
        </button>
      </DrawerFoot>
    </Drawer>
  );
}

function DeliveryCard({ delivery }: { delivery: NotificationDelivery }) {
  return (
    <div
      className="card"
      style={{
        padding: "12px 14px",
        display: "flex",
        flexDirection: "column",
        gap: 6,
      }}
    >
      <div
        style={{
          display: "flex",
          alignItems: "baseline",
          gap: 8,
          justifyContent: "space-between",
        }}
      >
        <div
          className="truncate"
          style={{ fontSize: 14, fontWeight: 600 }}
          title={delivery.channel_name}
        >
          {delivery.channel_name}
        </div>
        <Pill className={statusClass(delivery.status)}>{delivery.status}</Pill>
      </div>
      <div style={{ display: "flex", gap: 6, alignItems: "center", flexWrap: "wrap" }}>
        <Tag>{delivery.channel_kind}</Tag>
        <Tag>{delivery.severity}</Tag>
        <span style={{ fontSize: 11.5, color: "var(--muted-2)" }}>
          {new Date(delivery.attempted_at).toLocaleString()}
          {delivery.duration_ms !== null
            ? ` · ${formatDuration(delivery.duration_ms)}`
            : ""}
        </span>
      </div>
      {delivery.subject ? (
        <div style={{ fontSize: 12.5, color: "var(--text-2)" }} title={delivery.subject}>
          {delivery.subject}
        </div>
      ) : null}
      {delivery.error ? (
        <div
          style={{ fontSize: 11.5, color: "var(--sev-error)" }}
          title={delivery.error}
        >
          {delivery.error}
        </div>
      ) : null}
    </div>
  );
}
