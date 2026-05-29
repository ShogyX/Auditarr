import type { CSSProperties, ReactNode } from "react";

import { cn } from "@/lib/cn";
import { Icon, type IconName } from "./Icon";

export function LoadingState({
  label = "Loading…",
  className,
}: {
  label?: string;
  className?: string;
}) {
  return (
    <div
      className={cn(
        "flex items-center justify-center gap-2 text-muted text-[12px] py-12",
        className,
      )}
    >
      <span className="inline-block h-3 w-3 rounded-full border-2 border-border-strong border-t-accent animate-spin" />
      {label}
    </div>
  );
}

/**
 * Skeleton — a single pulsing placeholder bar. Compose into row/card
 * skeletons so a loading view keeps the eventual layout's footprint
 * instead of collapsing to a centered spinner (which causes a jump
 * when the real content swaps in).
 */
export function Skeleton({
  className,
  style,
}: {
  className?: string;
  style?: CSSProperties;
}) {
  return (
    <div
      className={cn("rounded bg-surface-sunk animate-pulse", className)}
      style={style}
    />
  );
}

/**
 * TableSkeleton — N placeholder rows sized like a data table, so the
 * list keeps its height while the query is in flight. Use in place of
 * <LoadingState> inside a table card.
 */
export function TableSkeleton({
  rows = 6,
  label = "Loading…",
  className,
}: {
  rows?: number;
  label?: string;
  className?: string;
}) {
  return (
    <div
      className={cn("flex flex-col", className)}
      role="status"
      aria-busy="true"
      aria-label={label}
    >
      <span className="sr-only">{label}</span>
      {Array.from({ length: rows }).map((_, i) => (
        <div
          key={i}
          aria-hidden="true"
          className="flex items-center gap-3 px-4 py-3 border-b border-border last:border-b-0"
        >
          <Skeleton
            className="h-3.5"
            style={{ width: `${30 + ((i * 17) % 26)}%` }}
          />
          <Skeleton className="h-3.5 w-[14%]" />
          <Skeleton className="ml-auto h-3.5 w-16" />
        </div>
      ))}
    </div>
  );
}

/**
 * EmptyState — used when a query resolves with no rows.
 *
 *   variant="block" (default)
 *     The classic centered icon + title + description + action.
 *     Used inside Cards where the empty state is the *focus* of
 *     the operator's attention.
 *
 *   variant="strip"  (v1.9 UI/UX Sprint 2 — 5e)
 *     A single 32px row with an inline icon + one-line title +
 *     optional CTA. Used inside dashboard cards whose data is
 *     likely empty on a fresh install but where the card itself
 *     should NOT dominate the layout. ~5× shorter than the block
 *     variant.
 */
export type EmptyStateVariant = "block" | "strip";

export function EmptyState({
  icon = "info",
  title,
  description,
  action,
  variant = "block",
  className,
}: {
  icon?: IconName;
  title: string;
  description?: string;
  action?: ReactNode;
  variant?: EmptyStateVariant;
  className?: string;
}) {
  if (variant === "strip") {
    return (
      <div
        className={cn(
          "flex items-center gap-2 px-4 py-2 text-text-2",
          className,
        )}
      >
        <Icon name={icon} size={13} className="shrink-0 text-muted-2" />
        <span className="text-[12.5px] font-medium">{title}</span>
        {description ? (
          <span className="text-[11.5px] text-muted-2 truncate">
            — {description}
          </span>
        ) : null}
        {action ? <span className="ml-auto shrink-0">{action}</span> : null}
      </div>
    );
  }
  return (
    <div
      className={cn(
        "flex flex-col items-center text-center gap-2 py-14 px-6 text-text-2",
        className,
      )}
    >
      <div className="flex h-10 w-10 items-center justify-center rounded-full bg-surface-sunk text-muted">
        <Icon name={icon} size={18} />
      </div>
      <div className="text-[14px] font-semibold">{title}</div>
      {description ? <div className="text-[12px] text-muted max-w-sm">{description}</div> : null}
      {action}
    </div>
  );
}

export function ErrorState({
  title = "Something went wrong",
  description,
  action,
  className,
}: {
  title?: string;
  description?: string;
  action?: ReactNode;
  className?: string;
}) {
  return (
    <div className={cn("flex flex-col items-center text-center gap-2 py-14 px-6", className)}>
      <div className="flex h-10 w-10 items-center justify-center rounded-full bg-surface-sunk text-sev-error">
        <Icon name="x" size={18} />
      </div>
      <div className="text-[14px] font-semibold">{title}</div>
      {description ? <div className="text-[12px] text-muted max-w-sm">{description}</div> : null}
      {action}
    </div>
  );
}
