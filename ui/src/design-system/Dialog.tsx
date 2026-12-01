import * as DialogPrimitive from "@radix-ui/react-dialog";
import type { ReactNode } from "react";

import { Button } from "./Button";

interface ConfirmDialogProps {
  open: boolean;
  title: string;
  description: ReactNode;
  confirmLabel: string;
  danger?: boolean;
  onConfirm: () => void;
  onOpenChange: (open: boolean) => void;
}

/** Confirmation for dangerous actions only (release E-stop, reboot, ...). Sits below STOP ALL and the safety banners. */
export function ConfirmDialog({ open, title, description, confirmLabel, danger = true, onConfirm, onOpenChange }: ConfirmDialogProps) {
  return (
    <DialogPrimitive.Root open={open} onOpenChange={onOpenChange}>
      <DialogPrimitive.Portal>
        <DialogPrimitive.Overlay className="fcs-overlay fixed inset-0 z-40 bg-black/55 backdrop-blur-sm" />
        <DialogPrimitive.Content className="fcs-dialog glass-3 fixed left-1/2 top-[calc(50%+3.25rem)] z-50 max-h-[calc(100vh-9rem)] w-[30rem] max-w-[92vw] -translate-x-1/2 -translate-y-1/2 overflow-y-auto rounded-xl p-6">
          <DialogPrimitive.Title className="text-heading font-semibold">{title}</DialogPrimitive.Title>
          <DialogPrimitive.Description asChild>
            <div className="mt-2 text-sm leading-relaxed text-muted">{description}</div>
          </DialogPrimitive.Description>
          <div className="mt-6 flex justify-end gap-2">
            <DialogPrimitive.Close asChild>
              <Button>Cancel</Button>
            </DialogPrimitive.Close>
            <Button
              variant={danger ? "dangerSolid" : "primary"}
              onClick={() => {
                onConfirm();
                onOpenChange(false);
              }}
            >
              {confirmLabel}
            </Button>
          </div>
        </DialogPrimitive.Content>
      </DialogPrimitive.Portal>
    </DialogPrimitive.Root>
  );
}
