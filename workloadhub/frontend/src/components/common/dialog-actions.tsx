"use client";

// Shared — used by several features (not tied to one of F1–F25)

import { Button } from "@/components/ui/button";
import { DialogFooter } from "@/components/ui/dialog";

/** Dialog footer: "Cancel" plus the primary action (its label is the children). */
export function DialogActions({
  onCancel, onConfirm, disabled, children,
}: {
  onCancel: () => void;
  onConfirm: () => void;
  disabled?: boolean;
  children: React.ReactNode;
}) {
  return (
    <DialogFooter className="gap-2">
      <Button variant="outline" className="bg-card" onClick={onCancel}>Cancel</Button>
      <Button className="bg-brand text-white hover:bg-brand/90" onClick={onConfirm} disabled={disabled}>
        {children}
      </Button>
    </DialogFooter>
  );
}

/** Footer for a dialog that wraps a <form>: "Cancel" plus a submit button (its label is the children). */
export function FormDialogActions({
  onCancel, disabled, children,
}: {
  onCancel: () => void;
  disabled?: boolean;
  children: React.ReactNode;
}) {
  return (
    <DialogFooter className="mt-5">
      <Button type="button" variant="outline" size="sm" onClick={onCancel}>Cancel</Button>
      <Button type="submit" size="sm" className="bg-brand text-white hover:bg-brand/90" disabled={disabled}>
        {children}
      </Button>
    </DialogFooter>
  );
}
