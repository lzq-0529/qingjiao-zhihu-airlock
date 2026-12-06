export const SIDE_WIDTHS = {
  left: { initial: 260, min: 200, max: 560 },
  right: { initial: 400, min: 300, max: 680 },
};

// The document pane in the middle keeps at least this much room whatever the sides ask for,
// so the single-pane header ("原件预览 / 脱敏预览" + redaction controls) never wraps onto two lines.
export const MAIN_MIN_WIDTH = 540;

const STORAGE_KEY = "szzz.sideWidths";

export function clampSideWidth(side, width, room = Infinity) {
  const { initial, min, max } = SIDE_WIDTHS[side];
  const value = Number.isFinite(width) ? width : initial;
  return Math.round(Math.max(min, Math.min(max, room, value)));
}

// Dragging the left handle right widens the left side; dragging the right handle right narrows the right side.
export function dragSideWidth(side, startWidth, deltaX, room) {
  return clampSideWidth(side, side === "left" ? startWidth + deltaX : startWidth - deltaX, room);
}

export function loadSideWidths(storage = globalThis.localStorage) {
  try {
    const raw = JSON.parse(storage?.getItem(STORAGE_KEY) || "null");
    return { left: clampSideWidth("left", raw?.left), right: clampSideWidth("right", raw?.right) };
  } catch {
    return { left: SIDE_WIDTHS.left.initial, right: SIDE_WIDTHS.right.initial };
  }
}

export function saveSideWidths(widths, storage = globalThis.localStorage) {
  try {
    storage?.setItem(STORAGE_KEY, JSON.stringify(widths));
  } catch {
    /* keep the current-session layout */
  }
}
