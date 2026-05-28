/**
 * v1.9 UI/UX Sprint 3 (1c) — consolidated scan-trigger control.
 *
 * Replaces the dashboard's previous "5-control" action row
 * (ScanProgressBar + library <select> + Run scan + Scan all) with
 * a single split-button:
 *
 *   ┌──────────────────────┬───┐
 *   │ ▶ Scan: Movies       │ ▾ │
 *   └──────────────────────┴───┘
 *
 * Primary click triggers ``onRun(selectedLibraryId)`` for the active
 * library. The chevron opens a popover with:
 *   * Library picker (radio rows) — switches which library the
 *     primary click targets.
 *   * "Scan all libraries" button (admin only).
 *
 * ScanProgressBar lives below the page header (still global in
 * AppShell), so it stays out of this control entirely.
 */

import {
  useCallback,
  useEffect,
  useId,
  useRef,
  useState,
} from "react";

import { Button } from "@/components/ui/Button";
import { Icon } from "@/components/ui/Icon";
import { cn } from "@/lib/cn";

export interface ScanControlLibrary {
  id: string;
  name: string;
  enabled: boolean;
}

export interface ScanControlProps {
  libraries: ScanControlLibrary[];
  selectedLibraryId: string;
  onSelectLibrary: (id: string) => void;
  onRun: (libraryId: string) => void;
  onScanAll?: () => void;
  isAdmin?: boolean;
  isRunning?: boolean;
  isScanAllRunning?: boolean;
  /** True if any scan (this library or another) is already running. */
  isAnyScanRunning?: boolean;
}

export function ScanControl({
  libraries,
  selectedLibraryId,
  onSelectLibrary,
  onRun,
  onScanAll,
  isAdmin,
  isRunning,
  isScanAllRunning,
  isAnyScanRunning,
}: ScanControlProps) {
  const [open, setOpen] = useState(false);
  const rootRef = useRef<HTMLDivElement | null>(null);
  const menuId = useId();
  const close = useCallback(() => setOpen(false), []);

  // Click-outside + Escape close.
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

  const selected = libraries.find((l) => l.id === selectedLibraryId);
  const hasLibraries = libraries.length > 0;
  const primaryDisabled =
    !hasLibraries ||
    !selectedLibraryId ||
    isRunning ||
    isAnyScanRunning;

  // Compose the primary label so the operator sees what *will* happen
  // before they click. When there are no libraries, the button speaks
  // to the empty state instead.
  const primaryLabel = (() => {
    if (!hasLibraries) return "No libraries";
    if (isRunning) return "Scanning…";
    return selected ? `Scan: ${truncate(selected.name)}` : "Pick a library…";
  })();

  return (
    <div ref={rootRef} className="relative inline-flex items-stretch">
      <Button
        size="sm"
        variant="primary"
        disabled={primaryDisabled}
        onClick={() => selectedLibraryId && onRun(selectedLibraryId)}
        title={
          !hasLibraries
            ? "Add a library in Settings to enable scans"
            : selected
              ? `Scan ${selected.name}`
              : "Pick a library to scan"
        }
        className="rounded-r-none"
      >
        <Icon name="play" size={12} />
        <span className="ml-1">{primaryLabel}</span>
      </Button>
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        aria-expanded={open}
        aria-haspopup="menu"
        aria-controls={menuId}
        aria-label="More scan options"
        disabled={!hasLibraries}
        className={cn(
          // Mirrors Button.size=sm + variant=primary styling but ONLY
          // the chevron half — borders collapse with the primary.
          "px-2 h-7 inline-flex items-center justify-center",
          "bg-accent text-accent-fg border border-l-0 border-border-strong rounded-r-[5px]",
          "hover:opacity-90 transition-opacity",
          "disabled:opacity-50 disabled:cursor-not-allowed",
        )}
      >
        <Icon name="chev_right" size={11} className={open ? "rotate-90" : ""} />
      </button>

      {open ? (
        <div
          id={menuId}
          role="menu"
          aria-label="Scan options"
          className={cn(
            "absolute z-40 right-0 top-[calc(100%+6px)] w-[280px]",
            "rounded-md border border-border bg-surface shadow-lg",
          )}
        >
          <div className="px-3 py-2 border-b border-border text-[11px] uppercase tracking-[0.06em] text-muted-2 font-semibold">
            Pick a library to scan
          </div>
          <div className="p-1 max-h-[280px] overflow-y-auto">
            {libraries.length === 0 ? (
              <div className="px-3 py-3 text-[12px] text-muted-2">
                No libraries configured. Add one in Settings.
              </div>
            ) : (
              libraries.map((lib) => {
                const isPicked = lib.id === selectedLibraryId;
                return (
                  <button
                    key={lib.id}
                    type="button"
                    role="menuitemradio"
                    aria-checked={isPicked}
                    onClick={() => {
                      onSelectLibrary(lib.id);
                      close();
                    }}
                    disabled={!lib.enabled}
                    className={cn(
                      "w-full flex items-center gap-2 px-2.5 h-8 rounded-[5px]",
                      "text-left text-[12.5px] text-text-2",
                      "hover:bg-[var(--hover)] transition-colors",
                      "disabled:opacity-50 disabled:cursor-not-allowed",
                      isPicked && "bg-[var(--active)] text-text font-medium",
                    )}
                  >
                    <Icon
                      name={isPicked ? "check" : "folder"}
                      size={12}
                      className={cn(
                        "shrink-0",
                        isPicked ? "text-accent" : "text-muted-2",
                      )}
                    />
                    <span className="flex-1 truncate">{lib.name}</span>
                    {!lib.enabled ? (
                      <span className="text-[10.5px] text-muted-2">
                        disabled
                      </span>
                    ) : null}
                  </button>
                );
              })
            )}
          </div>
          {isAdmin && onScanAll ? (
            <div className="border-t border-border p-1">
              <button
                type="button"
                role="menuitem"
                onClick={() => {
                  close();
                  onScanAll();
                }}
                disabled={isScanAllRunning || isAnyScanRunning}
                className={cn(
                  "w-full flex items-center gap-2 px-2.5 h-8 rounded-[5px]",
                  "text-left text-[12.5px] text-text-2",
                  "hover:bg-[var(--hover)] transition-colors",
                  "disabled:opacity-50 disabled:cursor-not-allowed",
                )}
              >
                <Icon name="refresh" size={12} className="text-muted-2" />
                <span className="flex-1">
                  {isScanAllRunning
                    ? "Queueing all libraries…"
                    : "Scan all libraries"}
                </span>
              </button>
            </div>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}

function truncate(s: string, n = 14): string {
  if (s.length <= n) return s;
  return s.slice(0, n - 1) + "…";
}
