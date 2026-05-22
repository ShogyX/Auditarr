/**
 * Stage 5 — Optimization page (slim orchestrator).
 *
 * Composes:
 *   - ``PageHeader``                — title / sub / Run-next / New profile
 *   - ``OptimizationProfilesCard``  — profile list
 *   - ``OptimizationQueueCard``     — recent queue items
 *   - ``OptimizationProfileDialog`` — create / edit (Stage-1 Modal)
 *
 * Pre-Stage-5:  527 LOC
 * Post-Stage-5:  ~80 LOC (this file)
 *
 * Stage 5 also adopts the Stage-1 ``Modal`` primitive inside the
 * profile dialog. This is the first feature where Stage-1 primitive
 * adoption is *safe* (no tests pinning the previous DOM); the
 * Files and Rules features deferred adoption to "b" stages because
 * their existing tests pin specific contract that would invalidate.
 */

import { useMemo, useState } from "react";

import { PageHeader } from "@/components/shell/PageHeader";
import { Button } from "@/components/ui/Button";
import { Icon } from "@/components/ui/Icon";
import { useHelpKey } from "@/hooks/useHelpKey";
import { fmtBytes, fmtNum } from "@/lib/format";
import {
  useDeleteProfile,
  useOptimizationProfiles,
  useOptimizationQueueDetail,
  useRunNextOptimization,
  useUpdateProfile,
  type OptimizationProfile,
} from "@/hooks/useOptimization";

import { PlaybackStatsCard } from "@/features/playback/PlaybackStatsCard";

import { OptimizationProfileDialog } from "./OptimizationProfileDialog";
import { OptimizationProfilesCard } from "./OptimizationProfilesCard";
import { OptimizationQueueCard } from "./OptimizationQueueCard";

export function OptimizationPage() {
  useHelpKey("optimization.overview");

  const profiles = useOptimizationProfiles();
  const queue = useOptimizationQueueDetail({ limit: 50 });
  const runNext = useRunNextOptimization();
  const remove = useDeleteProfile();
  const update = useUpdateProfile();
  const [editing, setEditing] = useState<OptimizationProfile | "new" | null>(
    null,
  );

  const activeCount = useMemo(
    () =>
      queue.data?.filter(
        (i) => i.status === "queued" || i.status === "running",
      ).length ?? 0,
    [queue.data],
  );

  // Stage 17 — derive the four stat-tile numbers from the queue.
  // RUNNING / QUEUED come from the live statuses; DONE (24H) and
  // RECLAIMED (24H) walk finished items inside the rolling window.
  const stats = useMemo(() => {
    const rows = queue.data ?? [];
    const day = 24 * 3600 * 1000;
    const now = Date.now();
    let running = 0;
    let queued = 0;
    let done24 = 0;
    let reclaimed24 = 0;
    for (const i of rows) {
      if (i.status === "running") running += 1;
      else if (i.status === "queued") queued += 1;
      else if (i.status === "completed" || i.status === "done") {
        const fin = i.finished_at ? new Date(i.finished_at).getTime() : NaN;
        if (!Number.isNaN(fin) && now - fin <= day) {
          done24 += 1;
          if (i.original_size_bytes != null && i.optimized_size_bytes != null) {
            const saved = i.original_size_bytes - i.optimized_size_bytes;
            if (saved > 0) reclaimed24 += saved;
          }
        }
      }
    }
    return { running, queued, done24, reclaimed24 };
  }, [queue.data]);

  return (
    <>
      <PageHeader
        title="Optimization"
        sub="Transcoding profiles, the queue, and recent runs"
        helpKey="optimization.overview"
        actions={
          <>
            <Button
              size="sm"
              variant="ghost"
              onClick={() => runNext.mutate()}
              disabled={runNext.isPending || activeCount === 0}
              title="Run the next queued item synchronously"
            >
              <Icon name="play" size={12} />
              <span className="ml-1">
                {runNext.isPending ? "Running…" : "Run next"}
              </span>
            </Button>
            <Button
              size="sm"
              variant="primary"
              onClick={() => setEditing("new")}
            >
              <Icon name="plus" size={12} />
              <span className="ml-1">New profile</span>
            </Button>
          </>
        }
      />
      <div className="p-6 flex flex-col gap-6 max-w-7xl xl:max-w-none">
        {/* Stage 17 — top-of-page stat tile row from the design
            package's .pulse-strip vocabulary. RUNNING / QUEUED come
            from live statuses, DONE / RECLAIMED are 24h aggregates
            from completed queue items. */}
        <div
          className="pulse-strip"
          style={{ marginBottom: 0, gridTemplateColumns: "repeat(4, 1fr)" }}
        >
          <div className="pulse-cell">
            <div className="pulse-label">Running</div>
            <div
              className="pulse-value"
              style={{ color: stats.running > 0 ? "var(--accent)" : undefined }}
            >
              {fmtNum(stats.running)}
            </div>
          </div>
          <div className="pulse-cell">
            <div className="pulse-label">Queued</div>
            <div className="pulse-value">{fmtNum(stats.queued)}</div>
          </div>
          <div className="pulse-cell">
            <div className="pulse-label">Done (24h)</div>
            <div
              className="pulse-value"
              style={{ color: stats.done24 > 0 ? "var(--sev-ok)" : undefined }}
            >
              {fmtNum(stats.done24)}
            </div>
          </div>
          <div className="pulse-cell">
            <div className="pulse-label">Reclaimed (24h)</div>
            <div className="pulse-value">{fmtBytes(stats.reclaimed24)}</div>
          </div>
        </div>

        {/* Stage 17 — reordered to match the new design: Jobs
            (queue) sits above Profiles. PlaybackStatsCard stays
            between the stats tiles and the queue so operators
            planning the next optimization read "what's hot" before
            the queue itself (Stage 20 contract). */}
        <PlaybackStatsCard />
        <OptimizationQueueCard queue={queue} pageSize={50} />
        <OptimizationProfilesCard
          profiles={profiles}
          update={update}
          remove={remove}
          onEdit={setEditing}
        />
      </div>

      {editing ? (
        <OptimizationProfileDialog
          profile={editing === "new" ? null : editing}
          onClose={() => setEditing(null)}
        />
      ) : null}
    </>
  );
}
