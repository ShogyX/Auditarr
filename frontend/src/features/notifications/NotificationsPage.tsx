/**
 * Stage 33 — Notifications page.
 *
 * Rebuilt to mirror the Stage-32 Integrations layout:
 *   - Page header hosts an "Add channel" popover (replaces the
 *     old kinds-card strip at the top of the page).
 *   - 4-tile pulse strip summarises configured / enabled / OK /
 *     last delivery state. The fourth tile is "Recent deliveries"
 *     and is clickable — opens a side drawer that shows the full
 *     delivery log (replaces the old card at the bottom).
 *   - Configured channels render as a 5-up tile grid using the
 *     shared ``.integrations-grid`` breakpoints, with provider
 *     brand SVG icons.
 */

import { useEffect, useMemo, useState } from "react";

import { PageHeader } from "@/components/shell/PageHeader";
import { useConfirm } from "@/components/ui/ConfirmDialog";
import { useHelpKey } from "@/hooks/useHelpKey";
import { fmtAgo, fmtNum } from "@/lib/format";
import {
  useDeleteChannel,
  useNotificationChannels,
  useNotificationKinds,
  useTestChannel,
  useUpdateChannel,
  type NotificationKind,
} from "@/hooks/useNotifications";

import { ConfiguredChannelsCard } from "./ConfiguredChannelsCard";
import { NotificationChannelDialog } from "./NotificationChannelDialog";
import { NotificationDeliveriesDrawer } from "./NotificationDeliveriesDrawer";
import { NotificationKindPopover } from "./NotificationKindPopover";

export function NotificationsPage() {
  useHelpKey("notifications.overview");

  const confirm = useConfirm();
  const kinds = useNotificationKinds();
  const channels = useNotificationChannels();
  const remove = useDeleteChannel();
  const update = useUpdateChannel();
  const test = useTestChannel();
  const [creatingKind, setCreatingKind] = useState<NotificationKind | null>(
    null,
  );
  const [deliveriesOpen, setDeliveriesOpen] = useState(false);

  // v1.11 — the "Last delivery" tile renders ``fmtAgo`` of the
  // most-recent delivery timestamp. Without a periodic tick, the
  // computed memo never re-runs unless ``channels.data`` changes,
  // so once a delivery lands the tile froze at "just now" forever
  // (or "1 minute ago" for files refreshed off-screen). Bumping
  // a counter every 60s forces the memo + the tile's display
  // string to recompute against the current clock. The tick is
  // cheap (one re-render per minute) and stops when the
  // component unmounts.
  const [, _setMinuteTick] = useState(0);
  useEffect(() => {
    const id = window.setInterval(
      () => _setMinuteTick((t) => t + 1),
      60_000,
    );
    return () => window.clearInterval(id);
  }, []);

  // Stage 33 — pulse-strip totals derived directly from the
  // channels list. ``last_delivery_at`` is per-channel; the most
  // recent one across all channels backs the "Last delivery"
  // tile. ``ok`` counts channels whose most-recent attempt
  // succeeded (status === "ok" or "sent" depending on provider).
  const stats = useMemo(() => {
    const rows = channels.data ?? [];
    let enabled = 0;
    let ok = 0;
    let lastAt: number | null = null;
    for (const c of rows) {
      if (c.enabled) enabled += 1;
      if (c.last_delivery_status === "ok" || c.last_delivery_status === "sent") {
        ok += 1;
      }
      if (c.last_delivery_at) {
        const t = new Date(c.last_delivery_at).getTime();
        if (!Number.isNaN(t) && (lastAt === null || t > lastAt)) lastAt = t;
      }
    }
    return {
      configured: rows.length,
      enabled,
      ok,
      lastDelivery: lastAt !== null ? new Date(lastAt) : null,
    };
  }, [channels.data]);

  return (
    <>
      <PageHeader
        title="Notifications"
        sub="Channels, delivery log, and on-demand testing"
        helpKey="notifications.overview"
        actions={
          <NotificationKindPopover
            kinds={kinds.data ?? []}
            isLoading={kinds.isLoading}
            onPick={setCreatingKind}
          />
        }
      />
      <div className="p-6 flex flex-col gap-6">
        {/* Stage 33 review fix — the pulse strip now renders even on
            a fresh install (0 channels) so the operator can still
            click the Recent-deliveries tile to inspect why nothing
            has fired yet. The zeros are honest, not noise. */}
        <div
          className="pulse-strip"
          style={{ marginBottom: 0, gridTemplateColumns: "repeat(4, 1fr)" }}
        >
          <div className="pulse-cell">
            <div className="pulse-label">Configured</div>
            <div className="pulse-value">{fmtNum(stats.configured)}</div>
          </div>
          <div className="pulse-cell">
            <div className="pulse-label">Enabled</div>
            <div className="pulse-value">{fmtNum(stats.enabled)}</div>
          </div>
          <div className="pulse-cell">
            <div className="pulse-label">Last OK</div>
            <div
              className="pulse-value"
              style={{ color: stats.ok > 0 ? "var(--sev-ok)" : undefined }}
            >
              {fmtNum(stats.ok)}
            </div>
          </div>
          <button
            type="button"
            onClick={() => setDeliveriesOpen(true)}
            className="pulse-cell"
            title="View the full delivery log"
            style={{
              textAlign: "left",
              background: "var(--surface)",
              cursor: "pointer",
              border: 0,
            }}
          >
            <div className="pulse-label">Recent deliveries</div>
            <div className="pulse-value">{fmtAgo(stats.lastDelivery)}</div>
          </button>
        </div>

        <ConfiguredChannelsCard
          channels={channels}
          onTest={(channel) =>
            test.mutate({ id: channel.id, severity: "info" })
          }
          onToggle={(channel) =>
            update.mutate({
              id: channel.id,
              patch: { enabled: !channel.enabled },
            })
          }
          onDelete={async (channel) => {
            if (
              await confirm({
                title: `Delete channel "${channel.name}"?`,
                confirmLabel: "Delete",
              })
            ) {
              remove.mutate(channel.id);
            }
          }}
          onAddChannel={() => {
            // Click-drive the header popover so the picker UX is
            // consistent regardless of entry point.
            const trigger = document.querySelector(
              '[aria-label="Add channel"], [data-channel-trigger]',
            ) as HTMLElement | null;
            trigger?.click();
          }}
        />
      </div>

      {creatingKind ? (
        <NotificationChannelDialog
          kind={creatingKind}
          onClose={() => setCreatingKind(null)}
        />
      ) : null}

      <NotificationDeliveriesDrawer
        open={deliveriesOpen}
        onOpenChange={setDeliveriesOpen}
      />
    </>
  );
}
