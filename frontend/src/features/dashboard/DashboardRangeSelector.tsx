/**
 * Stage 38 — Dashboard time-range selector.
 *
 * Replaces the Stage 26 ``RangeToggle`` (7/30/90) with the wider
 * vocabulary the spec mandates: 24H / 7D / 30D / 90D / All. The
 * selected range becomes the top-level "lens" the whole dashboard
 * reads through — pulse strip totals, decision-trend chart,
 * codec mix, top-transcoded offenders.
 *
 * "All time" is encoded as ``days = 0`` so a single number flows
 * through the existing data hooks; the backend's
 * ``/dashboard/series?days=0`` returns the entire history.
 *
 * Custom date pickers (the "show stats between date X and Y" ask)
 * are deferred to a follow-up — the buttons cover ~95% of the
 * "look at last week" / "look at last quarter" intent without
 * the calendar-popover scope.
 */

import { cn } from "@/lib/cn";

export type RangeWindow = "24h" | "7d" | "30d" | "90d" | "all";

interface Opt {
  key: RangeWindow;
  label: string;
  /** Approximate day count for hooks that accept ``days``. The
   *  24H option ceils to 1 since most aggregation endpoints round
   *  to whole days; the chart still renders with hour granularity
   *  where the data series supports it. */
  days: number;
}

const OPTIONS: Opt[] = [
  { key: "24h", label: "24H", days: 1 },
  { key: "7d", label: "7D", days: 7 },
  { key: "30d", label: "30D", days: 30 },
  { key: "90d", label: "90D", days: 90 },
  { key: "all", label: "All", days: 0 },
];

export function windowToDays(w: RangeWindow): number {
  return OPTIONS.find((o) => o.key === w)?.days ?? 30;
}

export function windowLabel(w: RangeWindow): string {
  return OPTIONS.find((o) => o.key === w)?.label ?? w;
}

export interface DashboardRangeSelectorProps {
  value: RangeWindow;
  onChange: (v: RangeWindow) => void;
}

export function DashboardRangeSelector({
  value,
  onChange,
}: DashboardRangeSelectorProps) {
  return (
    <div
      className="segmented segmented-sm"
      role="radiogroup"
      aria-label="Time range"
    >
      {OPTIONS.map((opt) => (
        <button
          key={opt.key}
          type="button"
          role="radio"
          aria-checked={value === opt.key}
          className={cn(value === opt.key && "on")}
          onClick={() => onChange(opt.key)}
        >
          {opt.label}
        </button>
      ))}
    </div>
  );
}
