/**
 * Stage 5 / Stage 35 — Optimization queue page.
 *
 * Stage 35 retitles the page to "Optimization queue" + descriptive
 * subtitle ("ffmpeg-driven re-encodes for files flagged by your
 * rules. Originals are kept as .bak unless you say otherwise."),
 * adds a Pause/Resume worker toggle next to Run-next, and slots a
 * Suggested-candidates table between the pulse strip and the
 * jobs queue. PlaybackStatsCard remains so the operator's
 * "what's hot" insights ride along — Stage 30's improvements
 * (filename + facet line, clickable stat tiles) carry through
 * because we mount the same component.
 */

import { useMemo, useState } from "react";

import { PageHeader } from "@/components/shell/PageHeader";
import { Button } from "@/components/ui/Button";
import { Icon } from "@/components/ui/Icon";
import { useHelpKey } from "@/hooks/useHelpKey";
import {
  useRuntimeSettings,
  useSetRuntimeOverride,
} from "@/hooks/useRuntimeSettings";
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
import { SuggestedCandidatesCard } from "./SuggestedCandidatesCard";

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

  // Stage 35 — worker pause/resume binds to the new
  // ``optimization_worker_paused`` runtime flag.
  const runtime = useRuntimeSettings();
  const setOverride = useSetRuntimeOverride();
  const workerPaused = useMemo(() => {
    const field = runtime.fields.find(
      (f) => f.key === "optimization_worker_paused",
    );
    return Boolean(field?.value ?? false);
  }, [runtime.fields]);

  const activeCount = useMemo(
    () =>
      queue.data?.filter(
        (i) => i.status === "queued" || i.status === "running",
      ).length ?? 0,
    [queue.data],
  );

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
        title="Optimization queue"
        sub="ffmpeg-driven re-encodes for files flagged by your rules. Originals are kept as .bak unless you say otherwise."
        helpKey="optimization.overview"
        actions={
          <>
            <Button
              size="sm"
              variant="ghost"
              onClick={() =>
                setOverride.mutate({
                  key: "optimization_worker_paused",
                  value: !workerPaused,
                })
              }
              disabled={setOverride.isPending}
              title={
                workerPaused
                  ? "Resume the worker — queued items will start running again"
                  : "Pause the worker — queued items wait, in-flight encodes finish"
              }
            >
              <Icon name={workerPaused ? "play" : "pause"} size={12} />
              <span className="ml-1">
                {workerPaused ? "Resume worker" : "Pause worker"}
              </span>
            </Button>
            <Button
              size="sm"
              variant="ghost"
              onClick={() => runNext.mutate()}
              disabled={
                runNext.isPending || activeCount === 0 || workerPaused
              }
              title={
                workerPaused
                  ? "Worker is paused"
                  : "Run the next queued item synchronously"
              }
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

        {/* Stage 35 — order: Suggested candidates → playback
            insights → Jobs queue → Profiles. The candidates table
            sits up top because it tells the operator "here's what
            to queue next" before they hit Run-next. */}
        <SuggestedCandidatesCard />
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
