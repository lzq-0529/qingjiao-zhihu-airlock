function clamp(value, min, max) {
  return Math.min(max, Math.max(min, value));
}

export function weightedTextUnits(text, width) {
  const safeWidth = Number.isFinite(Number(width)) && Number(width) > 0 ? Number(width) : 0;
  const units = Array.from(String(text || ""));
  const weights = units.map((char) => (char.codePointAt(0) > 127 ? 1 : 0.55));
  const total = Math.max(weights.reduce((sum, value) => sum + value, 0), 0.01);
  let advance = 0;
  return units.map((ch, index) => {
    const offset = safeWidth * advance / total;
    const unitWidth = safeWidth * weights[index] / total;
    advance += weights[index];
    return { ch, offset, width: unitWidth };
  });
}

function groupCharsIntoLines(chars, medH) {
  const sorted = [...chars].sort(
    (a, b) => a.y + a.height / 2 - (b.y + b.height / 2) || a.x - b.x
  );
  const rows = [];
  for (const c of sorted) {
    const cy = c.y + c.height / 2;
    const chH = c.height > 0 ? c.height : medH;
    const row = rows.find(
      (r) => Math.abs(r.cy - cy) <= Math.max(4, Math.min(r.medH, chH) * 0.55)
    );
    if (!row) {
      rows.push({
        chars: [c],
        y0: c.y,
        y1: c.y + chH,
        cy,
        medH: chH,
      });
    } else {
      row.chars.push(c);
      row.y0 = Math.min(row.y0, c.y);
      row.y1 = Math.max(row.y1, c.y + chH);
      row.cy = (row.y0 + row.y1) / 2;
    }
  }
  rows.sort((a, b) => a.cy - b.cy);
  for (const row of rows) {
    row.chars.sort((a, b) => a.x - b.x);
    const segments = [];
    const gapLimit = Math.max(40, (row.medH || medH) * 4.5);
    for (const c of row.chars) {
      const right = c.x + Math.max(0, c.width || 0);
      const prev = segments[segments.length - 1];
      if (!prev || c.x - prev.x1 > gapLimit) {
        segments.push({ chars: [c], x0: c.x, x1: right });
      } else {
        prev.chars.push(c);
        prev.x0 = Math.min(prev.x0, c.x);
        prev.x1 = Math.max(prev.x1, right);
      }
    }
    row.segments = segments;
  }
  return rows;
}

function closestSegment(segments, x) {
  if (!segments || !segments.length) return null;
  let best = segments[0];
  let bestDist = Infinity;
  for (const seg of segments) {
    const dist = x < seg.x0 ? seg.x0 - x : x > seg.x1 ? x - seg.x1 : 0;
    if (dist < bestDist) {
      bestDist = dist;
      best = seg;
    }
  }
  return best;
}

export function selectCharsInBox(
  chars,
  box,
  pageWidth,
  pageHeight,
  startPoint = null,
  endPoint = null
) {
  if (!Array.isArray(chars) || !chars.length || !(pageWidth > 0 && pageHeight > 0) || !box) {
    return { text: "", chars: [], inkBox: null, bboxes: [] };
  }
  const start =
    startPoint && Number.isFinite(startPoint.x) && Number.isFinite(startPoint.y)
      ? startPoint
      : { x: box.x0, y: box.y0 };
  const end =
    endPoint && Number.isFinite(endPoint.x) && Number.isFinite(endPoint.y)
      ? endPoint
      : { x: box.x1, y: box.y1 };

  const sx = start.x * pageWidth;
  const sy = start.y * pageHeight;
  const ex = end.x * pageWidth;
  const ey = end.y * pageHeight;
  const rx0 = Math.min(sx, ex);
  const ry0 = Math.min(sy, ey);
  const rx1 = Math.max(sx, ex);
  const ry1 = Math.max(sy, ey);

  const heights = chars
    .map((c) => c.height)
    .filter((h) => h > 0)
    .sort((a, b) => a - b);
  const medH = heights.length ? heights[Math.floor(heights.length / 2)] : 12;
  const rows = groupCharsIntoLines(chars, medH);
  const singleLine = ry1 - ry0 < medH * 0.65;

  const pickedRows = [];
  if (singleLine) {
    for (const row of rows) {
      if (!(row.y0 <= ry1 + 2 && row.y1 >= ry0 - 2)) continue;
      const rowChars = row.chars.filter((c) => {
        const cx = c.x + c.width / 2;
        return rx0 <= cx && cx <= rx1 && c.y <= ry1 + 2 && c.y + c.height >= ry0 - 2;
      });
      if (rowChars.length) pickedRows.push(rowChars);
    }
  } else {
    const touchedRows = rows.filter(
      (row) =>
        row.y1 >= ry0 &&
        row.y0 <= ry1 &&
        row.cy >= ry0 - medH * 0.38 &&
        row.cy <= ry1 + medH * 0.38
    );
    if (touchedRows.length === 1) {
      const rowChars = touchedRows[0].chars.filter((c) => {
        const cx = c.x + c.width / 2;
        return rx0 <= cx && cx <= rx1;
      });
      if (rowChars.length) pickedRows.push(rowChars);
    } else if (touchedRows.length >= 2) {
      const pTop = sy <= ey ? { x: sx, y: sy } : { x: ex, y: ey };
      const pBottom = sy <= ey ? { x: ex, y: ey } : { x: sx, y: sy };
      const firstRow = touchedRows[0];
      const lastRow = touchedRows[touchedRows.length - 1];
      const firstSeg = closestSegment(firstRow.segments, pTop.x);
      const lastSeg = closestSegment(lastRow.segments, pBottom.x);
      const colX0 = (firstSeg && lastSeg ? Math.min(firstSeg.x0, lastSeg.x0) : rx0) - medH * 1.5;
      const colX1 = (firstSeg && lastSeg ? Math.max(firstSeg.x1, lastSeg.x1) : rx1) + medH * 1.5;

      const columnCharsForRow = (row) =>
        row.segments
          .filter((seg) => seg.x1 >= colX0 && seg.x0 <= colX1)
          .flatMap((seg) => seg.chars);

      const firstChars = columnCharsForRow(firstRow).filter((c) => c.x + c.width / 2 >= pTop.x);
      const lastChars = columnCharsForRow(lastRow).filter((c) => c.x + c.width / 2 <= pBottom.x);

      if (firstChars.length > 0) {
        pickedRows.push(firstChars);
      }
      for (let i = 1; i < touchedRows.length - 1; i += 1) {
        const midChars = columnCharsForRow(touchedRows[i]);
        if (midChars.length) pickedRows.push(midChars);
      }
      if (lastChars.length > 0) {
        pickedRows.push(lastChars);
      }
    }
  }

  const picked = pickedRows.flat();
  if (!picked.length) {
    return { text: "", chars: [], inkBox: null, bboxes: [] };
  }
  const bboxes = pickedRows.map((rowChars) => [
    clamp(Math.min(...rowChars.map((c) => c.x)) / pageWidth, 0, 1),
    clamp(Math.min(...rowChars.map((c) => c.y)) / pageHeight, 0, 1),
    clamp(Math.max(...rowChars.map((c) => c.x + c.width)) / pageWidth, 0, 1),
    clamp(Math.max(...rowChars.map((c) => c.y + c.height)) / pageHeight, 0, 1),
  ]);
  const x0 = clamp(Math.min(...picked.map((c) => c.x)) / pageWidth, 0, 1);
  const y0 = clamp(Math.min(...picked.map((c) => c.y)) / pageHeight, 0, 1);
  const x1 = clamp(Math.max(...picked.map((c) => c.x + c.width)) / pageWidth, 0, 1);
  const y1 = clamp(Math.max(...picked.map((c) => c.y + c.height)) / pageHeight, 0, 1);
  const text =
    pickedRows.length === 1
      ? pickedRows[0].map((c) => c.ch).join("")
      : pickedRows.map((rowChars) => rowChars.map((c) => c.ch).join("")).join("\n");
  return {
    text,
    chars: picked,
    inkBox: [x0, y0, x1, y1],
    bboxes,
  };
}

export function extractOcrChars(ocrPage, viewport) {
  if (!ocrPage || !(viewport?.width > 0 && viewport?.height > 0)) return [];
  const srcW = Number(ocrPage.width) || 0;
  const srcH = Number(ocrPage.height) || 0;
  if (!(srcW > 0 && srcH > 0)) return [];
  const scaleX = viewport.width / srcW;
  const scaleY = viewport.height / srcH;
  const chars = [];
  if (Array.isArray(ocrPage.chars) && ocrPage.chars.length) {
    for (const entry of ocrPage.chars) {
      const ch = String(entry?.c || "");
      const box = entry?.bbox;
      if (!ch || /\s/.test(ch) || !Array.isArray(box) || box.length !== 4) continue;
      const x = Number(box[0]) * scaleX;
      const y = Number(box[1]) * scaleY;
      const width = Math.max(2, (Number(box[2]) - Number(box[0])) * scaleX);
      const height = Math.max(6, (Number(box[3]) - Number(box[1])) * scaleY);
      chars.push({ ch, x, y, width, height });
    }
    return chars;
  }
  const lines = ocrPage.lines || ocrPage.blocks || [];
  for (const line of lines) {
    const rawText = String(line?.text || "");
    const box = line?.bbox;
    if (!rawText || !Array.isArray(box) || box.length !== 4) continue;
    const x = Number(box[0]) * scaleX;
    const y = Number(box[1]) * scaleY;
    const width = Math.max(4, (Number(box[2]) - Number(box[0])) * scaleX);
    const totalHeight = Math.max(8, (Number(box[3]) - Number(box[1])) * scaleY);
    const subLines = rawText
      .split(/\r?\n/)
      .map((s) => s.trim())
      .filter(Boolean);
    if (!subLines.length) continue;
    const rowHeight = Math.max(8, totalHeight / subLines.length);
    subLines.forEach((subText, rowIndex) => {
      const rowY = y + rowIndex * rowHeight;
      weightedTextUnits(subText, width).forEach((unit) => {
        chars.push({
          ch: unit.ch,
          x: x + unit.offset,
          y: rowY,
          width: unit.width,
          height: rowHeight,
        });
      });
    });
  }
  return chars;
}

export function mergePageCharsWithOcr(baseChars, ocrEntry, viewport, hasOcrContent) {
  const base = Array.isArray(baseChars) ? baseChars : [];
  if (!hasOcrContent) return base;
  const ocrChars = extractOcrChars(ocrEntry, viewport);
  if (!ocrChars.length) return base;
  const isEmbeddedImageOcr = ocrEntry?.source === "embedded_images";
  if (!isEmbeddedImageOcr || base.length < 20) {
    return ocrChars;
  }
  return [...base, ...ocrChars];
}

export function mergeTextCharsToRects(chars) {
  if (!Array.isArray(chars) || !chars.length) return [];
  const lines = [];
  for (const item of chars) {
    const x = Number(item?.x);
    const y = Number(item?.y);
    const width = Math.max(0, Number(item?.width) || 0);
    const height = Math.max(1, Number(item?.height) || 12);
    if (!Number.isFinite(x) || !Number.isFinite(y)) continue;
    const cy = y + height / 2;
    const right = x + width;
    let best = null;
    let bestGap = Infinity;
    for (const candidate of lines) {
      const refH = Math.min(candidate.medH, height);
      if (Math.abs(candidate.cy - cy) > Math.max(4, refH * 0.55)) continue;
      const gap =
        right < candidate.x
          ? candidate.x - right
          : x > candidate.right
            ? x - candidate.right
            : 0;
      const maxGap = Math.max(36, refH * 3.5);
      if (gap <= maxGap && gap < bestGap) {
        best = candidate;
        bestGap = gap;
      }
    }
    if (!best) {
      lines.push({
        x,
        y,
        right,
        bottom: y + height,
        cy,
        medH: height,
      });
      continue;
    }
    best.x = Math.min(best.x, x);
    best.y = Math.min(best.y, y);
    best.right = Math.max(best.right, right);
    best.bottom = Math.max(best.bottom, y + height);
    best.cy = (best.y + best.bottom) / 2;
    best.medH = Math.min(best.medH, height);
  }
  return lines.map((box) => ({
    x: box.x - 2,
    y: box.y - 2.5,
    width: box.right - box.x + 4,
    height: box.bottom - box.y + 5,
  }));
}
