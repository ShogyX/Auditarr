/**
 * Button primitive — v1.10 redesign.
 *
 * Maps the v1.9 ``variant`` / ``size`` props onto the design package's
 * ``.btn / .btn-primary / .btn-ghost / .btn-danger / .btn-sm / .btn-lg``
 * class vocabulary. Callers don't change shape; their button instances
 * automatically pick up the design's surface treatment (1-px border,
 * 7-px radius, sm/md/lg size tokens, primary accent fill, danger
 * tint, ghost hover state).
 *
 * The ``accent`` variant maps to ``btn-primary`` (design uses one
 * coloured CTA style). The ``outline`` variant maps to the default
 * ``btn`` (1-px border on the surface tone). The ``icon`` size is a
 * 7×7 square button used for cog/bell-style affordances.
 */
import { forwardRef, type ButtonHTMLAttributes } from "react";

import { cn } from "@/lib/cn";

type ButtonVariant =
  | "default"
  | "primary"
  | "accent"
  | "ghost"
  | "outline"
  | "danger";
type ButtonSize = "sm" | "md" | "lg" | "icon";

function variantClass(variant: ButtonVariant | null | undefined): string {
  switch (variant) {
    case "primary":
    case "accent":
      return "btn-primary";
    case "ghost":
      return "btn-ghost";
    case "danger":
      return "btn-danger";
    case "outline":
    case "default":
    case undefined:
    case null:
      return "";
  }
}

function sizeClass(size: ButtonSize | null | undefined): string {
  switch (size) {
    case "sm":
      return "btn-sm";
    case "lg":
      return "btn-lg";
    case "icon":
      // Icon-only buttons aren't a first-class size in the design's
      // ``.btn`` vocab — we drop to ``btn-sm`` + a square padding
      // override so the surface stays consistent with the rest of
      // the icon-button cluster (matches Topbar's ``.tb-icon-btn``).
      return "btn-sm";
    case "md":
    case undefined:
    case null:
      return "";
  }
}

export interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: ButtonVariant;
  size?: ButtonSize;
}

export const Button = forwardRef<HTMLButtonElement, ButtonProps>(
  ({ className, variant, size, type = "button", ...props }, ref) => {
    const iconOnlyStyle =
      size === "icon"
        ? { width: 28, height: 28, padding: 0, justifyContent: "center" as const }
        : undefined;
    return (
      <button
        ref={ref}
        type={type}
        className={cn("btn", variantClass(variant), sizeClass(size), className)}
        style={iconOnlyStyle}
        {...props}
      />
    );
  },
);
Button.displayName = "Button";

// Preserved export for legacy callers that imported it.
export const buttonVariants = (_: { variant?: ButtonVariant; size?: ButtonSize }) => "btn";
