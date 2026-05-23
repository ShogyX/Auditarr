/**
 * v1.9 UI/UX Sprint 2 (4a) — Available-connectors popover.
 *
 * Replaces ``ConnectorDirectoryCard`` (a full Card with a 2-column
 * grid of connector kinds taking ~350px of top viewport on every
 * visit) with a single primary button in the page header that opens
 * a Radix-less popover listing the same kinds.
 *
 * Same data contract as before — receives ``kinds`` + ``onPick`` from
 * the parent. The trigger sits in PageHeader.actions so the operator
 * sees their CONFIGURED integrations as the first content on the
 * page, not the catalog of available ones.
 */

import {
  useCallback,
  useEffect,
  useId,
  useRef,
  useState,
} from "react";

import { Icon } from "@/components/ui/Icon";
import { LoadingState } from "@/components/ui/States";
import type { IntegrationKind } from "@/hooks/useIntegrations";
import { cn } from "@/lib/cn";

export interface ConnectorDirectoryPopoverProps {
  kinds: IntegrationKind[];
  isLoading: boolean;
  onPick: (k: IntegrationKind) => void;
}

export function ConnectorDirectoryPopover({
  kinds,
  isLoading,
  onPick,
}: ConnectorDirectoryPopoverProps) {
  const [open, setOpen] = useState(false);
  const rootRef = useRef<HTMLDivElement | null>(null);
  const menuId = useId();
  const close = useCallback(() => setOpen(false), []);

  // Click-outside + Escape close — same pattern as AvatarMenu.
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

  return (
    <div ref={rootRef} className="relative">
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        aria-expanded={open}
        aria-haspopup="menu"
        aria-controls={menuId}
        aria-label="Add integration"
        data-connector-trigger
        className={cn(
          "inline-flex items-center gap-1.5 px-3 h-8 rounded-[5px] text-[12.5px]",
          "border border-border bg-accent text-accent-fg hover:opacity-90 transition-opacity",
          "disabled:opacity-50 disabled:cursor-not-allowed",
        )}
        disabled={!isLoading && kinds.length === 0}
        title={
          !isLoading && kinds.length === 0
            ? "No connectors loaded — drop a plugin into /app/plugins/ and restart"
            : "Add a new integration"
        }
      >
        <Icon name="plus" size={12} />
        <span>Add integration</span>
        <Icon
          name="chev_right"
          size={11}
          className={cn("transition-transform", open ? "rotate-90" : "")}
        />
      </button>

      {open ? (
        <div
          id={menuId}
          role="menu"
          aria-label="Available connectors"
          className={cn(
            "absolute z-40 right-0 top-[calc(100%+6px)]",
            "w-[320px] max-h-[400px] overflow-y-auto",
            "rounded-md border border-border bg-surface shadow-lg",
          )}
        >
          <div className="px-3 py-2 border-b border-border text-[11px] uppercase tracking-[0.06em] text-muted-2 font-semibold">
            Available connectors
          </div>
          <div className="p-1.5 flex flex-col gap-0.5">
            {isLoading ? (
              <div className="px-4 py-6">
                <LoadingState label="Discovering connectors…" />
              </div>
            ) : kinds.length === 0 ? (
              <div className="px-3 py-4 text-[12px] text-muted-2">
                No connectors loaded. Drop an integration plugin into
                <code className="mx-1 font-mono text-[11px] text-text-2">
                  /app/plugins/
                </code>
                and restart.
              </div>
            ) : (
              kinds.map((k) => (
                <button
                  key={k.kind}
                  type="button"
                  role="menuitem"
                  onClick={() => {
                    close();
                    onPick(k);
                  }}
                  className={cn(
                    "w-full flex items-center gap-2.5 px-2.5 py-2 rounded-[5px]",
                    "text-left text-text-2 hover:bg-[var(--hover)] transition-colors",
                  )}
                >
                  <Icon name="integrations" size={14} className="shrink-0" />
                  <span className="flex-1 min-w-0">
                    <span className="block text-[12.5px] font-medium truncate">
                      {k.label}
                    </span>
                    <span className="block text-[10.5px] text-muted-2 truncate">
                      {Object.keys(k.config_schema.properties ?? {}).length}{" "}
                      options · {k.secret_fields.length} secret(s)
                    </span>
                  </span>
                  <Icon name="plus" size={11} className="text-muted-2" />
                </button>
              ))
            )}
          </div>
        </div>
      ) : null}
    </div>
  );
}
