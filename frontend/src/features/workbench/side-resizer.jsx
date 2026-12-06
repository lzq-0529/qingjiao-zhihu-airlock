import React, { useRef, useState } from "react";
import { SIDE_WIDTHS, clampSideWidth, dragSideWidth } from "./side-width";

// Drag handle between a side panel and the document pane. Arrow keys nudge it, double-click resets it.
export function SideResizer({ side, width, room, onChange, onCommit, label }) {
  const [dragging, setDragging] = useState(false);
  const dragRef = useRef(null);

  function finish(next) {
    onChange(next);
    onCommit(next);
  }

  function onPointerDown(event) {
    if (event.button !== 0) return;
    event.preventDefault();
    event.currentTarget.setPointerCapture(event.pointerId);
    dragRef.current = { x: event.clientX, width, room: room(), last: width };
    document.body.classList.add("is-resizing-x");
    setDragging(true);
  }

  function onPointerMove(event) {
    const drag = dragRef.current;
    if (!drag) return;
    drag.last = dragSideWidth(side, drag.width, event.clientX - drag.x, drag.room);
    onChange(drag.last);
  }

  function onPointerUp() {
    const drag = dragRef.current;
    if (!drag) return;
    dragRef.current = null;
    document.body.classList.remove("is-resizing-x");
    setDragging(false);
    finish(drag.last);
  }

  function onKeyDown(event) {
    const step = event.shiftKey ? 48 : 16;
    const delta = event.key === "ArrowLeft" ? -step : event.key === "ArrowRight" ? step : 0;
    if (!delta) return;
    event.preventDefault();
    finish(dragSideWidth(side, width, delta, room()));
  }

  return (
    <div
      className={`side-resizer${dragging ? " dragging" : ""}`}
      role="separator"
      aria-orientation="vertical"
      aria-label={label}
      aria-valuenow={width}
      aria-valuemin={SIDE_WIDTHS[side].min}
      aria-valuemax={SIDE_WIDTHS[side].max}
      tabIndex={0}
      title="拖动调整宽度，双击恢复默认"
      onPointerDown={onPointerDown}
      onPointerMove={onPointerMove}
      onPointerUp={onPointerUp}
      onPointerCancel={onPointerUp}
      onKeyDown={onKeyDown}
      onDoubleClick={() => finish(clampSideWidth(side, SIDE_WIDTHS[side].initial, room()))}
    />
  );
}
