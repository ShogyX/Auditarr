import type { HTMLAttributes, ReactNode } from "react";

import { cn } from "@/lib/cn";
import { sevToClass } from "@/lib/format";

interface PillProps extends HTMLAttributes<HTMLSpanElement> {
  /** Severity key — controls color and dot. */
  sev?: string;
  /** Render as a solid (filled) pill instead of outline. */
  solid?: boolean;
  children: ReactNode;
}

export function Pill({ sev, solid, className, children, ...props }: PillProps) {
  // The design package uses ``.pill-ok / .pill-warn / …`` (flat
  // class names); the v1.9 stylesheet used the nested ``.pill .sev-ok``
  // pattern. Emit BOTH so the existing components.css rules + the
  // design's shell.css rules both target the element — whichever
  // ships later in the cascade wins, and we don't break visual
  // back-compat while pages migrate.
  const sevRaw = sev ? (sevToClass[sev] ?? sev) : undefined;
  const sevBare = sev ? sev.replace(/^sev-/, "") : undefined;
  const designClass = sevBare ? `pill-${sevBare}` : undefined;
  return (
    <span
      className={cn("pill", sevRaw, designClass, solid && "solid", className)}
      {...props}
    >
      {sev && !solid ? <span className="d" /> : null}
      {children}
    </span>
  );
}

interface TagProps extends HTMLAttributes<HTMLSpanElement> {
  accent?: boolean;
  children: ReactNode;
}

export function Tag({ accent, className, children, ...props }: TagProps) {
  return (
    <span className={cn("tag", accent && "accent", className)} {...props}>
      {children}
    </span>
  );
}
