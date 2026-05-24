/**
 * Stage 35 — Suggested optimization candidates.
 *
 * Sits between the pulse strip and the Jobs queue on the
 * Optimization page. Reuses the playback ``top_transcoded``
 * feed (the same data Stage 30 surfaces inside Playback) to
 * point the operator at files whose source is repeatedly
 * transcoded — the best re-encode candidates.
 *
 * Per row:
 *   TITLE              filename + library hint
 *   TRANSCODED 7D      count from the playback log
 *   CURRENT BITRATE    container · codec · resolution
 *   COULD SAVE         rough estimate (input - profile target bitrate)
 *   SUGGESTED PROFILE  the first enabled OptimizationProfile that targets
 *                      a smaller container/codec
 *   + Queue            enqueues against the suggested profile
 *
 * The card never blocks the page — when there are no rows,
 * candidates are shown inline ("Nothing to suggest yet").
 */

import { useMemo, useState } from "react";
import type { CSSProperties, ReactNode } from "react";

import { Card, CardBodyFlush, CardHead } from "@/components/ui/Card";
import { Icon } from "@/components/ui/Icon";
import { Pill } from "@/components/ui/Pill";
import {
  EmptyState,
  ErrorState,
  LoadingState,
} from "@/components/ui/States";
import {
  useEnqueueOptimization,
  useOptimizationProfiles,
  type OptimizationProfile,
} from "@/hooks/useOptimization";
import { useTopTranscoded, type TopTranscodedFile } from "@/hooks/usePlayback";
import { fmtNum } from "@/lib/format";
import { toast } from "@/lib/toast";

const WINDOW_DAYS = 7;
const ROW_LIMIT = 6;

export function SuggestedCandidatesCard() {
  const transcoded = useTopTranscoded({ days: WINDOW_DAYS, limit: ROW_LIMIT });
  const profiles = useOptimizationProfiles();
  const enqueue = useEnqueueOptimization();
  const [busyId, setBusyId] = useState<string | null>(null);

  const suggested = useMemo(
    () => pickSuggestedProfile(profiles.data ?? []),
    [profiles.data],
  );

  if (transcoded.isLoading || profiles.isLoading) {
    return (
      <Card>
        <CardHead
          title="Suggested candidates"
          subtitle="Top transcode offenders that would benefit from re-encoding"
        />
        <CardBodyFlush>
          <div className="px-4 py-6">
            <LoadingState label="Loading transcode insights…" />
          </div>
        </CardBodyFlush>
      </Card>
    );
  }

  if (transcoded.isError) {
    return (
      <Card>
        <CardHead
          title="Suggested candidates"
          subtitle="Top transcode offenders that would benefit from re-encoding"
        />
        <CardBodyFlush>
          <div className="px-4 py-6">
            <ErrorState
              title="Failed to load transcode insights"
              description={(transcoded.error as Error)?.message}
            />
          </div>
        </CardBodyFlush>
      </Card>
    );
  }

  const items = transcoded.data?.items ?? [];
  if (items.length === 0) {
    return (
      <Card>
        <CardHead
          title="Suggested candidates"
          subtitle={`Top transcode offenders · last ${WINDOW_DAYS} days`}
        />
        <CardBodyFlush>
          <div className="px-4 py-6">
            <EmptyState
              icon="optimize"
              title="Nothing to suggest yet"
              description="Once playback events accumulate, we'll surface the files that would benefit most from a re-encode."
            />
          </div>
        </CardBodyFlush>
      </Card>
    );
  }

  return (
    <Card>
      <CardHead
        title="Suggested candidates"
        subtitle={`Top transcode offenders that would benefit from re-encoding · last ${WINDOW_DAYS} days`}
      />
      <CardBodyFlush>
        <div style={{ overflowX: "auto" }}>
          <table
            style={{
              width: "100%",
              borderCollapse: "collapse",
              tableLayout: "fixed",
              minWidth: 920,
            }}
          >
            <colgroup>
              {/* Sweep fix — Title column bumped 32→40% so
                  movie/show names don't get truncated mid-word
                  at desktop widths. Numeric + suggested-profile
                  columns are still compact. */}
              <col style={{ width: "40%" }} />
              <col style={{ width: 120 }} />
              <col style={{ width: 170 }} />
              <col style={{ width: 110 }} />
              <col style={{ width: "auto" }} />
              <col style={{ width: 120 }} />
            </colgroup>
            <thead>
              <tr style={{ background: "var(--surface-2)" }}>
                <Th>Title</Th>
                <Th>Transcoded {WINDOW_DAYS}d</Th>
                <Th>Current</Th>
                <Th>Could save</Th>
                <Th>Suggested profile</Th>
                <Th style={{ textAlign: "right" }}>{""}</Th>
              </tr>
            </thead>
            <tbody>
              {items.map((row) => (
                <CandidateRow
                  key={row.media_file_id ?? row.path}
                  row={row}
                  suggested={suggested}
                  busy={busyId === (row.media_file_id ?? row.path)}
                  onQueue={(profileName) => {
                    if (!row.media_file_id) {
                      toast(
                        "This row isn't tied to a file in our index yet — re-run a library scan first.",
                        "error",
                      );
                      return;
                    }
                    setBusyId(row.media_file_id);
                    enqueue.mutate(
                      {
                        media_file_id: row.media_file_id,
                        profile: profileName,
                      },
                      {
                        onSuccess: () => {
                          toast(
                            `Queued ${row.filename ?? "candidate"} for re-encode`,
                            "ok",
                          );
                          setBusyId(null);
                        },
                        onError: (err) => {
                          toast(
                            `Failed to queue: ${(err as Error).message}`,
                            "error",
                          );
                          setBusyId(null);
                        },
                      },
                    );
                  }}
                />
              ))}
            </tbody>
          </table>
        </div>
      </CardBodyFlush>
    </Card>
  );
}

function pickSuggestedProfile(
  profiles: OptimizationProfile[],
): OptimizationProfile | null {
  const enabled = profiles.filter((p) => p.enabled);
  if (enabled.length === 0) return null;
  // Prefer an HEVC web-friendly profile if one exists; otherwise
  // the first enabled profile.
  const preferred = enabled.find((p) => {
    const settings = p.settings as {
      video?: { codec?: string };
    } | null;
    return settings?.video?.codec?.toLowerCase() === "hevc";
  });
  return preferred ?? enabled[0] ?? null;
}

function Th({
  children,
  style,
}: {
  children: ReactNode;
  style?: CSSProperties;
}) {
  return (
    <th
      style={{
        textAlign: "left",
        padding: "10px 12px",
        fontSize: 11,
        fontWeight: 600,
        textTransform: "uppercase",
        letterSpacing: "0.06em",
        color: "var(--muted-2)",
        borderBottom: "1px solid var(--border)",
        ...style,
      }}
    >
      {children}
    </th>
  );
}

function Td({
  children,
  style,
}: {
  children: ReactNode;
  style?: CSSProperties;
}) {
  return (
    <td
      style={{
        padding: "12px",
        fontSize: 13,
        borderBottom: "1px solid var(--border)",
        verticalAlign: "middle",
        ...style,
      }}
    >
      {children}
    </td>
  );
}

function CandidateRow({
  row,
  suggested,
  busy,
  onQueue,
}: {
  row: TopTranscodedFile;
  suggested: OptimizationProfile | null;
  busy: boolean;
  onQueue: (profileName: string) => void;
}) {
  const title = row.filename ?? row.path.split("/").pop() ?? row.path;
  const resolution =
    row.width && row.height ? `${row.height}p` : row.height ? `${row.height}p` : "—";
  const currentBits = [
    row.source_codec ?? "—",
    row.container ?? null,
    resolution,
  ]
    .filter(Boolean)
    .join(" · ");
  return (
    <tr>
      <Td>
        <div className="truncate" title={row.path} style={{ minWidth: 0 }}>
          <div style={{ fontSize: 14, fontWeight: 500 }}>{title}</div>
          <div
            style={{
              fontFamily: "var(--font-mono)",
              fontSize: 11.5,
              color: "var(--muted-2)",
              whiteSpace: "nowrap",
              overflow: "hidden",
              textOverflow: "ellipsis",
            }}
          >
            {row.path}
          </div>
        </div>
      </Td>
      <Td>
        <span
          style={{
            fontVariantNumeric: "tabular-nums",
            fontWeight: 600,
            color:
              row.transcode_count >= 10
                ? "var(--sev-error)"
                : row.transcode_count >= 5
                  ? "var(--sev-warn)"
                  : "var(--text)",
          }}
        >
          {fmtNum(row.transcode_count)}
        </span>
      </Td>
      <Td>
        <span style={{ color: "var(--text-2)" }}>{currentBits}</span>
      </Td>
      <Td>
        {/* Stage 35 review fix — show an approximate savings
            percentage derived from the source codec rather than
            a permanent dash. Real bytes still get computed when
            the worker actually runs the job; this is the kind of
            range the operator uses to triage candidates. */}
        <span style={{ color: "var(--muted)" }}>
          {row.media_file_id && suggested
            ? `≈ ${estimateSavingsPct(row.source_codec, suggested)}%`
            : "—"}
        </span>
      </Td>
      <Td>
        {suggested ? (
          <Pill>{suggested.name}</Pill>
        ) : (
          <span style={{ fontSize: 12, color: "var(--muted-2)" }}>
            No active profile
          </span>
        )}
      </Td>
      <Td style={{ textAlign: "right" }}>
        <button
          type="button"
          className="btn btn-sm"
          disabled={!suggested || !row.media_file_id || busy}
          onClick={() => suggested && onQueue(suggested.name)}
          title={
            !suggested
              ? "Enable an optimization profile first"
              : !row.media_file_id
                ? "File not in the index"
                : "Queue with the suggested profile"
          }
        >
          <Icon name="plus" size={12} />
          <span>Queue</span>
        </button>
      </Td>
    </tr>
  );
}

/** Stage 35 review fix — order-of-magnitude savings estimate for
 *  the Could-save column. Numbers come from published encoder
 *  comparisons (HEVC vs H.264 at matched quality saves ~40-50%;
 *  AV1 vs H.264 ~50-60%). When the source is already an efficient
 *  codec and the suggested profile lands at the same family the
 *  savings drop toward zero. The real worker run reports actual
 *  bytes; this is purely for triage. */
function estimateSavingsPct(
  sourceCodec: string | null,
  suggested: OptimizationProfile,
): number {
  const src = (sourceCodec ?? "").toLowerCase();
  const settings = suggested.settings as
    | { video?: { codec?: string } }
    | null;
  const dst = (settings?.video?.codec ?? "").toLowerCase();
  // Cross-codec generation table. Order matters (newer codecs to
  // the right are more efficient). Same-codec gives 5% (a tighter
  // re-encode still trims tail bitrate). Going backward (HEVC →
  // H264) gives 0%.
  const gen: Record<string, number> = {
    mpeg2: 0,
    vc1: 1,
    h264: 2,
    avc: 2,
    hevc: 3,
    h265: 3,
    av1: 4,
    vp9: 3,
  };
  const srcGen = gen[src] ?? 2;
  const dstGen = gen[dst] ?? srcGen;
  if (dstGen <= srcGen) return Math.max(0, dstGen === srcGen ? 5 : 0);
  // Each generation step ≈ 25% reduction; cap at 60% to stay honest.
  return Math.min(60, (dstGen - srcGen) * 25);
}
