// Factory floor layout for the "Factory" floor style (UI.20): turns the occupancy map into building walls and storage
// racks, or, when no map is available, builds a plausible synthetic hall around the route graph and the AGVs
// (perimeter walls, columns, rack rows that keep clear of every lane). Pure and deterministic; used by the 2D map,
// the 3D fleet view and the cockpit chase view.
import type { RouteGraph } from "../generated/fleet_api";
import type { Rect } from "../map/mapData";

export interface FactoryLayout {
  extent: Rect;
  walls: Rect[];
  racks: Rect[];
  columns: [number, number][];
  /** True when the layout is invented (no floor map): the UI says so. */
  synthetic: boolean;
}

const WALL_EDGE_M = 0.6; // an occupied block this close to the map edge is a building wall
const PAD_M = 4; // synthetic hall margin around graph / AGVs
const RACK_DEPTH_M = 1.1;
const RACK_LEN_M = 5.4;
const RACK_AISLE_M = 2.8;
const LANE_CLEAR_M = 1.0; // extra clearance beyond the half lane width
const COLUMN_SPACING_M = 10;
const WALL_T = 0.3;

/** Split occupied map rectangles into walls (touching the outer edge or very long and thin) and racks. */
export function classifyRects(rects: Rect[], extent: Rect): { walls: Rect[]; racks: Rect[] } {
  const [ex0, ey0, ex1, ey1] = extent;
  const walls: Rect[] = [];
  const racks: Rect[] = [];
  for (const r of rects) {
    const [x0, y0, x1, y1] = r;
    const nearEdge = x0 - ex0 < WALL_EDGE_M || ex1 - x1 < WALL_EDGE_M || y0 - ey0 < WALL_EDGE_M || ey1 - y1 < WALL_EDGE_M;
    const w = x1 - x0;
    const h = y1 - y0;
    const thinLong = Math.min(w, h) < 0.25 && Math.max(w, h) > 4;
    (nearEdge || thinLong ? walls : racks).push(r);
  }
  return { walls, racks };
}

function segDist(px: number, py: number, ax: number, ay: number, bx: number, by: number): number {
  const dx = bx - ax;
  const dy = by - ay;
  const l2 = dx * dx + dy * dy;
  const t = l2 > 0 ? Math.max(0, Math.min(1, ((px - ax) * dx + (py - ay) * dy) / l2)) : 0;
  return Math.hypot(px - (ax + t * dx), py - (ay + t * dy));
}

/** Smallest distance from a rectangle to a segment (sampled on the rectangle; good enough for layout). */
function rectSegDist(r: Rect, ax: number, ay: number, bx: number, by: number): number {
  const [x0, y0, x1, y1] = r;
  let best = Infinity;
  const n = 6;
  for (let i = 0; i <= n; i++)
    for (let j = 0; j <= n; j++) best = Math.min(best, segDist(x0 + ((x1 - x0) * i) / n, y0 + ((y1 - y0) * j) / n, ax, ay, bx, by));
  // the segment may pass through the rectangle
  const mx = (ax + bx) / 2;
  const my = (ay + by) / 2;
  if (mx > x0 && mx < x1 && my > y0 && my < y1) return 0;
  return best;
}

/** Synthetic hall: bounds from the graph nodes and AGV positions, walls, columns and rack rows clear of the lanes. */
export function syntheticLayout(graph: RouteGraph | null, points: [number, number][]): FactoryLayout {
  const nodes = graph?.nodes ?? [];
  const xs = [...nodes.map((n) => n.x), ...points.map((p) => p[0])];
  const ys = [...nodes.map((n) => n.y), ...points.map((p) => p[1])];
  const extent: Rect = xs.length
    ? [Math.min(...xs) - PAD_M, Math.min(...ys) - PAD_M, Math.max(...xs) + PAD_M, Math.max(...ys) + PAD_M]
    : [0, 0, 30, 20];
  const [x0, y0, x1, y1] = extent;
  const walls: Rect[] = [
    [x0, y0, x1, y0 + WALL_T],
    [x0, y1 - WALL_T, x1, y1],
    [x0, y0, x0 + WALL_T, y1],
    [x1 - WALL_T, y0, x1, y1],
  ];
  const byId = new Map(nodes.map((n) => [n.id, n]));
  const lanes = (graph?.lanes ?? []).flatMap((l) => {
    const a = byId.get(l.from);
    const b = byId.get(l.to);
    return a && b ? [{ a, b, clear: l.width_m / 2 + LANE_CLEAR_M }] : [];
  });
  const clearOf = (r: Rect) =>
    lanes.every((l) => rectSegDist(r, l.a.x, l.a.y, l.b.x, l.b.y) > l.clear) &&
    nodes.every((n) => rectSegDist(r, n.x, n.y, n.x, n.y) > 1.2) &&
    points.every(([px, py]) => rectSegDist(r, px, py, px, py) > 1.5);
  const racks: Rect[] = [];
  // Rack rows (pairs back to back, then an aisle), inside the walls.
  for (let y = y0 + 1.2; y + RACK_DEPTH_M * 2 < y1 - 1.2; y += RACK_DEPTH_M * 2 + RACK_AISLE_M) {
    for (let x = x0 + 1.4; x + RACK_LEN_M < x1 - 1.4; x += RACK_LEN_M + 0.4) {
      for (const r of [
        [x, y, x + RACK_LEN_M, y + RACK_DEPTH_M],
        [x, y + RACK_DEPTH_M, x + RACK_LEN_M, y + RACK_DEPTH_M * 2],
      ] as Rect[]) {
        if (clearOf(r)) racks.push(r);
      }
    }
  }
  const columns: [number, number][] = [];
  for (let x = x0 + COLUMN_SPACING_M / 2; x < x1; x += COLUMN_SPACING_M) {
    columns.push([x, y0 + 0.5], [x, y1 - 0.5]);
  }
  return { extent, walls, racks, columns, synthetic: true };
}

/** Layout from the real map when there is one, else synthetic. */
export function factoryLayout(mapRects: Rect[] | null, mapExtent: Rect | null, graph: RouteGraph | null, points: [number, number][]): FactoryLayout {
  if (!mapRects || !mapExtent) return syntheticLayout(graph, points);
  const { walls, racks } = classifyRects(mapRects, mapExtent);
  const [x0, y0, x1, y1] = mapExtent;
  const columns: [number, number][] = [];
  for (let x = x0 + COLUMN_SPACING_M / 2; x < x1; x += COLUMN_SPACING_M) columns.push([x, y0 + 0.9], [x, y1 - 0.9]);
  return { extent: mapExtent, walls, racks, columns, synthetic: false };
}
