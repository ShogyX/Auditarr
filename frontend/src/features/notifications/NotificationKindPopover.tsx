/**
 * Stage 33 — Available-channels popover.
 *
 * Mirrors ``ConnectorDirectoryPopover`` from Integrations: a single
 * "Add channel" button in the page header that opens a popover
 * listing every notification kind the backend has registered
 * (email / webhook / discord / slack / apprise / …). Replaces
 * the old ``NotificationKindsCard`` strip that ate ~250px of top
 * viewport on every visit.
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
import type { NotificationKind } from "@/hooks/useNotifications";
import { cn } from "@/lib/cn";

export interface NotificationKindPopoverProps {
  kinds: NotificationKind[];
  isLoading: boolean;
  onPick: (k: NotificationKind) => void;
}

export function NotificationKindPopover({
  kinds,
  isLoading,
  onPick,
}: NotificationKindPopoverProps) {
  const [open, setOpen] = useState(false);
  const rootRef = useRef<HTMLDivElement | null>(null);
  const menuId = useId();
  const close = useCallback(() => setOpen(false), []);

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
        aria-label="Add channel"
        data-channel-trigger
        className={cn(
          "inline-flex items-center gap-1.5 px-3 h-8 rounded-[5px] text-[12.5px]",
          "border border-border bg-accent text-accent-fg hover:opacity-90 transition-opacity",
          "disabled:opacity-50 disabled:cursor-not-allowed",
        )}
        disabled={!isLoading && kinds.length === 0}
        title={
          !isLoading && kinds.length === 0
            ? "No channel kinds registered"
            : "Add a notification channel"
        }
      >
        <Icon name="plus" size={12} />
        <span>Add channel</span>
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
          aria-label="Available channels"
          className={cn(
            "absolute z-40 right-0 top-[calc(100%+6px)]",
            "w-[320px] max-h-[400px] overflow-y-auto",
            "rounded-md border border-border bg-surface shadow-lg",
          )}
        >
          <div className="px-3 py-2 border-b border-border text-[11px] uppercase tracking-[0.06em] text-muted-2 font-semibold">
            Available channels
          </div>
          <div className="p-1.5 flex flex-col gap-0.5">
            {isLoading ? (
              <div className="px-4 py-6">
                <LoadingState label="Loading channel kinds…" />
              </div>
            ) : kinds.length === 0 ? (
              <div className="px-3 py-4 text-[12px] text-muted-2">
                No channel kinds registered.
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
                  <Icon name="notifications" size={14} className="shrink-0" />
                  <span className="flex-1 min-w-0">
                    <span className="block text-[12.5px] font-medium truncate">
                      {k.label}
                    </span>
                    <span className="block text-[10.5px] text-muted-2 truncate">
                      kind: {k.kind}
                      {k.secret_fields.length
                        ? ` · ${k.secret_fields.length} secret(s)`
                        : ""}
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
