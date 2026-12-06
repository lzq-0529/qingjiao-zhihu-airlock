// Box-first adaptive font sizing and box de-overlapping for live PDF masks,
// mirroring LocalMask's padding + binary-search glyph fitting + centering.

const MIN_READABLE_CAP = 8;
const PAD_X_RATIO = 0.06;
const PAD_Y_RATIO = 0.04;
const PRESERVE_HEIGHT_RATIO = 0.92;
const MEASURE_REF_SIZE = 100;

let _measureCanvas = null;
const _ratioCache = new Map();

export function estimateTextWidth(text, fontSize) {
  let units = 0;
  for (const ch of String(text || "")) {
    units += /[\u4e00-\u9fff\u3000-\u303f\uff00-\uffef]/.test(ch) ? 1 : 0.58;
  }
  return units * fontSize;
}

export function measureMaskTextWidth(
  text,
  fontSize,
  fontDescriptor = "600 100px ui-monospace, SFMono-Regular, Menlo, Consolas, monospace"
) {
  const str = String(text || "");
  if (!str) return 0;
  const cacheKey = `${fontDescriptor}\0${str}`;
  let ratio = _ratioCache.get(cacheKey);
  if (ratio === undefined) {
    if (typeof document === "undefined") {
      return estimateTextWidth(str, fontSize);
    }
    _measureCanvas ??= document.createElement("canvas");
    const ctx = _measureCanvas.getContext("2d");
    if (!ctx) {
      return estimateTextWidth(str, fontSize);
    }
    ctx.font = fontDescriptor;
    const measured = ctx.measureText(str).width;
    if (!Number.isFinite(measured) || measured <= 0) {
      return estimateTextWidth(str, fontSize);
    }
    ratio = measured / MEASURE_REF_SIZE;
    if (_ratioCache.size > 2000) _ratioCache.clear();
    _ratioCache.set(cacheKey, ratio);
  }
  return ratio * fontSize;
}

export function fitBoxFontSize(
  text,
  {
    width,
    height,
    maxSize = 28,
    heightRatio = 0.72,
    preserveSize = false,
    fontDescriptor = "600 100px ui-monospace, SFMono-Regular, Menlo, Consolas, monospace",
    measureWidth = measureMaskTextWidth,
  } = {}
) {
  const clean = String(text || "").trim();
  const w = Number(width) || 0;
  const h = Number(height) || 0;
  const availW = Math.max(0, w - Math.max(1, w * PAD_X_RATIO) * 2);
  const availH = Math.max(0, h - Math.max(1, h * PAD_Y_RATIO) * 2);
  if (!clean || availW <= 0 || availH <= 0) return 1;

  const floorCap = Math.max(1, Math.min(MIN_READABLE_CAP, availH));
  const targetRatio = preserveSize ? PRESERVE_HEIGHT_RATIO : heightRatio;
  const maxCap = Math.max(
    floorCap,
    Math.min(Math.max(floorCap, Math.min(maxSize, availH)), h * targetRatio)
  );

  let low = 1;
  let high = Math.max(1, Math.floor(maxCap));
  let best = 0;
  while (low <= high) {
    const mid = low + Math.floor((high - low) / 2);
    if (measureWidth(clean, mid, fontDescriptor) <= availW) {
      best = mid;
      low = mid + 1;
    } else {
      high = mid - 1;
    }
  }
  const fitted = best > 0 ? best : Math.max(1, Math.min(availW, availH));
  return Math.round(fitted * 10) / 10;
}

export function visualRegionLabelBox(width, height) {
  const w = Math.max(1, Number(width) || 1);
  const h = Math.max(1, Number(height) || 1);
  const upright = h <= w * 1.8;
  return {
    width: upright ? w * 0.8 : w * 0.28,
    height: upright ? h * 0.28 : h * 0.8,
  };
}

export function deoverlapMaskBoxes(entries) {
  if (!Array.isArray(entries) || entries.length <= 1) return entries || [];
  const boxes = entries.map((entry) => ({
    x0: Number(entry.x) || 0,
    y0: Number(entry.y) || 0,
    x1: (Number(entry.x) || 0) + Math.max(0, Number(entry.width) || 0),
    y1: (Number(entry.y) || 0) + Math.max(0, Number(entry.height) || 0),
    text: String(entry.text || ""),
  }));
  const dropped = new Set();
  for (let i = 0; i < boxes.length; i += 1) {
    if (dropped.has(i)) continue;
    for (let j = i + 1; j < boxes.length; j += 1) {
      if (dropped.has(j)) continue;
      const a = boxes[i];
      const b = boxes[j];
      const ovX = Math.min(a.x1, b.x1) - Math.max(a.x0, b.x0);
      const ovY = Math.min(a.y1, b.y1) - Math.max(a.y0, b.y0);
      if (ovX <= 0 || ovY <= 0) continue;
      const inter = ovX * ovY;
      const areaA = Math.max((a.x1 - a.x0) * (a.y1 - a.y0), 0.1);
      const areaB = Math.max((b.x1 - b.x0) * (b.y1 - b.y0), 0.1);
      if (a.text === b.text && inter / Math.min(areaA, areaB) >= 0.55) {
        if (areaA >= areaB) {
          dropped.add(j);
        } else {
          dropped.add(i);
          break;
        }
        continue;
      }
      const minW = Math.max(Math.min(a.x1 - a.x0, b.x1 - b.x0), 0.1);
      const minH = Math.max(Math.min(a.y1 - a.y0, b.y1 - b.y0), 0.1);
      if (ovY / minH >= 0.45 && ovX > 0 && ovX < minW * 0.65) {
        if (a.x0 < b.x0) {
          const mid = (a.x1 + b.x0) / 2;
          if (mid - a.x0 >= 4 && b.x1 - mid >= 4) {
            a.x1 = mid - 0.5;
            b.x0 = mid + 0.5;
          }
        } else if (b.x0 < a.x0) {
          const mid = (b.x1 + a.x0) / 2;
          if (mid - b.x0 >= 4 && a.x1 - mid >= 4) {
            b.x1 = mid - 0.5;
            a.x0 = mid + 0.5;
          }
        }
      } else if (ovX / minW >= 0.25 && ovY > 0 && ovY < minH * 0.65) {
        if (a.y0 < b.y0) {
          const mid = (a.y1 + b.y0) / 2;
          if (mid - a.y0 >= 4 && b.y1 - mid >= 4) {
            a.y1 = mid - 0.5;
            b.y0 = mid + 0.5;
          }
        } else if (b.y0 < a.y0) {
          const mid = (b.y1 + a.y0) / 2;
          if (mid - b.y0 >= 4 && a.y1 - mid >= 4) {
            b.y1 = mid - 0.5;
            a.y0 = mid + 0.5;
          }
        }
      }
    }
  }
  return entries.map((entry, idx) => {
    if (dropped.has(idx)) return null;
    const b = boxes[idx];
    return {
      ...entry,
      x: b.x0,
      y: b.y0,
      width: Math.max(1, b.x1 - b.x0),
      height: Math.max(1, b.y1 - b.y0),
    };
  });
}
