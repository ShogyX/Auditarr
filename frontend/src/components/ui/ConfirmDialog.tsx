/**
 * Themed confirm dialog + ``useConfirm`` hook.
 *
 * A promise-based replacement for ``window.confirm`` so destructive
 * actions get the app's themed Modal (focus trap, Esc, body-scroll
 * lock, dark-mode tokens) instead of the browser's unstyled, off-theme
 * native dialog.
 *
 *   const confirm = useConfirm();
 *   // ...
 *   if (await confirm({ title: `Delete "${name}"?`, confirmLabel: "Delete" })) {
 *     remove.mutate(id);
 *   }
 *
 * The confirm button is NOT auto-focused, so an accidental Enter can't
 * trigger a destructive action — the operator must click (or Tab to it).
 */
import {
  createContext,
  useCallback,
  useContext,
  useState,
  type ReactNode,
} from "react";

import { Button } from "@/components/ui/Button";
import { Modal, ModalBody, ModalFoot, ModalHead } from "@/components/ui/Modal";

export interface ConfirmOptions {
  title: string;
  /** Optional supporting copy under the title. */
  message?: ReactNode;
  confirmLabel?: string;
  cancelLabel?: string;
  /** Style the confirm button as destructive (red). Defaults to true
   *  because nearly every caller is a delete/clear; pass false for a
   *  benign confirmation. */
  destructive?: boolean;
}

type ConfirmFn = (opts: ConfirmOptions) => Promise<boolean>;

const ConfirmContext = createContext<ConfirmFn | null>(null);

/** Fallback when no <ConfirmProvider> is mounted (e.g. isolated unit
 *  tests rendering a component out of the app shell). Defers to the
 *  native dialog so callers still get a real yes/no instead of a
 *  thrown error. The real app always mounts the provider, so this
 *  path never runs in production. */
const fallbackConfirm: ConfirmFn = (opts) =>
  Promise.resolve(
    typeof window !== "undefined" && typeof window.confirm === "function"
      ? window.confirm(opts.title)
      : true,
  );

export function useConfirm(): ConfirmFn {
  return useContext(ConfirmContext) ?? fallbackConfirm;
}

interface PendingConfirm {
  opts: ConfirmOptions;
  resolve: (value: boolean) => void;
}

export function ConfirmProvider({ children }: { children: ReactNode }) {
  const [pending, setPending] = useState<PendingConfirm | null>(null);

  const confirm = useCallback<ConfirmFn>(
    (opts) =>
      new Promise<boolean>((resolve) => {
        setPending({ opts, resolve });
      }),
    [],
  );

  const settle = (result: boolean) => {
    pending?.resolve(result);
    setPending(null);
  };

  const opts = pending?.opts;
  const destructive = opts?.destructive ?? true;

  return (
    <ConfirmContext.Provider value={confirm}>
      {children}
      <Modal
        open={pending !== null}
        onOpenChange={(open) => {
          if (!open) settle(false);
        }}
        size="sm"
        ariaLabel={opts?.title ?? "Confirm"}
      >
        {opts ? (
          <>
            <ModalHead title={opts.title} onClose={() => settle(false)} />
            {opts.message ? (
              <ModalBody className="text-[13px] text-text-2 leading-relaxed">
                {opts.message}
              </ModalBody>
            ) : null}
            <ModalFoot>
              <Button variant="ghost" size="sm" onClick={() => settle(false)}>
                {opts.cancelLabel ?? "Cancel"}
              </Button>
              <Button
                variant={destructive ? "danger" : "primary"}
                size="sm"
                onClick={() => settle(true)}
              >
                {opts.confirmLabel ?? (destructive ? "Delete" : "Confirm")}
              </Button>
            </ModalFoot>
          </>
        ) : null}
      </Modal>
    </ConfirmContext.Provider>
  );
}
