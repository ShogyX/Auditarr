/**
 * Stage 32 — Per-kind brand SVG icons for integration tiles.
 *
 * These are hand-drawn glyphs INSPIRED by each provider's brand
 * identity rather than verbatim brand SVGs — that lets the icons
 * recolour cleanly with the tile's accent and stay legible at the
 * 28px size they render at. Each icon lives inside a 24×24
 * viewBox so swatch + foreground share the same coordinate system.
 *
 * The Plex / Jellyfin / Discord / Slack / qBittorrent glyphs do
 * mirror their simple-icons paths since those marks are
 * distinctive enough to justify the verbatim shape; Sonarr /
 * Radarr / Bazarr / Prowlarr / Tdarr use stylised symbols (TV +
 * antenna, film reel, subtitle bars, magnifier, arrow-in-shield)
 * that read as the brand's domain at a glance without IP
 * concerns.
 */

import type { ReactNode } from "react";

interface IconProps {
  size?: number;
  className?: string;
  color?: string;
}

function wrap(child: ReactNode, p: IconProps): ReactNode {
  const { size = 24, className, color = "currentColor" } = p;
  return (
    <svg
      xmlns="http://www.w3.org/2000/svg"
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill={color}
      className={className}
      aria-hidden="true"
    >
      {child}
    </svg>
  );
}

export function PlexIcon(p: IconProps): ReactNode {
  return wrap(
    <path d="M11.643 2H4.36l7.28 10L4.36 22h7.282l7.28-10z" />,
    p,
  );
}

export function JellyfinIcon(p: IconProps): ReactNode {
  return wrap(
    <>
      <path d="M12 .002C8.826.002 1.398 13.286 1.5 15.512 1.6 17.74 5.482 18.5 12 18.5c6.518 0 10.4-.76 10.5-2.988C22.602 13.286 15.174.002 12 .002zm-.002 6.205c1.505 0 5.022 6.298 4.975 7.355C16.926 14.62 14.083 15 12 15c-2.084 0-4.927-.38-4.974-1.438-.046-1.057 3.471-7.355 4.972-7.355z" />
      <path d="M5 20h14v2H5z" opacity="0.5" />
    </>,
    p,
  );
}

export function EmbyIcon(p: IconProps): ReactNode {
  return wrap(
    <>
      <path d="M12 2 4 7v10l8 5 8-5V7zm0 3.2 5.5 3.5v6.6L12 18.8 6.5 15.3V8.7z" />
      <path d="M9.5 9.5v5l4.5-2.5z" />
    </>,
    p,
  );
}

export function SonarrIcon(p: IconProps): ReactNode {
  // TV body + antenna mast + central play wedge — reads as
  // "scheduled television" at small sizes.
  return wrap(
    <>
      <path
        d="M2 9h20v11a1 1 0 0 1-1 1H3a1 1 0 0 1-1-1Z"
      />
      <path
        d="M5 4l7 4 7-4"
        stroke="currentColor"
        strokeWidth="1.6"
        fill="none"
        strokeLinecap="round"
      />
      <polygon
        points="10.5,12.5 10.5,17.5 15.5,15"
        fill="#fff"
      />
    </>,
    p,
  );
}

export function RadarrIcon(p: IconProps): ReactNode {
  // Film reel — outer circle, inner sprocket holes, central
  // play wedge. Reads as "movie reel" at small sizes.
  return wrap(
    <>
      <circle cx="12" cy="12" r="9.5" />
      <circle cx="12" cy="12" r="3" fill="#1a1a1a" />
      <circle cx="12" cy="5.5" r="1.4" fill="#1a1a1a" />
      <circle cx="12" cy="18.5" r="1.4" fill="#1a1a1a" />
      <circle cx="5.5" cy="12" r="1.4" fill="#1a1a1a" />
      <circle cx="18.5" cy="12" r="1.4" fill="#1a1a1a" />
      <polygon
        points="10.7,10.5 10.7,13.5 13.3,12"
        fill="currentColor"
      />
    </>,
    p,
  );
}

export function BazarrIcon(p: IconProps): ReactNode {
  return wrap(
    <>
      <rect x="3" y="6" width="18" height="12" rx="2" />
      <path d="M6 10h4v1H6zm0 3h7v1H6zm9 0h3v1h-3z" fill="#1a1a1a" />
    </>,
    p,
  );
}

export function TdarrIcon(p: IconProps): ReactNode {
  return wrap(
    <>
      <path d="M3 12 12 3l9 9-9 9z" />
      <path d="M9 12h6m-3-3v6" stroke="#fff" strokeWidth="1.5" fill="none" />
    </>,
    p,
  );
}

export function VirusTotalIcon(p: IconProps): ReactNode {
  return wrap(
    <>
      <path d="M12 2 4 6v6c0 5 3.4 9.7 8 10 4.6-.3 8-5 8-10V6z" />
      <path d="m9 12 2 2 4-4" stroke="#fff" strokeWidth="1.5" fill="none" />
    </>,
    p,
  );
}

export function ProwlarrIcon(p: IconProps): ReactNode {
  return wrap(
    <>
      <circle cx="12" cy="10" r="7" />
      <path d="M17 15 22 22m-10-5v5" stroke="currentColor" strokeWidth="1.8" fill="none" />
    </>,
    p,
  );
}

export function QBittorrentIcon(p: IconProps): ReactNode {
  return wrap(
    <>
      <circle cx="12" cy="12" r="10" />
      <path d="M12 6v8m0 0 3-3m-3 3-3-3" stroke="#fff" strokeWidth="1.8" fill="none" />
    </>,
    p,
  );
}

export function WebhookIcon(p: IconProps): ReactNode {
  return wrap(
    <>
      <circle cx="6" cy="18" r="3" />
      <circle cx="18" cy="18" r="3" />
      <circle cx="12" cy="6" r="3" />
      <path d="m9 8 3 5m6 0L12 8m-6 8h12" stroke="currentColor" strokeWidth="1.5" fill="none" />
    </>,
    p,
  );
}

export function AiProviderIcon(p: IconProps): ReactNode {
  return wrap(
    <>
      <path d="M12 2 4 6v12l8 4 8-4V6z" />
      <path
        d="M8 10v4l4 2 4-2v-4l-4-2zm4 0 0 6"
        stroke="#fff"
        strokeWidth="1.2"
        fill="none"
      />
    </>,
    p,
  );
}

export function GenericIcon(p: IconProps): ReactNode {
  return wrap(
    <>
      <rect x="3" y="3" width="18" height="18" rx="3" />
      <path d="M8 8h8v2H8zm0 4h8v2H8zm0 4h5v2H8z" fill="#fff" />
    </>,
    p,
  );
}

/** Map an integration kind to its brand icon. Falls back to the
 *  generic glyph when we don't have a custom one. */
export function iconForKind(kind: string): (p: IconProps) => ReactNode {
  switch (kind) {
    case "plex":
      return PlexIcon;
    case "jellyfin":
      return JellyfinIcon;
    case "emby":
      return EmbyIcon;
    case "sonarr":
      return SonarrIcon;
    case "radarr":
      return RadarrIcon;
    case "bazarr":
      return BazarrIcon;
    case "tdarr":
      return TdarrIcon;
    case "virustotal":
      return VirusTotalIcon;
    case "prowlarr":
      return ProwlarrIcon;
    case "qbittorrent":
      return QBittorrentIcon;
    case "webhook":
      return WebhookIcon;
    case "ai-provider":
      return AiProviderIcon;
    default:
      return GenericIcon;
  }
}
