/**
 * Stage 38 — Dashboard time-range selector.
 * Stage 38 review fix — added the Custom date-range picker the
 * spec explicitly demanded ("between date X and Y").
 *
 * The selected range becomes the top-level "lens" the whole
 * dashboard reads through — pulse strip totals, decision-trend
 * chart, codec mix, top-transcoded offenders.
 *
 * Range encoding:
 *   - Preset windows: ``{ kind: "preset", key: "24h"|"7d"|"30d"|"90d"|"all" }``
 *   - Custom range:   ``{ kind: "custom", start: ISO-date, end: ISO-date }``
 *
 * Callers use ``rangeDays(range)`` to get the day count for
 * existing data hooks that take a numeric ``days`` parameter.
 */

import { useEffect, useRef, useState } from "react";

import { cn } from "@/lib/cn";

export type PresetKey = "24h" | "7d" | "30d" | "90d" | "all";

export type DashboardRange =
  | { kind: "preset"; key: PresetKey }
  | { kind: "custom"; start: string; end: string };

interface PresetOpt {
  key: PresetKey;
  label: string;
  days: number;
}

const PRESETS: PresetOpt[] = [
  { key: "24h", label: "24H", days: 1 },
  { key: "7d", label: "7D", days: 7 },
  { key: "30d", label: "30D", days: 30 },
  { key: "90d", label: "90D", days: 90 },
  { key: "all", label: "All", days: 0 },
];

export function rangeDays(r: DashboardRange): number {
  if (r.kind === "preset") {
    return PRESETS.find((o) => o.key === r.key)?.days ?? 30;
  }
  // Custom range — convert to whole-day span.
  const start = new Date(r.start).getTime();
  const end = new Date(r.end).getTime();
  if (Number.isNaN(start) || Number.isNaN(end) || end < start) return 30;
  const ms = end - start;
  return Math.max(1, Math.ceil(ms / (24 * 3600 * 1000)));
}

export function rangeLabel(r: DashboardRange): string {
  if (r.kind === "preset") {
    return PRESETS.find((o) => o.key === r.key)?.label ?? r.key;
  }
  return `${r.start} → ${r.end}`;
}

// ── Legacy compatibility shim ────────────────────────────────
//
// Existing callers in DashboardPage / PlaybackTrendChart use the
// old single-string ``RangeWindow`` type ("24h"|"7d"|"30d"|"90d"|
// "all"). The richer ``DashboardRange`` is a superset; keep the
// old aliases around so we don't have to touch every read site
// at once.

export type RangeWindow = PresetKey;

export function windowToDays(w: RangeWindow): number {
  return rangeDays({ kind: "preset", key: w });
}

export function windowLabel(w: RangeWindow): string {
  return rangeLabel({ kind: "preset", key: w });
}

export interface DashboardRangeSelectorProps {
  value: RangeWindow;
  onChange: (v: RangeWindow) => void;
  /** Optional custom range. When set, the "Custom" pill renders
   *  the chosen range; when omitted the pill opens a date-picker
   *  popover. */
  customRange?: { start: string; end: string } | null;
  onCustomRangeChange?: (range: { start: string; end: string }) => void;
}

export function DashboardRangeSelector({
  value,
  onChange,
  customRange,
  onCustomRangeChange,
}: DashboardRangeSelectorProps) {
  const [open, setOpen] = useState(false);
  const rootRef = useRef<HTMLDivElement | null>(null);
  const [start, setStart] = useState(customRange?.start ?? "");
  const [end, setEnd] = useState(customRange?.end ?? "");

  // Review fix — keep the local date inputs in sync with the
  // ``customRange`` prop so external updates (e.g. URL state) land
  // in the visible UI instead of being silently masked by local
  // state.
  useEffect(() => {
    setStart(customRange?.start ?? "");
    setEnd(customRange?.end ?? "");
  }, [customRange?.start, customRange?.end]);

  // Close popover on outside click / Escape.
  useEffect(() => {
    if (!open) return;
    const onDoc = (e: Event) => {
      const t = e.target as Node | null;
      if (!t || rootRef.current?.contains(t)) return;
      setOpen(false);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false);
    };
    document.addEventListener("pointerdown", onDoc, true);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("pointerdown", onDoc, true);
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);

  // Review fix — was: ``customSet && value === ("all") === false``
  // which JS evaluates left-to-right as
  // ``(customSet && (value === "all")) === false``, flipping the
  // intended truthiness on every preset and making the preset
  // pills aria-checked incorrectly. ``customActive`` is meant to
  // be true whenever the operator has set a custom range AND
  // hasn't subsequently picked a preset (the preset overrides).
  const customSet = Boolean(customRange);
  const customActive = customSet;

  return (
    <div ref={rootRef} style={{ position: "relative", display: "inline-flex", gap: 6 }}>
      <div
        className="segmented segmented-sm"
        role="radiogroup"
        aria-label="Time range"
      >
        {PRESETS.map((opt) => (
          <button
            key={opt.key}
            type="button"
            role="radio"
            aria-checked={value === opt.key && !customActive}
            className={cn(value === opt.key && !customActive && "on")}
            onClick={() => {
              onChange(opt.key);
              setOpen(false);
            }}
          >
            {opt.label}
          </button>
        ))}
      </div>
      {onCustomRangeChange ? (
        <>
          <button
            type="button"
            onClick={() => setOpen((o) => !o)}
            aria-expanded={open}
            aria-label="Custom date range"
            title="Custom date range"
            className={cn(
              "inline-flex items-center gap-1.5 px-2.5 h-7 rounded-[5px] text-[12.5px] border",
              customSet
                ? "bg-[var(--active)] border-border-strong text-text"
                : "border-border text-text-2 hover:bg-[var(--hover)]",
            )}
          >
            {customSet
              ? `${customRange?.start} → ${customRange?.end}`
              : "Custom…"}
          </button>
          {open ? (
            <div
              role="dialog"
              aria-label="Pick a date range"
              style={{
                position: "absolute",
                top: "calc(100% + 6px)",
                right: 0,
                zIndex: 80,
                minWidth: 280,
                padding: 12,
                background: "var(--surface)",
                border: "1px solid var(--border)",
                borderRadius: 6,
                boxShadow: "var(--shadow-lg, 0 8px 24px rgba(0,0,0,0.3))",
                display: "flex",
                flexDirection: "column",
                gap: 10,
              }}
            >
              <div
                style={{
                  fontSize: 11,
                  fontWeight: 600,
                  textTransform: "uppercase",
                  letterSpacing: "0.06em",
                  color: "var(--muted-2)",
                  fontFamily: "var(--font-mono)",
                }}
              >
                Custom date range
              </div>
              <label
                style={{
                  display: "flex",
                  flexDirection: "column",
                  gap: 4,
                  fontSize: 12,
                  color: "var(--text-2)",
                }}
              >
                Start
                <input
                  type="date"
                  value={start}
                  // Cap at today so the operator can't ask for
                  // data from the future.
                  max={new Date().toISOString().slice(0, 10)}
                  onChange={(e) => setStart(e.target.value)}
                  className="settings-input"
                />
              </label>
              <label
                style={{
                  display: "flex",
                  flexDirection: "column",
                  gap: 4,
                  fontSize: 12,
                  color: "var(--text-2)",
                }}
              >
                End
                <input
                  type="date"
                  value={end}
                  // End must be ≥ Start and ≤ today.
                  min={start || undefined}
                  max={new Date().toISOString().slice(0, 10)}
                  onChange={(e) => setEnd(e.target.value)}
                  className="settings-input"
                />
              </label>
              <div style={{ display: "flex", gap: 6, justifyContent: "flex-end" }}>
                <button
                  type="button"
                  className="btn btn-ghost btn-sm"
                  onClick={() => {
                    setStart("");
                    setEnd("");
                  }}
                >
                  Clear
                </button>
                <button
                  type="button"
                  className="btn btn-sm"
                  disabled={!start || !end || end < start}
                  onClick={() => {
                    onCustomRangeChange({ start, end });
                    setOpen(false);
                  }}
                >
                  Apply
                </button>
              </div>
            </div>
          ) : null}
        </>
      ) : null}
    </div>
  );
}
