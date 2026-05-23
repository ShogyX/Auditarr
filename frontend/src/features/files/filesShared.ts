/**
 * Stage 3 — Files feature shared module.
 *
 * Single source of truth for the small constants and type aliases that
 * used to live inline in ``FilesPage.tsx``. Extracted so every sub-
 * component imports the same vocabulary instead of redeclaring it.
 *
 * Nothing here is operational state — these are static contracts that
 * shape the filter UI and severity scope.
 */

export const CATEGORY_OPTIONS = [
  { value: "", label: "All categories" },
  { value: "media", label: "Media" },
  { value: "subtitle", label: "Subtitles" },
  { value: "image", label: "Images" },
  { value: "metadata", label: "Metadata" },
  { value: "junk", label: "Junk" },
  { value: "unknown", label: "Unknown" },
] as const;

export const SEVERITY_KEYS = [
  "ok",
  "info",
  "warn",
  "high",
  "error",
  "crit",
] as const;

export type SeverityKey = (typeof SEVERITY_KEYS)[number];
export type ScopeMode = "all" | "media" | "non-media";
// ``QuarantineView`` lived here pre-Stage-05; the quarantine
// workflow is gone (Section A.0 of the v1.7 addendum).

export const SEVERITY_META: Record<
  SeverityKey,
  { label: string; scope: "all" | "media" | "non-media"; color: string }
> = {
  ok: { label: "OK", scope: "all", color: "sev-ok" },
  info: { label: "Info", scope: "non-media", color: "sev-info" },
  warn: { label: "Warning", scope: "media", color: "sev-warn" },
  high: { label: "High", scope: "media", color: "sev-high" },
  error: { label: "Error", scope: "media", color: "sev-error" },
  crit: { label: "Critical", scope: "all", color: "sev-crit" },
};

/** Stage 37 — per-category tint for the Files-page Category
 *  column. Each category renders with its own foreground +
 *  faint background so a sweep of a column visually reads as a
 *  histogram (media / subtitle / image / metadata / junk).
 *
 *  Colors are pulled from the design system's token palette but
 *  rendered inline because the Pill primitive only supports the
 *  ``sev`` vocabulary natively. Values match WCAG-AA on both
 *  light and dark backgrounds — the swatches use color-mix to
 *  derive a subtle background tint from the foreground hue. */
export const CATEGORY_COLORS: Record<string, { fg: string; bg: string }> = {
  media: {
    fg: "var(--accent)",
    bg: "color-mix(in oklab, var(--accent) 15%, transparent)",
  },
  subtitle: {
    fg: "var(--sev-info)",
    bg: "color-mix(in oklab, var(--sev-info) 15%, transparent)",
  },
  image: {
    fg: "var(--sev-warn)",
    bg: "color-mix(in oklab, var(--sev-warn) 15%, transparent)",
  },
  metadata: {
    fg: "#c084fc",
    bg: "color-mix(in oklab, #c084fc 18%, transparent)",
  },
  junk: {
    fg: "var(--sev-error)",
    bg: "color-mix(in oklab, var(--sev-error) 15%, transparent)",
  },
  unknown: {
    fg: "var(--muted)",
    bg: "color-mix(in oklab, var(--muted) 18%, transparent)",
  },
};

export function categoryColor(value: string): { fg: string; bg: string } {
  return (
    CATEGORY_COLORS[value] ?? {
      fg: "var(--text-2)",
      bg: "color-mix(in oklab, var(--text-2) 12%, transparent)",
    }
  );
}
