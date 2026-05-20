/**
 * Stage 5 — Optimization queue card.
 *
 * Extracted from the inline Queue section of ``OptimizationPage``.
 * Renders the card chrome + the four-way loading / error / empty /
 * data branch. Row rendering is delegated to
 * ``OptimizationQueueRow`` (which is also re-usable by future
 * operations dashboards — the row is the canonical "one queued item"
 * view).
 *
 * v1.9 quick-win: when a long-lived install accumulates dozens of
 * failed / completed jobs, the active queue (queued + running) gets
 * lost in the noise. A small chip row lets the operator narrow the
 * view to what's actively flowing. The chip selection lives in
 * component state — the queue is already a transient log, no need
 * to persist this across reloads.
 */

import { useMemo, useState } from "react";

import { Card, CardBodyFlush, CardHead } from "@/components/ui/Card";
import {
  EmptyState,
  ErrorState,
  LoadingState,
} from "@/components/ui/States";
import { cn } from "@/lib/cn";
import type {
  OptimizationItem,
  useOptimizationQueueDetail,
} from "@/hooks/useOptimization";

import { OptimizationQueueRow } from "./OptimizationQueueRow";

type StatusFilter =
  | "all"
  | "active"
  | "queued"
  | "running"
  | "failed"
  | "completed";

// Visible chips, in the order they render. ``active`` (queued +
// running) lives next to ``all`` so the operator can clear the
// noise of historical rows with a single click.
const FILTERS: { key: StatusFilter; label: string }[] = [
  { key: "all", label: "All" },
  { key: "active", label: "Active" },
  { key: "queued", label: "Queued" },
  { key: "running", label: "Running" },
  { key: "failed", label: "Failed" },
  { key: "completed", label: "Completed" },
];

function matches(item: OptimizationItem, f: StatusFilter): boolean {
  if (f === "all") return true;
  if (f === "active") {
    return item.status === "queued" || item.status === "running";
  }
  return item.status === f;
}

export interface OptimizationQueueCardProps {
  queue: ReturnType<typeof useOptimizationQueueDetail>;
  /** Page-size label rendered in the card subtitle (e.g. "of last 50"). */
  pageSize?: number;
}

export function OptimizationQueueCard({
  queue,
  pageSize = 50,
}: OptimizationQueueCardProps) {
  const [filter, setFilter] = useState<StatusFilter>("all");

  const counts = useMemo(() => {
    const c: Record<StatusFilter, number> = {
      all: 0,
      active: 0,
      queued: 0,
      running: 0,
      failed: 0,
      completed: 0,
    };
    for (const item of queue.data ?? []) {
      c.all += 1;
      if (item.status === "queued" || item.status === "running") c.active += 1;
      if (item.status === "queued") c.queued += 1;
      if (item.status === "running") c.running += 1;
      if (item.status === "failed") c.failed += 1;
      if (item.status === "completed") c.completed += 1;
    }
    return c;
  }, [queue.data]);

  const filtered = useMemo(
    () => (queue.data ?? []).filter((item) => matches(item, filter)),
    [queue.data, filter],
  );

  return (
    <Card>
      <CardHead
        title="Queue"
        subtitle={
          queue.data ? `${queue.data.length} of last ${pageSize}` : undefined
        }
      />
      {queue.data && queue.data.length > 0 ? (
        <div
          role="tablist"
          aria-label="Filter optimization queue by status"
          className="px-4 py-2 border-b border-border flex items-center gap-1.5 flex-wrap"
        >
          {FILTERS.map((f) => {
            const active = filter === f.key;
            const count = counts[f.key];
            // Hide a chip when its count is zero (except "All" + the
            // currently-selected one) so the row collapses to only
            // the buckets the operator can act on.
            if (count === 0 && f.key !== "all" && !active) return null;
            return (
              <button
                key={f.key}
                type="button"
                role="tab"
                aria-selected={active}
                onClick={() => setFilter(f.key)}
                className={cn(
                  "inline-flex items-center gap-1.5 px-2.5 h-7 rounded-full",
                  "border text-[12px] transition-colors",
                  active
                    ? "bg-[var(--active)] border-border-strong text-text font-medium"
                    : "bg-transparent border-border text-text-2 hover:bg-[var(--hover)]",
                )}
              >
                <span>{f.label}</span>
                <span className="font-mono text-[10.5px] text-muted-2">
                  {count}
                </span>
              </button>
            );
          })}
        </div>
      ) : null}
      <CardBodyFlush>
        {queue.isLoading ? (
          <div className="px-4 py-6">
            <LoadingState label="Loading…" />
          </div>
        ) : queue.isError ? (
          <div className="px-4 py-6">
            <ErrorState
              title="Failed to load optimization queue"
              description={(queue.error as Error)?.message}
            />
          </div>
        ) : !queue.data || queue.data.length === 0 ? (
          <div className="px-4 py-6">
            <EmptyState
              icon="optimize"
              title="Queue is empty"
              description="Rules with a queue_optimization action populate this list."
            />
          </div>
        ) : filtered.length === 0 ? (
          <div className="px-4 py-6">
            <EmptyState
              icon="optimize"
              title={`No ${filter} items`}
              description="Switch the filter back to All to see other items in the queue."
            />
          </div>
        ) : (
          filtered.map((item) => (
            <OptimizationQueueRow key={item.id} item={item} />
          ))
        )}
      </CardBodyFlush>
    </Card>
  );
}
