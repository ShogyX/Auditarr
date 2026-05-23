/**
 * Stage 38 — Dashboard playback trend chart.
 *
 * Replaces the inline ``PlaybackChart`` in DashboardPage with a
 * proper chart that has:
 *
 *   - Explicit X-axis (date / time labels along the bottom)
 *   - Explicit Y-axis (count labels along the left)
 *   - A toggle-pill bar across the top so the operator can pick
 *     which series to show (playbacks, transcodes, direct-play /
 *     direct-stream, etc.)
 *   - A "focus" button that opens the same chart in a Modal at
 *     full-screen size so trends are easier to read.
 *
 * Data shape matches what ``useDecisionTrend`` returns —
 * ``points: { day: ISO date, decision, count }``. Each unique
 * ``decision`` value gets its own series; the operator picks
 * which to display via the toggle pills.
 */

import { useMemo, useState } from "react";

import { Modal } from "@/components/ui/Modal";
import { Icon } from "@/components/ui/Icon";
import { fmtNum } from "@/lib/format";
import { cn } from "@/lib/cn";

interface Point {
  day: string;
  decision: string;
  count: number;
}

interface SeriesMeta {
  key: string;
  label: string;
  color: string;
  variant?: "bar" | "line";
}

const ALL_SERIES: SeriesMeta[] = [
  {
    key: "direct_play",
    label: "Direct play",
    color: "var(--sev-ok)",
    variant: "bar",
  },
  {
    key: "direct_stream",
    label: "Direct stream",
    color: "var(--sev-info)",
    variant: "bar",
  },
  {
    key: "transcode",
    label: "Transcodes",
    color: "var(--sev-error)",
    variant: "line",
  },
];

const DEFAULT_ENABLED: Record<string, boolean> = {
  direct_play: true,
  direct_stream: true,
  transcode: true,
};

export interface PlaybackTrendChartProps {
  points: Point[];
  isLoading: boolean;
  /** Label rendered top-right ("30 day window", "7 days", …). */
  windowLabel?: string;
}

export function PlaybackTrendChart({
  points,
  isLoading,
  windowLabel = "",
}: PlaybackTrendChartProps) {
  const [enabled, setEnabled] = useState<Record<string, boolean>>(
    DEFAULT_ENABLED,
  );
  const [focusOpen, setFocusOpen] = useState(false);

  return (
    <>
      <div
        style={{
          padding: "12px 16px 14px",
          display: "flex",
          flexDirection: "column",
          gap: 10,
        }}
      >
        <div
          style={{
            display: "flex",
            alignItems: "center",
            gap: 8,
            flexWrap: "wrap",
          }}
        >
          {ALL_SERIES.map((s) => (
            <SeriesPill
              key={s.key}
              series={s}
              on={enabled[s.key] !== false}
              onToggle={() =>
                setEnabled((prev) => ({
                  ...prev,
                  [s.key]: prev[s.key] === false,
                }))
              }
            />
          ))}
          <span
            style={{
              marginLeft: "auto",
              display: "inline-flex",
              gap: 10,
              alignItems: "center",
            }}
          >
            {windowLabel ? (
              <span
                className="mono"
                style={{ fontSize: 11.5, color: "var(--muted)" }}
              >
                {windowLabel}
              </span>
            ) : null}
            <button
              type="button"
              className="btn btn-ghost btn-sm"
              onClick={() => setFocusOpen(true)}
              title="Open the chart in focus mode"
              aria-label="Open chart focus mode"
            >
              <Icon name="arrow_up_right" size={11} />
              <span className="ml-1">Focus</span>
            </button>
          </span>
        </div>
        <ChartCanvas
          points={points}
          enabled={enabled}
          isLoading={isLoading}
          height={220}
        />
      </div>

      {focusOpen ? (
        <Modal
          open={focusOpen}
          onOpenChange={setFocusOpen}
          ariaLabel="Playback trend (focus)"
          size="lg"
        >
          <div style={{ padding: 20, display: "flex", flexDirection: "column", gap: 12 }}>
            <div
              style={{
                display: "flex",
                alignItems: "center",
                justifyContent: "space-between",
                gap: 8,
                flexWrap: "wrap",
              }}
            >
              <div>
                <div style={{ fontSize: 18, fontWeight: 600 }}>Playback trend</div>
                <div style={{ fontSize: 13, color: "var(--muted)", marginTop: 2 }}>
                  Toggle series to compare. {windowLabel}
                </div>
              </div>
              <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
                {ALL_SERIES.map((s) => (
                  <SeriesPill
                    key={s.key}
                    series={s}
                    on={enabled[s.key] !== false}
                    onToggle={() =>
                      setEnabled((prev) => ({
                        ...prev,
                        [s.key]: prev[s.key] === false,
                      }))
                    }
                  />
                ))}
              </div>
            </div>
            <ChartCanvas
              points={points}
              enabled={enabled}
              isLoading={isLoading}
              height={520}
            />
          </div>
        </Modal>
      ) : null}
    </>
  );
}

function SeriesPill({
  series,
  on,
  onToggle,
}: {
  series: SeriesMeta;
  on: boolean;
  onToggle: () => void;
}) {
  return (
    <button
      type="button"
      onClick={onToggle}
      aria-pressed={on}
      className={cn(
        "inline-flex items-center gap-1.5 px-2.5 h-7 rounded-full",
        "border text-[12px] transition-colors",
        on
          ? "border-border-strong bg-[var(--active)] text-text"
          : "border-border text-muted hover:bg-[var(--hover)]",
      )}
      title={
        on ? `Hide ${series.label}` : `Show ${series.label}`
      }
    >
      <span
        aria-hidden
        style={{
          width: 10,
          height: series.variant === "line" ? 2 : 10,
          background: series.color,
          borderRadius: series.variant === "line" ? 0 : 2,
        }}
      />
      {series.label}
    </button>
  );
}

function ChartCanvas({
  points,
  enabled,
  isLoading,
  height,
}: {
  points: Point[];
  enabled: Record<string, boolean>;
  isLoading: boolean;
  height: number;
}) {
  const data = useMemo(() => {
    const dayMap = new Map<string, Record<string, number>>();
    for (const p of points) {
      const bucket = dayMap.get(p.day) ?? {};
      bucket[p.decision] = (bucket[p.decision] ?? 0) + p.count;
      dayMap.set(p.day, bucket);
    }
    const sorted = Array.from(dayMap.entries()).sort((a, b) =>
      a[0].localeCompare(b[0]),
    );
    let max = 1;
    for (const [, bucket] of sorted) {
      let dayTotalStack = 0;
      for (const s of ALL_SERIES) {
        if (s.variant === "bar" && enabled[s.key] !== false) {
          dayTotalStack += bucket[s.key] ?? 0;
        }
      }
      if (dayTotalStack > max) max = dayTotalStack;
      for (const s of ALL_SERIES) {
        if (s.variant === "line" && enabled[s.key] !== false) {
          const v = bucket[s.key] ?? 0;
          if (v > max) max = v;
        }
      }
    }
    return { sorted, max };
  }, [points, enabled]);

  if (isLoading) {
    return (
      <div
        style={{
          height,
          display: "grid",
          placeItems: "center",
          color: "var(--muted)",
          fontSize: 13,
        }}
      >
        Loading…
      </div>
    );
  }
  if (data.sorted.length === 0) {
    return (
      <div
        style={{
          height,
          display: "grid",
          placeItems: "center",
          color: "var(--muted)",
          fontSize: 13,
        }}
      >
        No playback data in this window.
      </div>
    );
  }

  const width = 1000;
  const padLeft = 44;
  const padRight = 12;
  const padTop = 12;
  const padBottom = 32;
  const plotW = width - padLeft - padRight;
  const plotH = height - padTop - padBottom;
  const step = plotW / data.sorted.length;
  const barW = Math.max(2, step * 0.7);

  const yTicks = buildYTicks(data.max, 4);
  const xLabelStride = Math.max(1, Math.ceil(data.sorted.length / 7));

  return (
    <svg
      viewBox={`0 0 ${width} ${height}`}
      style={{ width: "100%", height }}
      role="img"
      aria-label="Playback decision trend"
    >
      {/* Y-axis gridlines + tick labels. */}
      {yTicks.map((t, i) => {
        const y = padTop + plotH - (t / data.max) * plotH;
        return (
          <g key={i}>
            <line
              x1={padLeft}
              y1={y}
              x2={width - padRight}
              y2={y}
              stroke="var(--border)"
              strokeWidth="1"
              strokeDasharray={i === 0 ? "0" : "2 4"}
            />
            <text
              x={padLeft - 6}
              y={y + 4}
              fontSize={10.5}
              textAnchor="end"
              fill="var(--muted-2)"
              fontFamily="var(--font-mono)"
            >
              {fmtNum(t)}
            </text>
          </g>
        );
      })}

      {/* Bars — stacked direct-play + direct-stream. */}
      {data.sorted.map(([day, bucket], i) => {
        const x = padLeft + i * step + (step - barW) / 2;
        let stackY = padTop + plotH;
        const layers: { fill: string; h: number; y: number }[] = [];
        for (const s of ALL_SERIES) {
          if (s.variant !== "bar" || enabled[s.key] === false) continue;
          const v = bucket[s.key] ?? 0;
          if (v <= 0) continue;
          const h = (v / data.max) * plotH;
          stackY -= h;
          layers.push({ fill: s.color, h, y: stackY });
        }
        return (
          <g key={day}>
            {layers.map((l, idx) => (
              <rect
                key={idx}
                x={x}
                y={l.y}
                width={barW}
                height={l.h}
                fill={l.fill}
                opacity={0.85}
              />
            ))}
          </g>
        );
      })}

      {/* Line(s) — transcodes overlaid. */}
      {ALL_SERIES.filter(
        (s) => s.variant === "line" && enabled[s.key] !== false,
      ).map((s) => {
        const d = data.sorted
          .map(([, bucket], i) => {
            const x = padLeft + i * step + step / 2;
            const v = bucket[s.key] ?? 0;
            const y = padTop + plotH - (v / data.max) * plotH;
            return `${i === 0 ? "M" : "L"}${x} ${y}`;
          })
          .join(" ");
        return (
          <path
            key={s.key}
            d={d}
            fill="none"
            stroke={s.color}
            strokeWidth="2"
            strokeLinecap="round"
            strokeLinejoin="round"
          />
        );
      })}

      {/* X-axis baseline. */}
      <line
        x1={padLeft}
        y1={padTop + plotH}
        x2={width - padRight}
        y2={padTop + plotH}
        stroke="var(--border-strong)"
        strokeWidth="1"
      />

      {/* X tick labels. */}
      {data.sorted.map(([day], i) => {
        if (i % xLabelStride !== 0) return null;
        const x = padLeft + i * step + step / 2;
        return (
          <text
            key={day}
            x={x}
            y={padTop + plotH + 16}
            fontSize={10.5}
            textAnchor="middle"
            fill="var(--muted-2)"
            fontFamily="var(--font-mono)"
          >
            {shortDate(day)}
          </text>
        );
      })}
    </svg>
  );
}

function buildYTicks(max: number, count: number): number[] {
  if (max <= 1) return [0, 1];
  const out: number[] = [];
  for (let i = 0; i <= count; i++) {
    out.push(Math.round((max * i) / count));
  }
  return out;
}

function shortDate(iso: string): string {
  // ``YYYY-MM-DD`` → ``M/D``.
  const [, m, d] = iso.split("-");
  if (!m || !d) return iso;
  return `${Number(m)}/${Number(d)}`;
}
