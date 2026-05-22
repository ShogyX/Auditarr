/**
 * Design-package icon component.
 *
 * Mirrors the design system's `<I name="..." />` glyph map verbatim — 53
 * inline SVGs that render with currentColor. Distinct from the existing
 * `Icon` component (which uses lucide-react underneath) because the
 * design package's icons have hand-tuned 24×24 paths with specific
 * stroke widths the lucide set doesn't reproduce; we keep both to avoid
 * a tail of pixel-level visual regressions during the redesign port.
 *
 * The component intentionally falls back to an empty `<svg/>` for any
 * unknown name (matching the design package's default branch) rather
 * than throwing — a typo in JSX is a soft glitch, not a runtime crash.
 */
import type { CSSProperties } from "react";

export type IconName =
  | "gauge"
  | "folder"
  | "ruler"
  | "plug"
  | "spark"
  | "settings"
  | "search"
  | "bell"
  | "x"
  | "check"
  | "plus"
  | "arrow-r"
  | "arrow-up"
  | "arrow-dn"
  | "alert"
  | "info"
  | "tag"
  | "play"
  | "pause"
  | "refresh"
  | "menu"
  | "dot"
  | "filter"
  | "trash"
  | "globe"
  | "send"
  | "code"
  | "shield"
  | "key"
  | "ext"
  | "chev-r"
  | "chev-d"
  | "drag"
  | "moon"
  | "sun"
  | "logo"
  | "video"
  | "captions"
  | "doc"
  | "audit";

interface IconIProps {
  name: IconName;
  size?: number;
  stroke?: number;
  className?: string;
  style?: CSSProperties;
  "aria-hidden"?: boolean;
}

export function IconI({
  name,
  size = 16,
  stroke = 1.6,
  className,
  style,
  "aria-hidden": ariaHidden = true,
}: IconIProps) {
  const common = {
    width: size,
    height: size,
    viewBox: "0 0 24 24",
    fill: "none",
    stroke: "currentColor",
    strokeWidth: stroke,
    strokeLinecap: "round" as const,
    strokeLinejoin: "round" as const,
    className,
    style,
    "aria-hidden": ariaHidden,
  };

  switch (name) {
    case "gauge":
      return (
        <svg {...common}>
          <path d="M12 14l4-4" />
          <circle cx="12" cy="14" r="1.2" fill="currentColor" stroke="none" />
          <path d="M3 14a9 9 0 0118 0" />
          <path d="M3 14h2M21 14h-2M12 5v2" />
        </svg>
      );
    case "folder":
      return (
        <svg {...common}>
          <path d="M3 7a2 2 0 012-2h4l2 2h8a2 2 0 012 2v8a2 2 0 01-2 2H5a2 2 0 01-2-2V7z" />
        </svg>
      );
    case "ruler":
      return (
        <svg {...common}>
          <path d="M3 17l4 4 14-14-4-4L3 17z" />
          <path d="M7 11l2 2M10 8l2 2M13 5l2 2M5 14l2 2" />
        </svg>
      );
    case "plug":
      return (
        <svg {...common}>
          <path d="M9 7V3M15 7V3" />
          <path d="M7 7h10v4a5 5 0 01-10 0V7z" />
          <path d="M12 16v5" />
        </svg>
      );
    case "spark":
      return (
        <svg {...common}>
          <path d="M13 2L3 14h7l-1 8L21 10h-7l-1-8z" />
        </svg>
      );
    case "settings":
      return (
        <svg {...common}>
          <circle cx="12" cy="12" r="3" />
          <path d="M19.4 15a1.7 1.7 0 00.3 1.8l.1.1a2 2 0 11-2.8 2.8l-.1-.1a1.7 1.7 0 00-1.8-.3 1.7 1.7 0 00-1 1.5V21a2 2 0 01-4 0v-.1a1.7 1.7 0 00-1.1-1.5 1.7 1.7 0 00-1.8.3l-.1.1a2 2 0 11-2.8-2.8l.1-.1a1.7 1.7 0 00.3-1.8 1.7 1.7 0 00-1.5-1H3a2 2 0 010-4h.1a1.7 1.7 0 001.5-1.1 1.7 1.7 0 00-.3-1.8L4.2 4a2 2 0 112.8-2.8l.1.1a1.7 1.7 0 001.8.3H9a1.7 1.7 0 001-1.5V0" />
        </svg>
      );
    case "search":
      return (
        <svg {...common}>
          <circle cx="11" cy="11" r="7" />
          <path d="M21 21l-4.3-4.3" />
        </svg>
      );
    case "bell":
      return (
        <svg {...common}>
          <path d="M6 8a6 6 0 1112 0c0 7 3 9 3 9H3s3-2 3-9zM10 21a2 2 0 004 0" />
        </svg>
      );
    case "x":
      return (
        <svg {...common}>
          <path d="M18 6L6 18M6 6l12 12" />
        </svg>
      );
    case "check":
      return (
        <svg {...common}>
          <path d="M20 6L9 17l-5-5" />
        </svg>
      );
    case "plus":
      return (
        <svg {...common}>
          <path d="M12 5v14M5 12h14" />
        </svg>
      );
    case "arrow-r":
      return (
        <svg {...common}>
          <path d="M5 12h14M13 5l7 7-7 7" />
        </svg>
      );
    case "arrow-up":
      return (
        <svg {...common}>
          <path d="M7 14l5-5 5 5" />
        </svg>
      );
    case "arrow-dn":
      return (
        <svg {...common}>
          <path d="M7 10l5 5 5-5" />
        </svg>
      );
    case "alert":
      return (
        <svg {...common}>
          <path d="M10.3 3.7L1.8 18a2 2 0 001.7 3h17a2 2 0 001.7-3L13.7 3.7a2 2 0 00-3.4 0z" />
          <path d="M12 9v4M12 17h.01" />
        </svg>
      );
    case "info":
      return (
        <svg {...common}>
          <circle cx="12" cy="12" r="9" />
          <path d="M12 8h.01M11 12h1v5h1" />
        </svg>
      );
    case "tag":
      return (
        <svg {...common}>
          <path d="M20.6 13.4L13 21l-9-9V3h9l7.6 7.6a2 2 0 010 2.8z" />
          <circle cx="8" cy="8" r="1.5" fill="currentColor" stroke="none" />
        </svg>
      );
    case "play":
      return (
        <svg {...common}>
          <path d="M5 3l16 9-16 9V3z" fill="currentColor" />
        </svg>
      );
    case "pause":
      return (
        <svg {...common}>
          <rect x="6" y="4" width="4" height="16" rx="1" fill="currentColor" />
          <rect x="14" y="4" width="4" height="16" rx="1" fill="currentColor" />
        </svg>
      );
    case "refresh":
      return (
        <svg {...common}>
          <path d="M3 12a9 9 0 0115-6.7L21 8" />
          <path d="M21 3v5h-5" />
          <path d="M21 12a9 9 0 01-15 6.7L3 16" />
          <path d="M3 21v-5h5" />
        </svg>
      );
    case "menu":
      return (
        <svg {...common}>
          <path d="M4 6h16M4 12h16M4 18h16" />
        </svg>
      );
    case "dot":
      return (
        <svg {...common}>
          <circle cx="12" cy="12" r="4" fill="currentColor" stroke="none" />
        </svg>
      );
    case "filter":
      return (
        <svg {...common}>
          <path d="M3 5h18l-7 9v6l-4-2v-4L3 5z" />
        </svg>
      );
    case "trash":
      return (
        <svg {...common}>
          <path d="M3 6h18M8 6V4a2 2 0 012-2h4a2 2 0 012 2v2M19 6l-1 14a2 2 0 01-2 2H8a2 2 0 01-2-2L5 6" />
        </svg>
      );
    case "globe":
      return (
        <svg {...common}>
          <circle cx="12" cy="12" r="9" />
          <path d="M3 12h18M12 3a14 14 0 010 18M12 3a14 14 0 000 18" />
        </svg>
      );
    case "send":
      return (
        <svg {...common}>
          <path d="M22 2L11 13" />
          <path d="M22 2l-7 20-4-9-9-4 20-7z" />
        </svg>
      );
    case "code":
      return (
        <svg {...common}>
          <path d="M16 18l6-6-6-6M8 6l-6 6 6 6" />
        </svg>
      );
    case "shield":
      return (
        <svg {...common}>
          <path d="M12 22s8-3 8-10V5l-8-3-8 3v7c0 7 8 10 8 10z" />
        </svg>
      );
    case "key":
      return (
        <svg {...common}>
          <circle cx="8" cy="15" r="4" />
          <path d="M11 12l9-9M16 7l3 3" />
        </svg>
      );
    case "ext":
      return (
        <svg {...common}>
          <path d="M14 3h7v7M21 3l-9 9M19 13v6a2 2 0 01-2 2H5a2 2 0 01-2-2V7a2 2 0 012-2h6" />
        </svg>
      );
    case "chev-r":
      return (
        <svg {...common}>
          <path d="M9 6l6 6-6 6" />
        </svg>
      );
    case "chev-d":
      return (
        <svg {...common}>
          <path d="M6 9l6 6 6-6" />
        </svg>
      );
    case "drag":
      return (
        <svg {...common}>
          <circle cx="9" cy="6" r="1.4" fill="currentColor" />
          <circle cx="9" cy="12" r="1.4" fill="currentColor" />
          <circle cx="9" cy="18" r="1.4" fill="currentColor" />
          <circle cx="15" cy="6" r="1.4" fill="currentColor" />
          <circle cx="15" cy="12" r="1.4" fill="currentColor" />
          <circle cx="15" cy="18" r="1.4" fill="currentColor" />
        </svg>
      );
    case "moon":
      return (
        <svg {...common}>
          <path d="M21 12.8A9 9 0 1111.2 3a7 7 0 009.8 9.8z" />
        </svg>
      );
    case "sun":
      return (
        <svg {...common}>
          <circle cx="12" cy="12" r="4" />
          <path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4" />
        </svg>
      );
    case "logo":
      return (
        <svg {...common}>
          <path d="M4 16l4-8 4 5 3-3 5 6" />
          <circle cx="20" cy="6" r="2" fill="currentColor" />
        </svg>
      );
    case "video":
      return (
        <svg {...common}>
          <rect x="3" y="6" width="13" height="12" rx="2" />
          <path d="M16 10l5-3v10l-5-3z" fill="currentColor" />
        </svg>
      );
    case "captions":
      return (
        <svg {...common}>
          <rect x="3" y="5" width="18" height="14" rx="2" />
          <path d="M7 12h2M11 12h2M15 12h2M7 15h2M11 15h6" />
        </svg>
      );
    case "doc":
      return (
        <svg {...common}>
          <path d="M14 2H6a2 2 0 00-2 2v16a2 2 0 002 2h12a2 2 0 002-2V8l-6-6z" />
          <path d="M14 2v6h6" />
        </svg>
      );
    case "audit":
      return (
        <svg {...common}>
          <path d="M4 4h12l4 4v12a2 2 0 01-2 2H4a2 2 0 01-2-2V6a2 2 0 012-2z" />
          <path d="M16 4v4h4" />
          <path d="M7 13l2 2 4-4" />
        </svg>
      );
    default:
      return <svg {...common} />;
  }
}
