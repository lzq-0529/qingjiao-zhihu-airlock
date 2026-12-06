import React, { useEffect, useRef } from "react";
import "./ui.css";

/**
 * Modal shell on top of the native <dialog>. The browser handles the focus trap, the
 * inert page behind it, the top layer and Esc; this only adds backdrop click and a
 * consistent look. Mount it to open it, unmount it to close it.
 */
export function Modal({ onClose, label, width = 440, initialFocus, children }) {
  const dialogRef = useRef(null);

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return undefined;
    if (!dialog.open) dialog.showModal();
    initialFocus?.current?.focus();
    return () => {
      if (dialog.open) dialog.close();
    };
    // Only on mount: the dialog is opened by mounting it.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  return (
    <dialog
      ref={dialogRef}
      className="ui-dialog"
      aria-label={label}
      style={{ "--ui-dialog-width": `${width}px` }}
      onCancel={(event) => {
        event.preventDefault();
        onClose();
      }}
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      {children}
    </dialog>
  );
}
