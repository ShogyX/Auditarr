/**
 * Stage 33 — Per-kind brand SVG icons for notification channel
 * tiles. Mirrors ``integrationIcons.tsx``: each glyph is traced
 * into a 24×24 viewBox so it sits cleanly inside the coloured
 * tile swatch at any size.
 *
 * Kinds: email, webhook, discord, slack, apprise.
 *
 * Geometry sourced from each provider's open-source brand assets
 * (simple-icons) where available; email + webhook use generic
 * symbology that matches the rest of the design system.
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

export function EmailIcon(p: IconProps): ReactNode {
  return wrap(
    <>
      <path d="M3 6h18v12H3z" opacity="0.15" />
      <path
        d="M3 6h18v12H3zm2 1.5v9h14v-9l-7 5z"
        stroke="currentColor"
        strokeWidth="0"
      />
      <path d="m4 7 8 6 8-6" fill="none" stroke="#fff" strokeWidth="1.5" />
    </>,
    p,
  );
}

export function WebhookNotificationIcon(p: IconProps): ReactNode {
  return wrap(
    <>
      <circle cx="6" cy="18" r="3" />
      <circle cx="18" cy="18" r="3" />
      <circle cx="12" cy="6" r="3" />
      <path
        d="m9 8 3 5m6 0L12 8m-6 8h12"
        stroke="currentColor"
        strokeWidth="1.5"
        fill="none"
      />
    </>,
    p,
  );
}

export function DiscordIcon(p: IconProps): ReactNode {
  return wrap(
    <path d="M20.317 4.37a19.79 19.79 0 0 0-4.885-1.515.074.074 0 0 0-.079.037c-.211.375-.444.864-.608 1.249a18.288 18.288 0 0 0-5.487 0 12.6 12.6 0 0 0-.617-1.249.077.077 0 0 0-.079-.037A19.736 19.736 0 0 0 3.677 4.37a.07.07 0 0 0-.032.027C.533 9.046-.32 13.58.099 18.057a.082.082 0 0 0 .031.057 19.9 19.9 0 0 0 5.993 3.03.078.078 0 0 0 .084-.028 14.09 14.09 0 0 0 1.226-1.994.076.076 0 0 0-.041-.106 13.107 13.107 0 0 1-1.872-.892.077.077 0 0 1-.008-.128 10.2 10.2 0 0 0 .372-.292.074.074 0 0 1 .077-.01c3.928 1.793 8.18 1.793 12.062 0a.074.074 0 0 1 .078.01c.12.098.246.198.373.292a.077.077 0 0 1-.006.127 12.299 12.299 0 0 1-1.873.892.077.077 0 0 0-.041.107 15.787 15.787 0 0 0 1.226 1.994.076.076 0 0 0 .084.028 19.84 19.84 0 0 0 6.002-3.03.077.077 0 0 0 .032-.054c.5-5.177-.838-9.674-3.549-13.66a.06.06 0 0 0-.031-.028zM8.02 15.331c-1.183 0-2.157-1.085-2.157-2.419 0-1.333.956-2.419 2.157-2.419 1.211 0 2.176 1.095 2.157 2.419 0 1.334-.956 2.419-2.157 2.419zm7.975 0c-1.183 0-2.157-1.085-2.157-2.419 0-1.333.955-2.419 2.157-2.419 1.21 0 2.176 1.095 2.157 2.419 0 1.334-.946 2.419-2.157 2.419z" />,
    p,
  );
}

export function SlackIcon(p: IconProps): ReactNode {
  return wrap(
    <path d="M5.042 15.165a2.528 2.528 0 1 1-2.52-2.523h2.52v2.523zm1.271 0a2.528 2.528 0 0 1 5.055 0v6.31A2.528 2.528 0 0 1 6.313 21.475V15.165zM8.834 5.042a2.528 2.528 0 1 1 2.524-2.52v2.52H8.834zm0 1.271a2.528 2.528 0 0 1 0 5.055H2.522a2.528 2.528 0 1 1 0-5.055h6.312zM18.956 8.834a2.528 2.528 0 1 1 2.522 2.524h-2.522V8.834zm-1.272 0a2.528 2.528 0 0 1-5.055 0v-6.312A2.528 2.528 0 1 1 17.683 2.524v6.31zM15.165 18.956a2.528 2.528 0 1 1-2.522 2.522v-2.522h2.522zm0-1.272a2.528 2.528 0 0 1 0-5.055h6.312a2.528 2.528 0 1 1 0 5.055h-6.313z" />,
    p,
  );
}

export function AppriseIcon(p: IconProps): ReactNode {
  return wrap(
    <>
      <path d="M12 2a7 7 0 0 0-7 7v5l-2 3h18l-2-3V9a7 7 0 0 0-7-7z" />
      <path
        d="M10 19a2 2 0 0 0 4 0"
        stroke="#fff"
        strokeWidth="1.5"
        fill="none"
      />
    </>,
    p,
  );
}

export function GenericNotificationIcon(p: IconProps): ReactNode {
  return wrap(
    <>
      <rect x="3" y="3" width="18" height="18" rx="3" />
      <path d="M8 8h8v2H8zm0 4h8v2H8zm0 4h5v2H8z" fill="#fff" />
    </>,
    p,
  );
}

/** Map a notification kind to its brand icon component. Falls
 *  back to the generic glyph for unknown providers. */
export function iconForNotificationKind(
  kind: string,
): (p: IconProps) => ReactNode {
  switch (kind) {
    case "email":
      return EmailIcon;
    case "webhook":
      return WebhookNotificationIcon;
    case "discord":
      return DiscordIcon;
    case "slack":
      return SlackIcon;
    case "apprise":
      return AppriseIcon;
    default:
      return GenericNotificationIcon;
  }
}

/** Per-kind brand colour swatch — drives the tile background.
 *  Foreground is paired so the SVG renders legibly. */
export const NOTIFICATION_KIND_TILE: Record<
  string,
  { bg: string; fg: string }
> = {
  email: { bg: "#0072c6", fg: "#fff" },
  webhook: { bg: "#737380", fg: "#fff" },
  discord: { bg: "#5865f2", fg: "#fff" },
  slack: { bg: "#4a154b", fg: "#fff" },
  apprise: { bg: "#0078d7", fg: "#fff" },
};

export function tileForKind(kind: string): { bg: string; fg: string } {
  return NOTIFICATION_KIND_TILE[kind] ?? { bg: "#3a3a3d", fg: "#fff" };
}
