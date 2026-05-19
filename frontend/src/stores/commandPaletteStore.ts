/**
 * v1.9 UI/UX Sprint 1 (5a) — command-palette open/closed state.
 *
 * Held in zustand (not React state) so any component — TopNav,
 * Sidebar, PageHeader, future ⌘K affordances — can open the
 * palette without a context provider or prop drilling.
 *
 * Not persisted: opening the palette is always a fresh state.
 */

import { create } from "zustand";

interface CommandPaletteState {
  open: boolean;
  setOpen: (open: boolean) => void;
  toggle: () => void;
}

export const useCommandPaletteStore = create<CommandPaletteState>((set, get) => ({
  open: false,
  setOpen: (open) => set({ open }),
  toggle: () => set({ open: !get().open }),
}));
