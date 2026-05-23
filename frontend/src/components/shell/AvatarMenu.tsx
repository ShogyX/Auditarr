/**
 * v1.9 UI/UX Sprint 1 (3b) — Avatar preferences popover.
 *
 * Hosts theme / accent / nav-layout — the three user preferences
 * that previously lived inside the Settings → Workspace tab.
 * Settings becomes admin-only; these per-user prefs live with
 * the user identity (the avatar).
 *
 * Composition:
 *   <AvatarMenu align="bottom" /> — fixed-position popover anchored
 *   to the trigger button. The trigger is rendered by the caller
 *   (Sidebar footer / TopNav action rail) so the visual rhythm of
 *   each layout stays in the caller's control.
 *
 * Implementation: a controlled <details>-style popover using the
 * same click-outside + Escape pattern as ColumnFilterPopover.
 * No new Radix package — uses primitives already in the bundle.
 */

import { Link, useNavigate } from "react-router-dom";
import {
  useCallback,
  useEffect,
  useId,
  useRef,
  useState,
  type ReactNode,
} from "react";

import { Icon } from "@/components/ui/Icon";
import { useLogout } from "@/hooks/useAuth";
import { ACCENTS, type AccentName } from "@/lib/accent";
import { cn } from "@/lib/cn";
import { useAuthStore } from "@/stores/authStore";
import { useUiStore } from "@/stores/uiStore";

export interface AvatarMenuProps {
  /** Visual flavour. `compact` = no labels next to the avatar (top-nav). */
  variant?: "stacked" | "compact";
  /** Which edge of the trigger the menu anchors to. */
  align?: "top" | "bottom";
  /** Optional className on the trigger row. */
  className?: string;
}

export function AvatarMenu({
  variant = "stacked",
  align = "top",
  className,
}: AvatarMenuProps) {
  const user = useAuthStore((s) => s.user);
  const logout = useLogout();
  const navigate = useNavigate();

  const theme = useUiStore((s) => s.theme);
  const accent = useUiStore((s) => s.accent);
  const nav = useUiStore((s) => s.nav);
  const density = useUiStore((s) => s.density);
  const setTheme = useUiStore((s) => s.setTheme);
  const setAccent = useUiStore((s) => s.setAccent);
  const setNav = useUiStore((s) => s.setNav);
  const setDensity = useUiStore((s) => s.setDensity);

  const [open, setOpen] = useState(false);
  const rootRef = useRef<HTMLDivElement | null>(null);
  const menuId = useId();

  const close = useCallback(() => setOpen(false), []);

  // Click-outside + Escape close, matching ColumnFilterPopover.
  useEffect(() => {
    if (!open) return;
    const onDoc = (e: MouseEvent) => {
      if (!rootRef.current) return;
      if (!rootRef.current.contains(e.target as Node)) close();
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") close();
    };
    document.addEventListener("mousedown", onDoc);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDoc);
      document.removeEventListener("keydown", onKey);
    };
  }, [open, close]);

  const initials = initialsOf(user?.full_name ?? user?.username ?? "");
  const displayName = user?.full_name || user?.username || "—";
  const role = user?.role ?? "user";

  return (
    <div ref={rootRef} className={cn("relative", className)}>
      {variant === "stacked" ? (
        <button
          type="button"
          onClick={() => setOpen((o) => !o)}
          aria-expanded={open}
          aria-haspopup="menu"
          aria-controls={menuId}
          className={cn(
            "w-full flex items-center gap-3 px-3 py-2 rounded-md border border-transparent",
            "hover:bg-[var(--hover)] transition-colors text-left",
            open && "bg-[var(--hover)] border-border",
          )}
        >
          <span className="h-8 w-8 rounded-full bg-surface-sunk text-text-2 text-[11px] font-semibold flex items-center justify-center border border-border shrink-0">
            {initials}
          </span>
          <span className="flex-1 min-w-0">
            <span className="block text-[12.5px] font-medium truncate">
              {displayName}
            </span>
            <span className="flex items-center gap-1.5 text-[11px] text-muted">
              <span className="dot ok" />
              <span className="capitalize">{role}</span>
            </span>
          </span>
          <Icon
            name="chev_right"
            size={12}
            className={cn(
              "shrink-0 text-muted-2 transition-transform",
              open ? (align === "top" ? "-rotate-90" : "rotate-90") : "",
            )}
          />
        </button>
      ) : (
        <button
          type="button"
          onClick={() => setOpen((o) => !o)}
          aria-expanded={open}
          aria-haspopup="menu"
          aria-controls={menuId}
          aria-label={`${displayName} — account & preferences`}
          title={`${displayName} (${role})`}
          className={cn(
            "h-8 w-8 rounded-full bg-surface-sunk text-text-2 text-[11px] font-semibold",
            "flex items-center justify-center border border-border",
            "hover:bg-[var(--hover)] transition-colors",
            open && "bg-[var(--hover)] ring-2 ring-accent",
          )}
        >
          {initials}
        </button>
      )}

      {open ? (
        <div
          id={menuId}
          role="menu"
          aria-label="Account and preferences"
          className={cn(
            "absolute z-40 w-[280px] rounded-md border border-border bg-surface shadow-lg",
            align === "top"
              ? "left-0 right-auto bottom-[calc(100%+6px)]"
              : "left-auto right-0 top-[calc(100%+6px)]",
            // On compact (top-nav), anchor to the right of the trigger.
            variant === "compact" && "left-auto right-0",
          )}
        >
          {/* Header: identity */}
          <div className="px-3 py-3 border-b border-border flex items-center gap-3">
            <span className="h-8 w-8 rounded-full bg-surface-sunk text-text-2 text-[11px] font-semibold flex items-center justify-center border border-border shrink-0">
              {initials}
            </span>
            <span className="flex-1 min-w-0">
              <span className="block text-[12.5px] font-medium truncate">
                {displayName}
              </span>
              <span className="flex items-center gap-1.5 text-[11px] text-muted">
                <span className="dot ok" />
                <span className="capitalize">{role}</span>
              </span>
            </span>
          </div>

          {/* Preferences */}
          <div className="px-3 py-2 flex flex-col gap-2.5 border-b border-border">
            <PrefRow icon="sun" label="Theme">
              <SegBtn
                active={theme === "light"}
                onClick={() => setTheme("light")}
                label="Light"
              />
              <SegBtn
                active={theme === "dark"}
                onClick={() => setTheme("dark")}
                label="Dark"
              />
            </PrefRow>

            <PrefRow icon="dashboard" label="Accent">
              <div className="flex gap-1 flex-wrap">
                {(Object.keys(ACCENTS) as AccentName[]).map((name) => {
                  const a = ACCENTS[name];
                  const selected = accent === name;
                  return (
                    <button
                      key={name}
                      type="button"
                      onClick={() => setAccent(name)}
                      title={name}
                      aria-label={`Accent ${name}`}
                      aria-pressed={selected}
                      className={cn(
                        "h-5 w-5 rounded border inline-flex items-center justify-center",
                        selected ? "border-text" : "border-border",
                      )}
                      style={{
                        background: `oklch(${a.l} ${a.c} ${a.h})`,
                      }}
                    >
                      {selected ? (
                        <Icon
                          name="check"
                          size={10}
                          className="text-[var(--accent-fg)]"
                        />
                      ) : null}
                    </button>
                  );
                })}
              </div>
            </PrefRow>

            <PrefRow icon="settings" label="Layout">
              <SegBtn
                active={nav === "sidebar"}
                onClick={() => setNav("sidebar")}
                label="Sidebar"
              />
              <SegBtn
                active={nav === "top"}
                onClick={() => setNav("top")}
                label="Top tabs"
              />
            </PrefRow>

            {/* v1.9 UI/UX Sprint 2 (5b): density toggle. Flips the
                global --row-h token + cell padding. Files / DataGrid
                / Rules tables / Settings tables respond in lockstep. */}
            <PrefRow icon="rules" label="Density">
              <SegBtn
                active={density === "comfortable"}
                onClick={() => setDensity("comfortable")}
                label="Comfy"
              />
              <SegBtn
                active={density === "compact"}
                onClick={() => setDensity("compact")}
                label="Compact"
              />
            </PrefRow>
          </div>

          {/* Account actions */}
          <div className="px-1 py-1 flex flex-col gap-0.5">
            <MenuItem
              icon="files"
              label="Account"
              onClick={() => {
                close();
                navigate("/account");
              }}
            />
            <MenuItem
              icon="settings"
              label="Settings"
              onClick={() => {
                close();
                navigate("/settings");
              }}
            />
            <div className="h-px bg-border my-1" />
            <MenuItem
              icon="arrow_up_right"
              label={logout.isPending ? "Signing out…" : "Sign out"}
              onClick={() => {
                // Close the popover BEFORE firing the mutation so
                // the menu doesn't linger on screen during the
                // network round-trip + route swap.
                close();
                logout.mutate();
              }}
              disabled={logout.isPending}
              danger
            />
          </div>

          {/* Hidden link so the user's profile is keyboard-reachable
              even if the menu is dismissed mid-tab. Doesn't render. */}
          <Link to="/account" className="sr-only" tabIndex={-1}>
            Account
          </Link>
        </div>
      ) : null}
    </div>
  );
}

function PrefRow({
  icon,
  label,
  children,
}: {
  icon: Parameters<typeof Icon>[0]["name"];
  label: string;
  children: ReactNode;
}) {
  return (
    <div className="flex items-center gap-2">
      <Icon name={icon} size={13} className="text-muted-2 shrink-0" />
      <span className="text-[11.5px] text-muted-2 w-12 shrink-0">{label}</span>
      <div className="flex-1 flex items-center justify-end gap-1.5">
        {children}
      </div>
    </div>
  );
}

function SegBtn({
  active,
  onClick,
  label,
}: {
  active: boolean;
  onClick: () => void;
  label: string;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-pressed={active}
      className={cn(
        "px-2 h-6 rounded text-[11.5px] border transition-colors",
        active
          ? "bg-[var(--active)] border-border-strong text-text font-medium"
          : "bg-transparent border-border text-text-2 hover:bg-[var(--hover)]",
      )}
    >
      {label}
    </button>
  );
}

function MenuItem({
  icon,
  label,
  onClick,
  disabled,
  danger,
}: {
  icon: Parameters<typeof Icon>[0]["name"];
  label: string;
  onClick: () => void;
  disabled?: boolean;
  danger?: boolean;
}) {
  return (
    <button
      type="button"
      role="menuitem"
      onClick={onClick}
      disabled={disabled}
      className={cn(
        "w-full flex items-center gap-2.5 px-2.5 h-8 rounded-[6px] text-[12.5px]",
        "text-text-2 hover:bg-[var(--hover)] transition-colors text-left",
        "disabled:opacity-50 disabled:cursor-not-allowed",
        danger && "hover:text-sev-error",
      )}
    >
      <Icon name={icon} size={13} className="shrink-0" />
      <span className="flex-1">{label}</span>
    </button>
  );
}

function initialsOf(name: string): string {
  const parts = name.trim().split(/\s+/).filter(Boolean);
  if (parts.length === 0) return "·";
  if (parts.length === 1) return (parts[0]?.slice(0, 2) ?? "·").toUpperCase();
  return ((parts[0]?.[0] ?? "") + (parts[parts.length - 1]?.[0] ?? "")).toUpperCase();
}
