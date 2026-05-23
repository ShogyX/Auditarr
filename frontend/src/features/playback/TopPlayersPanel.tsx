/**
 * Stage 20 — Top players panel for the Playback report.
 *
 * Matches the new design's right-rail card on /playback:
 *
 *   ┌───────────────────────────────┐
 *   │  Top players       last 7d    │
 *   │                                │
 *   │  Living room Chromecast        │
 *   │  direct play 6 · transcode 47  │
 *   │                            47  │
 *   │                                │
 *   │  Bedroom Apple TV              │
 *   │  direct play 12 · transcode 12 │
 *   │                            12  │
 *   │  …                             │
 *   └───────────────────────────────┘
 *
 * The backend doesn't yet expose per-device labelled aggregates
 * ("Mom's MacBook"); we group the device matrix by ``device_kind``
 * (e.g. ``chromecast``, ``apple_tv``, ``ipad``) and surface the
 * top-5 by total play volume. Once the backend grows a labelled
 * device endpoint we can swap the data source without changing
 * the card.
 */

import { useMemo } from "react";

import { Card, CardBody, CardHead } from "@/components/ui/Card";
import {
  EmptyState,
  ErrorState,
  LoadingState,
} from "@/components/ui/States";
import { useDeviceMatrix } from "@/hooks/usePlayback";
import { fmtNum } from "@/lib/format";

interface PlayerRow {
  kind: string;
  label: string;
  total: number;
  transcode: number;
  direct: number;
}

/** Pretty-print a device_kind slug from the backend. The cells are
 *  reported as ``chromecast``, ``apple_tv``, ``smart_tv``, etc.
 *  Title-case + a few brand-specific overrides cover the design's
 *  example labels (Chromecast / Apple TV / iPad / MacBook). */
function labelFor(kind: string): string {
  const map: Record<string, string> = {
    chromecast: "Chromecast",
    apple_tv: "Apple TV",
    appletv: "Apple TV",
    ipad: "iPad",
    iphone: "iPhone",
    android: "Android",
    android_tv: "Android TV",
    androidtv: "Android TV",
    fire_tv: "Fire TV",
    firetv: "Fire TV",
    roku: "Roku",
    smart_tv: "Smart TV",
    smarttv: "Smart TV",
    macbook: "MacBook",
    mac: "Mac",
    windows: "Windows",
    web: "Web",
    chrome: "Chrome",
    safari: "Safari",
    firefox: "Firefox",
    edge: "Edge",
    unknown: "Unknown",
  };
  if (map[kind]) return map[kind];
  return kind
    .split(/[_\s-]+/)
    .map((p) => (p ? p[0]!.toUpperCase() + p.slice(1) : p))
    .join(" ");
}

export function TopPlayersPanel() {
  const matrix = useDeviceMatrix({ days: 30 });

  const rows: PlayerRow[] = useMemo(() => {
    const byKind = new Map<string, PlayerRow>();
    for (const cell of matrix.data?.cells ?? []) {
      const r =
        byKind.get(cell.device_kind) ??
        ({
          kind: cell.device_kind,
          label: labelFor(cell.device_kind),
          total: 0,
          transcode: 0,
          direct: 0,
        } as PlayerRow);
      r.total += cell.count;
      if (cell.decision === "transcode") r.transcode += cell.count;
      else if (
        cell.decision === "direct_play" ||
        cell.decision === "direct_stream"
      ) {
        r.direct += cell.count;
      }
      byKind.set(cell.device_kind, r);
    }
    return Array.from(byKind.values())
      .sort((a, b) => b.total - a.total)
      // Stage 30 — surface 8 rows instead of 5 since the panel grew
      // taller / wider; operators get more signal per page.
      .slice(0, 8);
  }, [matrix.data]);

  return (
    <Card>
      <CardHead title="Top players" subtitle="last 30d" />
      <CardBody style={{ padding: 0 }}>
        {matrix.isLoading ? (
          <div style={{ padding: 16 }}>
            <LoadingState label="Loading players…" />
          </div>
        ) : matrix.isError ? (
          <div style={{ padding: 16 }}>
            <ErrorState
              title="Failed to load device matrix"
              description={(matrix.error as Error)?.message}
            />
          </div>
        ) : rows.length === 0 ? (
          <div style={{ padding: 16 }}>
            <EmptyState
              icon="play"
              title="No playback yet"
              description="Plex / Jellyfin haven't reported any sessions in the last 30 days."
            />
          </div>
        ) : (
          <ul style={{ listStyle: "none", margin: 0, padding: 0 }}>
            {rows.map((r) => (
              <li
                key={r.kind}
                style={{
                  display: "flex",
                  alignItems: "center",
                  gap: 12,
                  // Stage 30 — taller rows + bigger labels so the
                  // panel reads at a glance.
                  padding: "16px 18px",
                  borderBottom: "1px solid var(--border)",
                }}
              >
                <div style={{ minWidth: 0, flex: 1 }}>
                  <div
                    style={{
                      fontSize: 15,
                      fontWeight: 600,
                      color: "var(--text)",
                      whiteSpace: "nowrap",
                      overflow: "hidden",
                      textOverflow: "ellipsis",
                    }}
                  >
                    {r.label}
                  </div>
                  <div
                    style={{
                      fontSize: 12.5,
                      color: "var(--muted)",
                      fontFamily: "var(--font-mono)",
                      marginTop: 4,
                    }}
                  >
                    direct play {fmtNum(r.direct)} · transcode{" "}
                    {fmtNum(r.transcode)}
                  </div>
                </div>
                <div
                  style={{
                    // Stage 30 — bigger counter so the operator
                    // can read it across the room.
                    fontSize: 18,
                    fontWeight: 600,
                    color: r.transcode > 0 ? "var(--sev-warn)" : "var(--text-2)",
                    fontVariantNumeric: "tabular-nums",
                    whiteSpace: "nowrap",
                    textAlign: "right",
                  }}
                  title={`${fmtNum(r.transcode)} transcodes`}
                >
                  {fmtNum(r.transcode)}
                  <div
                    style={{
                      fontSize: 11.5,
                      color: "var(--muted-2)",
                      fontWeight: 400,
                      textTransform: "uppercase",
                      letterSpacing: "0.04em",
                      marginTop: 2,
                    }}
                  >
                    transcodes
                  </div>
                </div>
              </li>
            ))}
          </ul>
        )}
      </CardBody>
    </Card>
  );
}
