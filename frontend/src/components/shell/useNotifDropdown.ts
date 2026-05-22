/**
 * useNotifDropdown — small façade hook that owns the open/close state
 * for the topbar bell and surfaces the most recent notification
 * entries the dropdown should render.
 *
 * Until the v1.10 notification stream endpoint is plumbed end-to-end
 * we lean on the existing ``useNotifications`` hook (channel state +
 * delivery log) and synthesize a flat list of "recent deliveries".
 * Once the dedicated unread-event feed lands, only this file
 * changes.
 */
import { useMemo, useState } from "react";

import {
  useNotificationDeliveries,
  type NotificationDelivery,
} from "@/hooks/useNotifications";

import type { NotifEntry, NotifSeverity } from "./NotifDropdown";

function severityFromStatus(status: string | undefined): NotifSeverity {
  switch (status) {
    case "failed":
      return "error";
    case "retrying":
      return "warn";
    case "dispatched":
      return "info";
    case "delivered":
      return "ok";
    default:
      return "info";
  }
}

function shortTime(ts: string | undefined | null): string {
  if (!ts) return "";
  const date = new Date(ts);
  if (Number.isNaN(date.getTime())) return "";
  const now = Date.now();
  const diff = Math.max(0, now - date.getTime());
  const minutes = Math.floor(diff / 60_000);
  if (minutes < 1) return "now";
  if (minutes < 60) return `${minutes}m`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours}h`;
  return `${Math.floor(hours / 24)}d`;
}

export function useNotifDropdown() {
  const [open, setOpen] = useState(false);
  const deliveriesQuery = useNotificationDeliveries({ limit: 8 });

  const entries: NotifEntry[] = useMemo(() => {
    const rows: NotificationDelivery[] = deliveriesQuery.data ?? [];
    return rows.slice(0, 8).map((row) => ({
      id: row.id,
      sev: severityFromStatus(row.status),
      title: row.channel_name || row.subject || "Notification",
      body: row.body || row.subject || "",
      time: shortTime(row.attempted_at),
      href: "/notifications",
    }));
  }, [deliveriesQuery.data]);

  const unread = entries.filter(
    (entry) => entry.sev === "warn" || entry.sev === "error" || entry.sev === "high",
  ).length;

  return {
    open,
    unread,
    entries,
    toggle: () => setOpen((value) => !value),
    close: () => setOpen(false),
  };
}
