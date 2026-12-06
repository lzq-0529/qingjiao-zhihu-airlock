/** Geometry helpers for dragging / resizing normalized PDF boxes. */

export const RESIZE_HANDLES = ["nw", "n", "ne", "e", "se", "s", "sw", "w"];

const MIN_SIZE = 0.005;

export function clamp01(value) {
  return Math.min(1, Math.max(0, Number(value) || 0));
}

export function normalizeBBox(bbox) {
  const [a, b, c, d] = (bbox || []).map(Number);
  if (![a, b, c, d].every(Number.isFinite)) return null;
  const round = (value) => Math.round(clamp01(value) * 1e6) / 1e6;
  const x0 = round(Math.min(a, c));
  const y0 = round(Math.min(b, d));
  const x1 = round(Math.max(a, c));
  const y1 = round(Math.max(b, d));
  if (x1 - x0 < MIN_SIZE || y1 - y0 < MIN_SIZE) return null;
  return [x0, y0, x1, y1];
}

export function moveBBox(bbox, dx, dy) {
  const box = normalizeBBox(bbox);
  if (!box) return null;
  const [x0, y0, x1, y1] = box;
  const width = x1 - x0;
  const height = y1 - y0;
  let nextX0 = x0 + dx;
  let nextY0 = y0 + dy;
  nextX0 = Math.min(Math.max(0, nextX0), 1 - width);
  nextY0 = Math.min(Math.max(0, nextY0), 1 - height);
  return normalizeBBox([nextX0, nextY0, nextX0 + width, nextY0 + height]);
}

export function resizeBBox(bbox, handle, pointer) {
  const box = normalizeBBox(bbox);
  if (!box || !handle) return null;
  let [x0, y0, x1, y1] = box;
  const x = clamp01(pointer?.x);
  const y = clamp01(pointer?.y);
  if (handle.includes("w")) x0 = x;
  if (handle.includes("e")) x1 = x;
  if (handle.includes("n")) y0 = y;
  if (handle.includes("s")) y1 = y;
  if (x1 - x0 < MIN_SIZE) {
    if (handle.includes("w")) x0 = x1 - MIN_SIZE;
    else x1 = x0 + MIN_SIZE;
  }
  if (y1 - y0 < MIN_SIZE) {
    if (handle.includes("n")) y0 = y1 - MIN_SIZE;
    else y1 = y0 + MIN_SIZE;
  }
  return normalizeBBox([x0, y0, x1, y1]);
}

export function boxesEqual(a, b, epsilon = 1e-6) {
  if (!a || !b || a.length !== 4 || b.length !== 4) return false;
  return a.every((value, index) => Math.abs(Number(value) - Number(b[index])) <= epsilon);
}
