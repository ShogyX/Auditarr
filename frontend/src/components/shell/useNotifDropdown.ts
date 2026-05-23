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

// Stage 23 (audit fix) — match the statuses the backend dispatcher
// actually writes. The previous mapping (``delivered``/``dispatched``
// /``retrying``) never matched any real row; backend emits
// ``sent``/``failed``/``skipped``/``pending``.
function severityFromStatus(status: string | undefined): NotifSeverity {
  switch (status) {
    case "failed":
      return "error";
    case "pending":
      return "warn";
    case "sent":
      return "ok";
    case "skipped":
      return "info";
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

/** Stage 23 (audit fix) — persist the operator's last "I opened
 *  the dropdown" timestamp across page reloads so the unread badge
 *  reflects deliveries since that point, not the last 8 rows ever. */
const ACK_KEY = "auditarr.notif.ack";
function readAck(): number {
  if (typeof window === "undefined") return 0;
  const raw = window.localStorage.getItem(ACK_KEY);
  if (!raw) return 0;
  const n = Number(raw);
  return Number.isFinite(n) ? n : 0;
}

export function useNotifDropdown() {
  const [open, setOpen] = useState(false);
  const [ack, setAck] = useState<number>(() => readAck());
  const deliveriesQuery = useNotificationDeliveries({ limit: 25 });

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

  // Stage 23 — unread = the count of deliveries newer than the
  // operator's last acknowledged tick. Clamp at 99 so the bell
  // dot doesn't render a four-digit count.
  const unread = useMemo(() => {
    const rows = deliveriesQuery.data ?? [];
    let count = 0;
    for (const row of rows) {
      const ts = row.attempted_at ? Date.parse(row.attempted_at) : NaN;
      if (Number.isFinite(ts) && ts > ack) count += 1;
    }
    return Math.min(count, 99);
  }, [deliveriesQuery.data, ack]);

  return {
    open,
    unread,
    entries,
    toggle: () => {
      setOpen((value) => {
        const next = !value;
        if (next) {
          // Opening the dropdown acknowledges everything currently
          // visible. Persist so a reload keeps the badge at 0.
          const now = Date.now();
          setAck(now);
          if (typeof window !== "undefined") {
            window.localStorage.setItem(ACK_KEY, String(now));
          }
        }
        return next;
      });
    },
    close: () => setOpen(false),
  };
}
