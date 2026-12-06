import React from "react";
import { ConfirmProvider } from "./confirm";
import { ToastProvider } from "./toast";
import { TooltipLayer } from "./tooltip";

export { useConfirm } from "./confirm";
export { useToast } from "./toast";
export { Modal } from "./modal";
export { useDismiss } from "./dismiss";
export { Kbd, ShortcutsDialog } from "./shortcuts-dialog";

export function UiProvider({ children }) {
  return (
    <ToastProvider>
      <ConfirmProvider>
        {children}
        <TooltipLayer />
      </ConfirmProvider>
    </ToastProvider>
  );
}
