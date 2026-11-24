// World (metres, map frame, y up) <-> screen (pixels, y down). Pure functions, unit-tested.

export interface View {
  /** World point shown at the centre of the canvas. */
  cx: number;
  cy: number;
  /** Pixels per metre. */
  scale: number;
  width: number;
  height: number;
}

export type Bounds = [xmin: number, ymin: number, xmax: number, ymax: number];

export const MIN_SCALE = 2;
export const MAX_SCALE = 400;
/** AGV chassis 600 x 450 mm (MASTER_PROMPT section 2). */
export const AGV_LENGTH_M = 0.6;
export const AGV_WIDTH_M = 0.45;

export function worldToScreen(v: View, x: number, y: number): [number, number] {
  return [(x - v.cx) * v.scale + v.width / 2, v.height / 2 - (y - v.cy) * v.scale];
}

export function screenToWorld(v: View, sx: number, sy: number): [number, number] {
  return [(sx - v.width / 2) / v.scale + v.cx, (v.height / 2 - sy) / v.scale + v.cy];
}

/** Zoom by `factor` keeping the world point under (sx, sy) fixed. */
export function zoomAt(v: View, sx: number, sy: number, factor: number): View {
  const scale = Math.min(MAX_SCALE, Math.max(MIN_SCALE, v.scale * factor));
  const [wx, wy] = screenToWorld(v, sx, sy);
  const next = { ...v, scale };
  const [nx, ny] = screenToWorld(next, sx, sy);
  return { ...next, cx: next.cx + (wx - nx), cy: next.cy + (wy - ny) };
}

export function panBy(v: View, dxPx: number, dyPx: number): View {
  return { ...v, cx: v.cx - dxPx / v.scale, cy: v.cy + dyPx / v.scale };
}

/** View that shows `b` with `marginPx` on every side. */
export function fitBounds(v: View, b: Bounds, marginPx = 40): View {
  const w = Math.max(b[2] - b[0], 1);
  const h = Math.max(b[3] - b[1], 1);
  const scale = Math.min(
    MAX_SCALE,
    Math.max(MIN_SCALE, Math.min((v.width - 2 * marginPx) / w, (v.height - 2 * marginPx) / h)),
  );
  return { ...v, scale, cx: (b[0] + b[2]) / 2, cy: (b[1] + b[3]) / 2 };
}

/** Corners of the AGV footprint (world), counter-clockwise from front-left. */
export function footprint(x: number, y: number, theta: number, length = AGV_LENGTH_M, width = AGV_WIDTH_M): [number, number][] {
  const c = Math.cos(theta);
  const s = Math.sin(theta);
  const hl = length / 2;
  const hw = width / 2;
  const local: [number, number][] = [
    [hl, hw],
    [-hl, hw],
    [-hl, -hw],
    [hl, -hw],
  ];
  return local.map(([lx, ly]) => [x + c * lx - s * ly, y + s * lx + c * ly]);
}

/** Point-in-footprint test (for click selection), with a margin in metres. */
export function hitsAgv(px: number, py: number, x: number, y: number, theta: number, marginM = 0.1): boolean {
  const c = Math.cos(-theta);
  const s = Math.sin(-theta);
  const lx = c * (px - x) - s * (py - y);
  const ly = s * (px - x) + c * (py - y);
  return Math.abs(lx) <= AGV_LENGTH_M / 2 + marginM && Math.abs(ly) <= AGV_WIDTH_M / 2 + marginM;
}

/** World points of a laser scan (ranges in mm, 0 = no return). */
export function scanPoints(
  pose: { x: number; y: number; theta: number },
  angleMin: number,
  angleIncrement: number,
  rangesMm: number[],
): [number, number][] {
  const out: [number, number][] = [];
  rangesMm.forEach((mm, i) => {
    if (mm <= 0) return;
    const a = pose.theta + angleMin + i * angleIncrement;
    const r = mm / 1000;
    out.push([pose.x + r * Math.cos(a), pose.y + r * Math.sin(a)]);
  });
  return out;
}

/** Closest point (e.g. a route-graph node) within `maxDist` metres, or null. */
export function nearestWithin<T extends { x: number; y: number }>(items: readonly T[], x: number, y: number, maxDist: number): T | null {
  let best: T | null = null;
  let bestD = maxDist;
  for (const it of items) {
    const d = Math.hypot(it.x - x, it.y - y);
    if (d <= bestD) {
      best = it;
      bestD = d;
    }
  }
  return best;
}

/** Heading (rad, map frame) of a drag from (x0, y0) to (x1, y1); null for a click without a real drag. */
export function dragHeading(x0: number, y0: number, x1: number, y1: number, minDist = 0.2): number | null {
  if (Math.hypot(x1 - x0, y1 - y0) < minDist) return null;
  return Math.atan2(y1 - y0, x1 - x0);
}
