/**
 * Brand mascot — the small avatar in the sidebar's brand header.
 *
 * The design ships an asset (``assets/mascot.jpg``) that we don't have
 * licensing for yet, so we render a stylized initial-on-tile fallback
 * that respects the design's container styling (border, rounded
 * corners, surface-sunk background). Once a mascot asset lands in
 * ``public/`` the ``imgSrc`` prop can override the fallback without a
 * call-site change.
 */
import type { CSSProperties } from "react";

interface MascotProps {
  size?: number;
  imgSrc?: string;
}

export function Mascot({ size = 32, imgSrc }: MascotProps) {
  const style: CSSProperties = {
    width: size,
    height: size,
    borderRadius: size / 4,
  };
  if (imgSrc) {
    return (
      <div className="sb-brand-mascot" style={style}>
        <img src={imgSrc} alt="Auditarr" />
      </div>
    );
  }
  return (
    <div
      className="sb-brand-mascot"
      style={{
        ...style,
        background: "var(--accent)",
        border: "1px solid var(--accent)",
        display: "grid",
        placeItems: "center",
      }}
      aria-label="Auditarr"
    >
      <span
        style={{
          color: "var(--accent-fg)",
          fontFamily: "var(--font-mono)",
          fontWeight: 700,
          fontSize: Math.round(size * 0.44),
          lineHeight: 1,
        }}
      >
        A
      </span>
    </div>
  );
}
