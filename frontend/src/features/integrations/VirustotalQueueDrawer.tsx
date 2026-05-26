/**
 * Stage 32 — VirusTotal queue drawer.
 *
 * Opens from the inline "Files awaiting lookup" row on the
 * VirusTotal integration tile and shows the operator exactly which
 * files are sitting in the VT pipeline:
 *
 *   - Pending — rows still in ``vt_queue`` (drain worker hasn't
 *     finished them).
 *   - Done    — media files whose ``vt_status`` is set (a verdict
 *     is on record).
 *
 * Each row shows filename, path, size, queue timestamp, and the
 * verdict where available. Paged at 100 rows; the operator can
 * close the drawer and re-open it for a fresh fetch.
 */

import { useEffect, useState } from "react";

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
import {
  useVirustotalDrain,
  useVirustotalQueue,
  type VirustotalQueueItem,
} from "@/hooks/useIntegrations";
import { fmtAgo, fmtBytes, fmtNum } from "@/lib/format";
import { toast } from "@/lib/toast";

type Tab = "pending" | "done";

export interface VirustotalQueueDrawerProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  /** Initial tab — clicking the queue row opens to "pending",
   *  clicking the quota meters opens to "done" so the operator
   *  sees what already cost a lookup. */
  initialTab?: Tab;
}

export function VirustotalQueueDrawer({
  open,
  onOpenChange,
  initialTab = "pending",
}: VirustotalQueueDrawerProps) {
  const [tab, setTab] = useState<Tab>(initialTab);
  // v1.11 — snap back to ``initialTab`` whenever the drawer opens.
  // Without this, the tab state survives a close-and-reopen cycle:
  // an operator opens to "Pending", switches to "Looked up", closes
  // the drawer, then re-clicks "Files awaiting lookup" — and the
  // drawer remembers the "Looked up" tab even though the trigger
  // implies they want the pending queue. Resetting on every open
  // keeps the caller's ``initialTab`` semantics honest.
  useEffect(() => {
    if (open) {
      setTab(initialTab);
    }
  }, [open, initialTab]);
  const pending = useVirustotalQueue("pending", open && tab === "pending");
  const done = useVirustotalQueue("done", open && tab === "done");
  const drain = useVirustotalDrain();

  const active = tab === "pending" ? pending : done;
  const items = active.data?.items ?? [];

  return (
    <Drawer
      open={open}
      onOpenChange={onOpenChange}
      ariaLabel="VirusTotal lookup queue"
      ariaDescription="Files currently in the VirusTotal pipeline — pending lookups or already-recorded verdicts."
    >
      <DrawerHead
        title="VirusTotal lookup queue"
        subtitle="Operator-visible state of the VT pipeline"
        onClose={() => onOpenChange(false)}
      />

      <div
        role="tablist"
        aria-label="VirusTotal queue view"
        style={{
          display: "flex",
          gap: 6,
          padding: "10px 16px",
          borderBottom: "1px solid var(--border)",
          background: "var(--surface-2)",
        }}
      >
        <TabButton
          active={tab === "pending"}
          onClick={() => setTab("pending")}
          label="Pending"
          count={pending.data?.total}
        />
        <TabButton
          active={tab === "done"}
          onClick={() => setTab("done")}
          label="Looked up"
          count={done.data?.total}
        />
      </div>

      <DrawerBody>
        {active.isLoading ? (
          <LoadingState label="Loading queue…" />
        ) : active.isError ? (
          <ErrorState
            title="Failed to load queue"
            description={(active.error as Error)?.message}
          />
        ) : items.length === 0 ? (
          <EmptyState
            icon="check"
            title={
              tab === "pending"
                ? "No files awaiting lookup"
                : "No verdicts recorded yet"
            }
            description={
              tab === "pending"
                ? "Every hashed file has been processed by VirusTotal."
                : "Files will appear here as soon as the drain worker records a verdict."
            }
          />
        ) : (
          <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
            {items.map((it) => (
              <QueueRow key={it.media_file_id} item={it} tab={tab} />
            ))}
          </div>
        )}
      </DrawerBody>

      <DrawerFoot>
        <span style={{ marginRight: "auto", fontSize: 12, color: "var(--muted)" }}>
          {active.data
            ? active.data.total > active.data.count
              ? `${fmtNum(active.data.count)} shown of ${fmtNum(active.data.total)}`
              : `${fmtNum(active.data.count)} shown`
            : ""}
        </span>
        {/* Sweep fix — operators previously had no way to flush
            pending VT lookups without setting up an Automation
            schedule for the ``drain_vt_queue`` job. The button
            below triggers the drain immediately via a new admin
            endpoint and toasts the result. */}
        <button
          type="button"
          className="btn btn-ghost btn-sm"
          onClick={() =>
            drain.mutate(undefined, {
              onSuccess: (counters) => {
                if (counters.reason === "no_vt_integration") {
                  toast("No enabled VirusTotal integration", "error");
                } else if (counters.reason === "missing_api_key") {
                  toast("VirusTotal integration has no API key", "error");
                } else {
                  toast(
                    `Drain ran — ${fmtNum(counters.persisted)} verdicts recorded, ${fmtNum(counters.examined)} examined`,
                    "ok",
                  );
                }
                active.refetch();
              },
              onError: (err) =>
                toast(
                  `Drain failed: ${(err as Error).message}`,
                  "error",
                  5000,
                ),
            })
          }
          disabled={drain.isPending}
          title="Trigger the VirusTotal drain worker right now"
        >
          {drain.isPending ? "Draining…" : "Run drain now"}
        </button>
        <button
          type="button"
          className="btn btn-ghost btn-sm"
          onClick={() => active.refetch()}
          disabled={active.isFetching}
        >
          {active.isFetching ? "Refreshing…" : "Refresh"}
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

function TabButton({
  active,
  onClick,
  label,
  count,
}: {
  active: boolean;
  onClick: () => void;
  label: string;
  count?: number;
}) {
  return (
    <button
      type="button"
      role="tab"
      aria-selected={active}
      onClick={onClick}
      style={{
        display: "inline-flex",
        alignItems: "center",
        gap: 6,
        height: 28,
        padding: "0 12px",
        borderRadius: 999,
        border: active
          ? "1px solid var(--border-strong)"
          : "1px solid var(--border)",
        background: active ? "var(--active)" : "transparent",
        color: active ? "var(--text)" : "var(--text-2)",
        fontSize: 12.5,
        fontWeight: active ? 500 : 400,
        cursor: "pointer",
      }}
    >
      {label}
      {typeof count === "number" ? (
        <span
          style={{
            fontFamily: "var(--font-mono)",
            fontSize: 11,
            color: "var(--muted-2)",
          }}
        >
          {fmtNum(count)}
        </span>
      ) : null}
    </button>
  );
}

function QueueRow({
  item,
  tab,
}: {
  item: VirustotalQueueItem;
  tab: Tab;
}) {
  const stamp =
    tab === "pending"
      ? item.enqueued_at
      : item.last_attempted_at ?? item.enqueued_at;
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
          style={{ fontSize: 14, fontWeight: 500 }}
          title={item.filename}
        >
          {item.filename}
        </div>
        {tab === "done" && item.verdict ? (
          <span
            className="pill"
            style={{
              fontSize: 11,
              textTransform: "uppercase",
              color:
                item.verdict === "clean"
                  ? "var(--sev-ok)"
                  : item.verdict === "suspicious"
                    ? "var(--sev-warn)"
                    : item.verdict === "malicious"
                      ? "var(--sev-error)"
                      : "var(--muted)",
            }}
          >
            {item.verdict}
          </span>
        ) : null}
      </div>
      <div
        className="truncate"
        style={{
          fontFamily: "var(--font-mono)",
          fontSize: 11.5,
          color: "var(--muted)",
        }}
        title={item.path}
      >
        {item.path}
      </div>
      <div
        style={{
          display: "flex",
          alignItems: "center",
          gap: 12,
          fontSize: 11.5,
          color: "var(--muted-2)",
        }}
      >
        <span>{fmtBytes(item.size_bytes)}</span>
        {stamp ? <span>{fmtAgo(stamp)}</span> : null}
        {tab === "pending" && item.attempt_count > 0 ? (
          <span>{item.attempt_count} attempts</span>
        ) : null}
      </div>
    </div>
  );
}
