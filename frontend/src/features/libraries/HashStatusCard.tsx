/**
 * v1.11 — Libraries → Hash status card.
 *
 * Surfaces the background SHA-256 hash worker's progress so the
 * operator can see at a glance:
 *
 *   - How many files have been hashed (a counter that tells them
 *     the worker is actually doing something).
 *   - How many are still pending (the worker queue depth — drains
 *     at ~60 files/min via the per-minute arq tick).
 *   - How many are omitted by policy (media-default; not in the
 *     ``hash_auto_extensions`` list and not classified ``unknown``).
 *     Without this counter, "no hash on most files" looks like a
 *     bug; the omitted bucket makes the policy decision visible.
 *   - How many are orphaned (the worker won't read what's not on
 *     disk).
 *
 * Refreshes via the ``useHashStatus`` query, which polls every 15s.
 */

import { Card, CardBody, CardHead } from "@/components/ui/Card";
import { EmptyState, LoadingState } from "@/components/ui/States";
import { useHashStatus } from "@/hooks/useExtensionRules";
import { fmtNum } from "@/lib/format";

export function HashStatusCard() {
  const data = useHashStatus();

  if (data.isLoading) {
    return (
      <Card>
        <CardHead title="Hash status" subtitle="Background SHA-256 worker" />
        <CardBody>
          <LoadingState label="Loading hash status…" />
        </CardBody>
      </Card>
    );
  }
  if (data.isError || !data.data) {
    return (
      <Card>
        <CardHead title="Hash status" subtitle="Background SHA-256 worker" />
        <CardBody>
          <EmptyState
            title="Couldn't load hash status"
            description={(data.error as Error | undefined)?.message}
          />
        </CardBody>
      </Card>
    );
  }

  const { hashed, pending, omitted, orphaned, configured_extensions } =
    data.data;
  // Percentage of eligible files (hashed + pending) that have a hash.
  // Excludes omitted + orphaned because those are intentionally not
  // worked on.
  const eligible = hashed + pending;
  const pct = eligible > 0 ? Math.floor((hashed / eligible) * 100) : 100;
  // ETA: pending ÷ 60/min, rounded up. 60 is HASH_BATCH_SIZE.
  const etaMinutes = Math.ceil(pending / 60);
  const etaLabel =
    pending === 0
      ? "drained"
      : etaMinutes <= 1
        ? "~1 min"
        : etaMinutes < 60
          ? `~${etaMinutes} min`
          : etaMinutes < 60 * 24
            ? `~${(etaMinutes / 60).toFixed(1)} h`
            : `~${(etaMinutes / (60 * 24)).toFixed(1)} days`;

  return (
    <Card>
      <CardHead
        title="Hash status"
        subtitle="Background SHA-256 worker (feeds VirusTotal)"
      />
      <CardBody>
        <div className="hash-status-grid">
          <Tile
            label="Hashed"
            value={fmtNum(hashed)}
            tone="ok"
            hint="Files the worker has read + fingerprinted."
          />
          <Tile
            label="Pending"
            value={fmtNum(pending)}
            tone={pending > 0 ? "info" : "muted"}
            hint={`Eligible but not yet hashed. Drains ~60/min — ETA ${etaLabel}.`}
          />
          <Tile
            label="Omitted by policy"
            value={fmtNum(omitted)}
            tone="muted"
            hint="Intentionally skipped: media / subtitle / image / metadata / junk files that aren't in the configured auto-hash extension list."
          />
          <Tile
            label="Orphaned"
            value={fmtNum(orphaned)}
            tone="muted"
            hint="Not on disk — the worker can't read them."
          />
        </div>

        <div className="hash-status-bar-row">
          <span className="hash-status-bar-label">
            {fmtNum(hashed)} / {fmtNum(eligible)} eligible files hashed · {pct}%
          </span>
          <div
            className="hash-status-bar"
            role="progressbar"
            aria-valuenow={pct}
            aria-valuemin={0}
            aria-valuemax={100}
          >
            <div
              className="hash-status-bar-fill"
              style={{ width: `${pct}%` }}
            />
          </div>
        </div>

        <p className="text-[12px] text-muted">
          Worker policy: auto-hash <em>unknown</em>-category files
          plus the{" "}
          <span className="font-mono">{configured_extensions.length}</span>{" "}
          extensions configured below ({" "}
          {configured_extensions.slice(0, 5).map((e) => (
            <span key={e} className="mono">
              .{e}
              {" "}
            </span>
          ))}
          {configured_extensions.length > 5 ? "…" : null}). Manual VT
          queue from /files hashes inline; the queue itself accepts only
          rows that already have a hash.
        </p>
      </CardBody>
    </Card>
  );
}

function Tile({
  label,
  value,
  tone,
  hint,
}: {
  label: string;
  value: string;
  tone: "ok" | "info" | "muted";
  hint: string;
}) {
  return (
    <div className="hash-tile" data-tone={tone} title={hint}>
      <div className="hash-tile-value">{value}</div>
      <div className="hash-tile-label">{label}</div>
    </div>
  );
}
