/**
 * v1.9 UI/UX Sprint 1 (5a) — Cmd/Ctrl + K command palette.
 *
 * One global palette that lets operators jump to any page, settings
 * section, or quick action without restructuring nav. Built on top of
 * the existing Modal primitive so it inherits focus trap, escape-to-
 * close, and body-scroll lock semantics.
 *
 * Searchable items:
 *   * Top-level navigation (Dashboard, Files, Rules, …)
 *   * Settings sections (Dashboard, Runtime, Housekeeping, …)
 *   * Rules tabs (Custom, Built-in, Templates, Suggestions, Automation)
 *   * Direct actions (Toggle theme, Open avatar menu, Sign out)
 *
 * Keyboard contract:
 *   * ⌘K / Ctrl+K — toggle open/closed.
 *   * ↑ / ↓       — move highlight.
 *   * Enter       — activate highlighted item.
 *   * Esc         — close (handled by Modal).
 */

import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type KeyboardEvent as ReactKeyboardEvent,
  type ReactNode,
} from "react";
import { useNavigate } from "react-router-dom";

import { IconI as Icon, type IconName } from "@/components/ui/IconI";
import { Modal } from "@/components/ui/Modal";
import { useLogout } from "@/hooks/useAuth";
import { cn } from "@/lib/cn";
import { useUiStore } from "@/stores/uiStore";

import { CORE_NAV } from "./nav";

export type CommandKind = "nav" | "settings" | "rules" | "action";

export interface CommandItem {
  id: string;
  kind: CommandKind;
  /** Primary display label. */
  label: string;
  /** Secondary subtitle (group name, hint, etc.). */
  hint?: string;
  /** Tags that contribute to fuzzy-match scoring but aren't shown. */
  keywords?: readonly string[];
  icon?: IconName;
  /** Click handler. Receives a `close` callback so navigation actions
   *  can chain modal close + route push. */
  run: (close: () => void) => void;
}

interface CommandPaletteProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
}

// Mirror of the SettingsPage rail (see SettingsPage.tsx ``SETTINGS_SECTIONS``).
// Kept inline (not exported from the page) because we deliberately want the
// palette source-of-truth to be one literal here — if a section moves, the
// palette is the next thing the operator reaches for and a stale entry is a
// worse bug than a duplicated literal. Keep this list in lockstep with the
// page: the Stage-25 trim (libraries → /libraries, path-mappings → per-tile,
// secrets/virustotal removed) once drifted here and these entries silently
// dumped operators on the Dashboard section.
const SETTINGS_SECTIONS: readonly {
  key: string;
  label: string;
  group: string;
  icon: IconName;
  href?: string;
}[] = [
  { key: "dashboard", label: "Dashboard preferences", group: "Workspace", icon: "gauge" },
  { key: "proactive", label: "Proactive engine", group: "Workspace", icon: "spark" },
  { key: "tags", label: "Tags", group: "Workspace", icon: "tag" },
  { key: "runtime", label: "Runtime settings", group: "Server", icon: "settings" },
  { key: "system-info", label: "System info", group: "Server", icon: "info" },
  { key: "housekeeping", label: "Housekeeping", group: "Server", icon: "trash" },
  { key: "updates", label: "Updates", group: "Server", icon: "refresh" },
  {
    key: "account-security",
    label: "Account & sessions",
    group: "Security",
    icon: "shield",
  },
  {
    key: "audit-log",
    label: "Audit log",
    group: "Security",
    icon: "audit",
    href: "/settings/audit",
  },
];

const RULES_TABS: readonly { key: string; label: string }[] = [
  { key: "custom", label: "Custom rules" },
  { key: "builtin", label: "Built-in rules" },
  { key: "templates", label: "Rule templates" },
  { key: "suggestions", label: "Rule suggestions" },
  { key: "automation", label: "Automation schedules" },
];

function buildItems(navigate: ReturnType<typeof useNavigate>, ctx: {
  toggleTheme: () => void;
  logout: () => void;
  theme: "light" | "dark";
}): CommandItem[] {
  const items: CommandItem[] = [];

  // ── Top-level navigation
  for (const n of CORE_NAV) {
    items.push({
      id: `nav:${n.key}`,
      kind: "nav",
      label: n.label,
      hint: "Page",
      icon: n.icon,
      keywords: [n.path],
      run: (close) => {
        close();
        navigate(n.path);
      },
    });
  }

  // ── Settings sections
  for (const s of SETTINGS_SECTIONS) {
    items.push({
      id: `settings:${s.key}`,
      kind: "settings",
      label: s.label,
      hint: `Settings · ${s.group}`,
      icon: s.icon,
      keywords: ["settings", s.group.toLowerCase(), s.key],
      run: (close) => {
        close();
        if (s.href) {
          navigate(s.href);
        } else {
          navigate(`/settings?section=${encodeURIComponent(s.key)}`);
        }
      },
    });
  }

  // ── Rules tabs
  for (const t of RULES_TABS) {
    items.push({
      id: `rules:${t.key}`,
      kind: "rules",
      label: t.label,
      hint: "Rules tab",
      icon: "ruler",
      keywords: ["rules", t.key],
      run: (close) => {
        close();
        navigate(`/rules?tab=${encodeURIComponent(t.key)}`);
      },
    });
  }

  // ── Actions
  items.push({
    id: "action:toggle-theme",
    kind: "action",
    label: ctx.theme === "dark" ? "Switch to light theme" : "Switch to dark theme",
    hint: "Action",
    icon: ctx.theme === "dark" ? "sun" : "moon",
    keywords: ["theme", "dark", "light", "toggle"],
    run: (close) => {
      ctx.toggleTheme();
      close();
    },
  });
  items.push({
    id: "action:sign-out",
    kind: "action",
    label: "Sign out",
    hint: "Action",
    icon: "arrow-r",
    keywords: ["logout", "exit", "leave"],
    run: (close) => {
      close();
      ctx.logout();
    },
  });

  return items;
}

/**
 * Lightweight fuzzy ranker. Splits the query into tokens and gives
 * 3 points to prefix matches on the label, 1.5 to substring matches
 * on the label, and 1 to substring matches against any keyword.
 * Returns 0 when no token matches anywhere — those items are
 * excluded from the result list.
 */
function scoreItem(item: CommandItem, q: string): number {
  if (!q) return 1; // unsorted catalogue when query is empty
  const tokens = q.toLowerCase().split(/\s+/).filter(Boolean);
  if (tokens.length === 0) return 1;
  const label = item.label.toLowerCase();
  const haystack = [
    label,
    item.hint?.toLowerCase() ?? "",
    ...(item.keywords?.map((k) => k.toLowerCase()) ?? []),
  ];
  let score = 0;
  for (const t of tokens) {
    let hit = 0;
    if (label.startsWith(t)) hit = Math.max(hit, 3);
    if (label.includes(t)) hit = Math.max(hit, 1.5);
    for (const h of haystack) {
      if (h.includes(t)) hit = Math.max(hit, 1);
    }
    if (hit === 0) return 0;
    score += hit;
  }
  return score;
}

export function CommandPalette({ open, onOpenChange }: CommandPaletteProps) {
  const navigate = useNavigate();
  const toggleTheme = useUiStore((s) => s.toggleTheme);
  const theme = useUiStore((s) => s.theme);
  const logout = useLogout();

  const items = useMemo(
    () =>
      buildItems(navigate, {
        toggleTheme,
        logout: () => logout.mutate(),
        theme,
      }),
    [navigate, toggleTheme, logout, theme],
  );

  const [query, setQuery] = useState("");
  const [active, setActive] = useState(0);
  const listRef = useRef<HTMLDivElement | null>(null);

  // Reset query/highlight when re-opened so an old query doesn't
  // surprise the operator on the next ⌘K.
  useEffect(() => {
    if (open) {
      setQuery("");
      setActive(0);
    }
  }, [open]);

  const filtered = useMemo(() => {
    return items
      .map((it) => ({ it, score: scoreItem(it, query) }))
      .filter((r) => r.score > 0)
      .sort((a, b) => b.score - a.score)
      .slice(0, 40);
  }, [items, query]);

  // Clamp active index when filtered shrinks.
  useEffect(() => {
    setActive((i) => Math.min(Math.max(0, i), Math.max(0, filtered.length - 1)));
  }, [filtered.length]);

  const close = useCallback(() => onOpenChange(false), [onOpenChange]);

  const onKeyDown = (e: ReactKeyboardEvent) => {
    if (e.key === "ArrowDown") {
      e.preventDefault();
      setActive((i) => Math.min(filtered.length - 1, i + 1));
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      setActive((i) => Math.max(0, i - 1));
    } else if (e.key === "Enter") {
      e.preventDefault();
      const target = filtered[active]?.it;
      if (target) target.run(close);
    }
  };

  // Scroll the active row into view when it moves.
  useEffect(() => {
    if (!open) return;
    const list = listRef.current;
    if (!list) return;
    const el = list.querySelector<HTMLElement>(`[data-cmd-idx="${active}"]`);
    if (el) {
      el.scrollIntoView({ block: "nearest" });
    }
  }, [active, open]);

  return (
    <Modal
      open={open}
      onOpenChange={onOpenChange}
      size="md"
      ariaLabel="Command palette"
    >
      <div className="flex flex-col" onKeyDown={onKeyDown}>
        <div className="px-4 py-3 border-b border-border flex items-center gap-2">
          <Icon name="search" size={14} className="text-muted-2 shrink-0" />
          <input
            type="search"
            autoFocus
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Jump to page, setting, or action…"
            className="flex-1 bg-transparent outline-none text-[13px] text-text placeholder:text-muted-2"
            aria-label="Command palette search"
          />
          <span className="text-[10.5px] text-muted-2 font-mono border border-border rounded px-1.5 py-0.5">
            ⌘K
          </span>
        </div>

        <div
          ref={listRef}
          className="max-h-[420px] overflow-y-auto py-1"
          role="listbox"
          aria-label="Command results"
        >
          {filtered.length === 0 ? (
            <div className="px-4 py-6 text-[12.5px] text-muted-2 text-center">
              No matches for{" "}
              <span className="font-mono text-text-2">“{query}”</span>
            </div>
          ) : (
            filtered.map(({ it }, idx) => (
              <CommandRow
                key={it.id}
                item={it}
                active={idx === active}
                index={idx}
                onMouseEnter={() => setActive(idx)}
                onClick={() => it.run(close)}
              />
            ))
          )}
        </div>

        <div className="px-4 py-2 border-t border-border bg-surface-2 flex items-center justify-between text-[10.5px] text-muted-2">
          <span>
            <kbd className="font-mono">↑</kbd>{" "}
            <kbd className="font-mono">↓</kbd> navigate ·{" "}
            <kbd className="font-mono">↵</kbd> open ·{" "}
            <kbd className="font-mono">esc</kbd> close
          </span>
          <span>{filtered.length} result{filtered.length === 1 ? "" : "s"}</span>
        </div>
      </div>
    </Modal>
  );
}

function CommandRow({
  item,
  active,
  index,
  onMouseEnter,
  onClick,
}: {
  item: CommandItem;
  active: boolean;
  index: number;
  onMouseEnter: () => void;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      role="option"
      aria-selected={active}
      data-cmd-idx={index}
      onMouseEnter={onMouseEnter}
      onClick={onClick}
      className={cn(
        "w-full flex items-center gap-3 px-4 py-2 text-left transition-colors",
        active ? "bg-[var(--active)] text-text" : "text-text-2",
      )}
    >
      {item.icon ? (
        <Icon name={item.icon} size={14} className="shrink-0 text-muted-2" />
      ) : (
        <span className="w-3.5 shrink-0" />
      )}
      <span className="flex-1 min-w-0">
        <span className="block text-[12.5px] font-medium truncate">
          {item.label}
        </span>
        {item.hint ? (
          <span className="block text-[10.5px] text-muted-2 truncate">
            {item.hint}
          </span>
        ) : null}
      </span>
      <KindBadge kind={item.kind} />
    </button>
  );
}

function KindBadge({ kind }: { kind: CommandKind }): ReactNode {
  const label = ({
    nav: "Page",
    settings: "Setting",
    rules: "Rules",
    action: "Action",
  } as const)[kind];
  return (
    <span className="text-[10px] uppercase tracking-[0.06em] font-semibold text-muted-2 shrink-0">
      {label}
    </span>
  );
}
