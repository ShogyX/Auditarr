/**
 * v1.10 sweep — single-select Combobox primitive.
 *
 * Generic autocomplete used wherever a free-text input would
 * otherwise let an operator typo a value that the system later
 * compares case-sensitively (tag names, optimization profile names,
 * etc.). The most common UX gap before this lived in the rule
 * builder: typing ``4K`` in an ``add_tag`` action while the
 * library catalog already had ``4k`` produced two diverging tags.
 *
 * Behaviour:
 *
 *   * Renders as a plain text input that opens a filtered dropdown
 *     panel when focused or when the user starts typing.
 *   * Filters ``options`` by a case-insensitive substring match
 *     against the current input.
 *   * Highlights the active option; ↑/↓/Enter/Esc keyboard nav.
 *   * Free-text is allowed (``onChange`` always fires) — the
 *     dropdown is a guide, not a gate. Callers that want strict
 *     enumeration validate the saved value separately.
 *   * Optional ``onCreate`` — when set, a "Create <typed value>"
 *     entry appears at the bottom of the dropdown for any typed
 *     value that doesn't already match an existing option. Used by
 *     the rule builder's tag picker to register a new tag in the
 *     catalog without leaving the editor.
 *
 * Keep the implementation dependency-free: the project already has
 * a small UI primitive library and no headless combobox runtime,
 * so this is a from-scratch component matching the project's CSS
 * tokens. Less than 200 lines.
 */

import {
  forwardRef,
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type KeyboardEvent,
} from "react";

import { Icon } from "@/components/ui/Icon";
import { cn } from "@/lib/cn";

export interface ComboboxProps {
  value: string;
  options: string[];
  onChange: (next: string) => void;
  /** Optional create handler. When provided, a "+ Create <typed>"
   *  row appears in the dropdown for any typed value that doesn't
   *  already exist in ``options``. The callback receives the typed
   *  value; on resolve the value is selected and the dropdown
   *  closes. Async failures keep the dropdown open so the operator
   *  can retry. */
  onCreate?: (typed: string) => Promise<void> | void;
  placeholder?: string;
  /** Human-readable noun for the "Create <noun>: X" affordance.
   *  Defaults to "value". */
  createNoun?: string;
  disabled?: boolean;
  /** Forwarded as ``aria-label`` on the input — keep the live
   *  region accessible. */
  ariaLabel?: string;
  /** Optional id used for the listbox so a labelling element can
   *  point at it via ``aria-controls``. */
  id?: string;
  className?: string;
}

export const Combobox = forwardRef<HTMLInputElement, ComboboxProps>(
  function Combobox(
    {
      value,
      options,
      onChange,
      onCreate,
      placeholder,
      createNoun = "value",
      disabled,
      ariaLabel,
      id,
      className,
    },
    ref,
  ) {
    const [open, setOpen] = useState(false);
    const [active, setActive] = useState(0);
    const [creating, setCreating] = useState(false);
    const inputRef = useRef<HTMLInputElement | null>(null);
    const containerRef = useRef<HTMLDivElement | null>(null);

    const setRefs = useCallback(
      (node: HTMLInputElement | null) => {
        inputRef.current = node;
        if (typeof ref === "function") ref(node);
        else if (ref) (ref as { current: HTMLInputElement | null }).current = node;
      },
      [ref],
    );

    // Filter options by a case-insensitive substring match.
    const filtered = useMemo(() => {
      const q = value.trim().toLowerCase();
      if (!q) return options;
      return options.filter((o) => o.toLowerCase().includes(q));
    }, [options, value]);

    // The "Create" affordance shows when:
    //   - onCreate is supplied
    //   - the typed value is non-empty
    //   - no exact match (case-insensitive) exists in options
    const canCreate =
      Boolean(onCreate) &&
      value.trim().length > 0 &&
      !options.some((o) => o.toLowerCase() === value.trim().toLowerCase());

    // Total rows in the dropdown including the optional create row.
    const totalRows = filtered.length + (canCreate ? 1 : 0);

    // Close on outside click.
    useEffect(() => {
      if (!open) return;
      function handler(e: MouseEvent) {
        if (!containerRef.current) return;
        if (!containerRef.current.contains(e.target as Node)) {
          setOpen(false);
        }
      }
      document.addEventListener("mousedown", handler);
      return () => document.removeEventListener("mousedown", handler);
    }, [open]);

    // Reset active index when the option set changes shape.
    useEffect(() => {
      setActive(0);
    }, [filtered.length, canCreate]);

    const commitOption = (typed: string) => {
      onChange(typed);
      setOpen(false);
    };

    const handleCreate = async () => {
      if (!onCreate) return;
      const typed = value.trim();
      if (!typed) return;
      setCreating(true);
      try {
        await onCreate(typed);
        // Successful registration → commit the typed value and
        // close. The query that drives ``options`` should refresh
        // via invalidation; the value stays the typed string.
        commitOption(typed);
      } catch {
        // Keep the dropdown open so the operator can see + retry.
        // The toast layer (caller) surfaces the error message.
      } finally {
        setCreating(false);
      }
    };

    const onKeyDown = (e: KeyboardEvent<HTMLInputElement>) => {
      if (e.key === "ArrowDown") {
        e.preventDefault();
        if (!open) setOpen(true);
        setActive((i) => Math.min(i + 1, Math.max(0, totalRows - 1)));
      } else if (e.key === "ArrowUp") {
        e.preventDefault();
        setActive((i) => Math.max(i - 1, 0));
      } else if (e.key === "Enter") {
        if (!open) return;
        e.preventDefault();
        if (canCreate && active === filtered.length) {
          void handleCreate();
        } else if (filtered[active]) {
          commitOption(filtered[active]);
        }
      } else if (e.key === "Escape") {
        setOpen(false);
      }
    };

    const inputClass = cn(
      "h-7 px-2 text-[12px] bg-surface-2 border border-border rounded",
      "focus:outline-none focus:ring-2 focus:ring-accent",
      "flex-1 min-w-[140px]",
      "disabled:opacity-50",
      className,
    );

    return (
      <div ref={containerRef} className="relative inline-flex flex-1 min-w-[140px]">
        <input
          ref={setRefs}
          id={id}
          role="combobox"
          aria-expanded={open}
          aria-controls={id ? `${id}-listbox` : undefined}
          aria-label={ariaLabel}
          aria-autocomplete="list"
          className={inputClass}
          value={value}
          placeholder={placeholder}
          disabled={disabled}
          onFocus={() => setOpen(true)}
          onChange={(e) => {
            onChange(e.target.value);
            setOpen(true);
          }}
          onKeyDown={onKeyDown}
          autoComplete="off"
        />
        {open && (filtered.length > 0 || canCreate) ? (
          <ul
            role="listbox"
            id={id ? `${id}-listbox` : undefined}
            className={cn(
              "absolute z-30 top-full left-0 right-0 mt-1",
              "max-h-60 overflow-y-auto",
              "bg-surface border border-border rounded-md shadow-lg",
              "py-1 text-[12px]",
            )}
          >
            {filtered.map((opt, idx) => (
              <li
                key={opt}
                role="option"
                aria-selected={idx === active}
                className={cn(
                  "px-2 py-1 cursor-pointer font-mono",
                  idx === active
                    ? "bg-active text-text"
                    : "text-text-2 hover:bg-surface-2",
                )}
                onMouseEnter={() => setActive(idx)}
                onMouseDown={(e) => {
                  // Use mousedown to fire before the input's blur.
                  e.preventDefault();
                  commitOption(opt);
                }}
              >
                {opt}
              </li>
            ))}
            {canCreate ? (
              <li
                role="option"
                aria-selected={active === filtered.length}
                className={cn(
                  "px-2 py-1 cursor-pointer flex items-center gap-1.5",
                  "border-t border-border",
                  active === filtered.length
                    ? "bg-active text-text"
                    : "text-text-2 hover:bg-surface-2",
                  creating && "opacity-50 cursor-progress",
                )}
                onMouseEnter={() => setActive(filtered.length)}
                onMouseDown={(e) => {
                  e.preventDefault();
                  void handleCreate();
                }}
              >
                <Icon name="plus" size={11} />
                <span>
                  {creating ? "Creating…" : `Create ${createNoun}:`}{" "}
                  <span className="font-mono">{value.trim()}</span>
                </span>
              </li>
            ) : null}
          </ul>
        ) : null}
      </div>
    );
  },
);
