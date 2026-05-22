/**
 * Card primitive — v1.10 redesign.
 *
 * Renders the design package's ``.card / .card-h / .card-b`` markup
 * directly instead of the v1.9 Tailwind utility stack. Every page
 * that mounts ``<Card>`` / ``<CardHead>`` / ``<CardBody>`` /
 * ``<CardBodyFlush>`` inherits the design's surface treatment
 * (1-px border, 8-px radius, sm shadow, structured head/body
 * padding) automatically.
 *
 * The public API is unchanged: callers pass the same ``title`` /
 * ``subtitle`` / ``actions`` props and the inner DOM is now rendered
 * by the same CSS rules the redesigned Dashboard / Files / Rules
 * pages target.
 */
import type { HTMLAttributes, ReactNode } from "react";

import { cn } from "@/lib/cn";

export function Card({
  className,
  ...props
}: HTMLAttributes<HTMLDivElement>) {
  return <div className={cn("card", className)} {...props} />;
}

interface CardHeadProps extends Omit<HTMLAttributes<HTMLDivElement>, "title"> {
  title?: ReactNode;
  subtitle?: ReactNode;
  actions?: ReactNode;
}

export function CardHead({
  title,
  subtitle,
  actions,
  className,
  children,
  ...props
}: CardHeadProps) {
  return (
    <header className={cn("card-h", className)} {...props}>
      {title ? (
        <div className="min-w-0" style={{ display: "flex", flexDirection: "column", gap: 2 }}>
          <div className="ttl">{title}</div>
          {subtitle ? <div className="sub">{subtitle}</div> : null}
        </div>
      ) : (
        children
      )}
      {actions ? <div style={{ display: "flex", alignItems: "center", gap: 8 }}>{actions}</div> : null}
    </header>
  );
}

export function CardBody({
  className,
  ...props
}: HTMLAttributes<HTMLDivElement>) {
  return <div className={cn("card-b", className)} {...props} />;
}

export function CardBodyFlush({
  className,
  ...props
}: HTMLAttributes<HTMLDivElement>) {
  return <div className={cn("card-b", "flush", className)} {...props} />;
}
