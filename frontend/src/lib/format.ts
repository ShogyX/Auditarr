/** Number / size / time formatters, ported 1:1 from the original UI. */

export const fmtNum = (n: number | null | undefined): string => (n ?? 0).toLocaleString();

export const fmtBytes = (n: number | null | undefined): string => {
  if (n == null) return "—";
  const u = ["B", "KB", "MB", "GB", "TB", "PB"];
  let v = n;
  let i = 0;
  while (v >= 1024 && i < u.length - 1) {
    v /= 1024;
    i += 1;
  }
  return `${v.toFixed(i ? 1 : 0)} ${u[i]}`;
};

export const fmtTB = (n: number): string => `${n.toFixed(1)} TB`;

export const fmtDur = (s: number | null | undefined): string => {
  if (s == null) return "—";
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const sec = Math.floor(s % 60);
  if (h) return `${h}h ${m}m`;
  if (m) return `${m}m ${sec}s`;
  return `${sec}s`;
};

/** ``2026-05-29`` from an ISO timestamp, or null when unparseable. */
function fmtShortDate(raw: string | null | undefined): string | null {
  if (!raw) return null;
  const d = new Date(raw);
  if (Number.isNaN(d.getTime())) return null;
  return d.toISOString().slice(0, 10);
}

/**
 * Build-identity label for the sidebar version chip. When the build is
 * commit-stamped, returns the short SHA + commit date (e.g.
 * ``"5b06307 · 2026-05-29"``) plus a full-detail tooltip; otherwise it
 * falls back to the image-stamped version string. A ``commitSha`` of
 * ``"unknown"`` / empty counts as un-stamped.
 */
export function formatBuildLabel(opts: {
  appVersion?: string | null;
  sdkVersion?: string | null;
  commitSha?: string | null;
  commitDate?: string | null;
}): { label: string; title: string } {
  const rawVersion = (opts.appVersion || opts.sdkVersion || "").trim();
  const versionLabel = rawVersion
    ? rawVersion.startsWith("v")
      ? rawVersion
      : `v${rawVersion}`
    : "";
  const sha = (opts.commitSha || "").trim();
  const hasSha = sha.length > 0 && sha.toLowerCase() !== "unknown";
  const date = fmtShortDate(opts.commitDate);

  if (hasSha) {
    const short = sha.slice(0, 7);
    const label = date ? `${short} · ${date}` : short;
    const title = [versionLabel, sha, date].filter(Boolean).join(" · ");
    return { label, title: title || label };
  }
  return {
    label: versionLabel || "—",
    title: versionLabel
      ? `${versionLabel} · build commit not stamped`
      : "Version unknown",
  };
}

/** Compact relative-time formatter ("22s ago", "4m ago", "2h ago",
 *  "yesterday", "3d ago"). Returns ``—`` for null inputs. Output
 *  matches the design package's stat-tile vocabulary. */
export const fmtAgo = (input: Date | string | number | null | undefined): string => {
  if (input == null) return "—";
  const ts = input instanceof Date ? input.getTime() : new Date(input).getTime();
  if (Number.isNaN(ts)) return "—";
  const sec = Math.max(0, Math.round((Date.now() - ts) / 1000));
  if (sec < 60) return `${sec}s ago`;
  if (sec < 3600) return `${Math.floor(sec / 60)}m ago`;
  if (sec < 86400) return `${Math.floor(sec / 3600)}h ago`;
  if (sec < 172800) return "yesterday";
  return `${Math.floor(sec / 86400)}d ago`;
};

/** Map a severity key (or arbitrary string) to its CSS class.
 *
 * Stage 02 — every entry in the canonical ``SEVERITY_KEYS`` set
 * (``ok info warn high error crit``) must map to a ``sev-*`` class,
 * so the Files-table severity Pill paints with the same colour as
 * the matching swatch on the scope bar (which uses
 * ``var(--sev-<key>)`` directly). Before this stage the bare
 * ``crit`` key fell through to ``sev ?? sev`` and rendered the bare
 * class string ``crit`` which doesn't exist — so the pill picked
 * up no colour at all.
 */
export const sevToClass: Record<string, string> = {
  ok: "sev-ok",
  info: "sev-info",
  warning: "sev-warn",
  warn: "sev-warn",
  high: "sev-high",
  high_bitrate: "sev-warn",
  possible_transcode: "sev-warn",
  always_transcode: "sev-high",
  missing_subtitles: "sev-warn",
  unplayable: "sev-error",
  error: "sev-error",
  corrupt: "sev-error",
  crit: "sev-crit",
  critical: "sev-crit",
  possible_malicious: "sev-crit",
};
