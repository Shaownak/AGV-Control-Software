// Factory floor layout for the "Factory" floor style (UI.20, synthetic plant UI.21). With a floor map, occupied blocks
// become building walls (at the edge) and racks (inside). Without one, a complete, plausible plant is generated around
// the route graph and the AGVs: perimeter walls with loading docks, a glass office, a green pedestrian walkway with
// zebra crossings where AGV lanes meet it, a structural column grid, production cells (CNC machines, assembly benches,
// fenced robot cells, conveyor lines) on epoxy floor inside the AGV loop and storage (racking, floor pallet bays)
// outside it. Nothing is ever placed on an AGV lane corridor, a route node or an AGV. Pure and deterministic.
import type { RouteGraph } from "../generated/fleet_api";
import type { Rect } from "../map/mapData";

export type MachineKind = "cnc" | "assembly" | "robot" | "conveyor";
export type ZoneKind = "production" | "storage";

export interface Machine {
  rect: Rect;
  kind: MachineKind;
}

export interface Dock {
  /** The roller door in the wall. */
  door: Rect;
  /** Hatched staging apron in front of it. */
  apron: Rect;
}

export interface FactoryLayout {
  extent: Rect;
  walls: Rect[];
  racks: Rect[];
  columns: [number, number][];
  walkways: Rect[];
  /** Zebra crossings where a lane cuts the walkway; `vertical` = stripes run along y. */
  crossings: { rect: Rect; vertical: boolean }[];
  docks: Dock[];
  office: Rect | null;
  machines: Machine[];
  zones: { rect: Rect; kind: ZoneKind }[];
  pallets: Rect[];
  /** True when the layout is invented (no floor map): the UI says so. */
  synthetic: boolean;
}

const WALL_EDGE_M = 0.6;
const WALL_T = 0.3;
const PAD_M = 8; // hall margin around the graph / AGVs
const MIN_W_M = 34;
const MIN_H_M = 24;
const CELL_M = 0.5;
const LANE_CLEAR_M = 0.9; // beyond the half lane width
const NODE_CLEAR_M = 1.4;
const AGV_CLEAR_M = 1.6;
const WALKWAY_W_M = 1.2;
const WALKWAY_INSET_M = 0.5;
const DOCK_W_M = 3.4;
const DOCK_APRON_M = 4;
const DOCK_PITCH_M = 6;
const MAX_DOCKS = 4;
const OFFICE_W_M = 9;
const OFFICE_D_M = 6;
const COLUMN_DX_M = 10;
const COLUMN_DY_M = 9;
const MODULE = { w: 6, h: 4.4, gap: 1.4 };
const SMALL_MODULE = { w: 3.6, h: 2.8, gap: 1.0 };
const RACK_DEPTH_M = 1.1;

/** Split occupied map rectangles into walls (touching the outer edge or very long and thin) and racks. */
export function classifyRects(rects: Rect[], extent: Rect): { walls: Rect[]; racks: Rect[] } {
  const [ex0, ey0, ex1, ey1] = extent;
  const walls: Rect[] = [];
  const racks: Rect[] = [];
  for (const r of rects) {
    const [x0, y0, x1, y1] = r;
    const nearEdge = x0 - ex0 < WALL_EDGE_M || ex1 - x1 < WALL_EDGE_M || y0 - ey0 < WALL_EDGE_M || ey1 - y1 < WALL_EDGE_M;
    const thinLong = Math.min(x1 - x0, y1 - y0) < 0.25 && Math.max(x1 - x0, y1 - y0) > 4;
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

/** Coarse occupancy of the hall: lane corridors / nodes / AGVs are "blocked", placed structures are "used". */
class Plan {
  readonly w: number;
  readonly h: number;
  readonly blocked: Uint8Array;
  readonly used: Uint8Array;
  constructor(readonly extent: Rect) {
    this.w = Math.ceil((extent[2] - extent[0]) / CELL_M);
    this.h = Math.ceil((extent[3] - extent[1]) / CELL_M);
    this.blocked = new Uint8Array(this.w * this.h);
    this.used = new Uint8Array(this.w * this.h);
  }
  private cells(r: Rect, f: (i: number) => boolean): boolean {
    const cx0 = Math.max(0, Math.floor((r[0] - this.extent[0]) / CELL_M));
    const cy0 = Math.max(0, Math.floor((r[1] - this.extent[1]) / CELL_M));
    const cx1 = Math.min(this.w - 1, Math.ceil((r[2] - this.extent[0]) / CELL_M) - 1);
    const cy1 = Math.min(this.h - 1, Math.ceil((r[3] - this.extent[1]) / CELL_M) - 1);
    for (let y = cy0; y <= cy1; y++) for (let x = cx0; x <= cx1; x++) if (!f(y * this.w + x)) return false;
    return true;
  }
  block(test: (x: number, y: number) => boolean): void {
    for (let y = 0; y < this.h; y++)
      for (let x = 0; x < this.w; x++) {
        if (test(this.extent[0] + (x + 0.5) * CELL_M, this.extent[1] + (y + 0.5) * CELL_M)) this.blocked[y * this.w + x] = 1;
      }
  }
  isFree(r: Rect, margin = 0): boolean {
    const m: Rect = [r[0] - margin, r[1] - margin, r[2] + margin, r[3] + margin];
    if (m[0] < this.extent[0] || m[1] < this.extent[1] || m[2] > this.extent[2] || m[3] > this.extent[3]) return false;
    return this.cells(m, (i) => !(this.blocked[i] || this.used[i]));
  }
  isBlocked(x: number, y: number): boolean {
    const cx = Math.floor((x - this.extent[0]) / CELL_M);
    const cy = Math.floor((y - this.extent[1]) / CELL_M);
    return cx >= 0 && cy >= 0 && cx < this.w && cy < this.h && this.blocked[cy * this.w + cx] === 1;
  }
  use(r: Rect): void {
    this.cells(r, (i) => {
      this.used[i] = 1;
      return true;
    });
  }
}

/** Split a walkway strip into free segments and crossings where AGV corridors cut it. */
function walkwayStrip(plan: Plan, r: Rect, horizontal: boolean, out: FactoryLayout): void {
  const [x0, y0, x1, y1] = r;
  const len = horizontal ? x1 - x0 : y1 - y0;
  const steps = Math.ceil(len / CELL_M);
  let start = 0;
  type Mode = "walk" | "cross" | "skip" | null;
  let mode = null as Mode;
  const flush = (end: number) => {
    if (mode == null || end <= start) return;
    const a = start * CELL_M;
    const b = Math.min(len, end * CELL_M);
    const seg: Rect = horizontal ? [x0 + a, y0, x0 + b, y1] : [x0, y0 + a, x1, y0 + b];
    if (mode === "walk") {
      out.walkways.push(seg);
      plan.use(seg);
    } else if (mode === "cross") out.crossings.push({ rect: seg, vertical: horizontal });
  };
  for (let i = 0; i <= steps; i++) {
    let m: Mode = null;
    if (i < steps) {
      const t = (i + 0.5) * CELL_M;
      const px = horizontal ? x0 + t : (x0 + x1) / 2;
      const py = horizontal ? (y0 + y1) / 2 : y0 + t;
      const cell: Rect = [px - 0.2, py - 0.2, px + 0.2, py + 0.2];
      m = plan.isBlocked(px, py) ? "cross" : plan.isFree(cell) ? "walk" : "skip";
    }
    if (m !== mode) {
      flush(i);
      start = i;
      mode = m;
    }
  }
}

/** A complete synthetic plant around the route graph and the AGVs. */
export function syntheticLayout(graph: RouteGraph | null, points: [number, number][]): FactoryLayout {
  const nodes = graph?.nodes ?? [];
  const xs = [...nodes.map((n) => n.x), ...points.map((p) => p[0])];
  const ys = [...nodes.map((n) => n.y), ...points.map((p) => p[1])];
  let extent: Rect = xs.length ? [Math.min(...xs) - PAD_M, Math.min(...ys) - PAD_M, Math.max(...xs) + PAD_M, Math.max(...ys) + PAD_M] : [0, 0, MIN_W_M, MIN_H_M];
  // minimum hall size, centred
  if (extent[2] - extent[0] < MIN_W_M) {
    const c = (extent[0] + extent[2]) / 2;
    extent = [c - MIN_W_M / 2, extent[1], c + MIN_W_M / 2, extent[3]];
  }
  if (extent[3] - extent[1] < MIN_H_M) {
    const c = (extent[1] + extent[3]) / 2;
    extent = [extent[0], c - MIN_H_M / 2, extent[2], c + MIN_H_M / 2];
  }
  const [x0, y0, x1, y1] = extent;
  const out: FactoryLayout = {
    extent,
    walls: [
      [x0, y0, x1, y0 + WALL_T],
      [x0, y1 - WALL_T, x1, y1],
      [x0, y0, x0 + WALL_T, y1],
      [x1 - WALL_T, y0, x1, y1],
    ],
    racks: [],
    columns: [],
    walkways: [],
    crossings: [],
    docks: [],
    office: null,
    machines: [],
    zones: [],
    pallets: [],
    synthetic: true,
  };
  const plan = new Plan(extent);
  const byId = new Map(nodes.map((n) => [n.id, n]));
  const lanes = (graph?.lanes ?? []).flatMap((l) => {
    const a = byId.get(l.from);
    const b = byId.get(l.to);
    return a && b ? [{ a, b, clear: l.width_m / 2 + LANE_CLEAR_M }] : [];
  });
  plan.block(
    (px, py) =>
      lanes.some((l) => segDist(px, py, l.a.x, l.a.y, l.b.x, l.b.y) < l.clear) ||
      nodes.some((n) => Math.hypot(px - n.x, py - n.y) < NODE_CLEAR_M) ||
      points.some(([ax, ay]) => Math.hypot(px - ax, py - ay) < AGV_CLEAR_M),
  );
  plan.use([x0, y0, x1, y0 + WALL_T]);
  plan.use([x0, y1 - WALL_T, x1, y1]);
  plan.use([x0, y0, x0 + WALL_T, y1]);
  plan.use([x1 - WALL_T, y0, x1, y1]);

  // Loading docks on the south wall.
  for (let x = x0 + DOCK_PITCH_M; x + DOCK_W_M < x1 - OFFICE_W_M - 2 && out.docks.length < MAX_DOCKS; x += DOCK_PITCH_M) {
    const apron: Rect = [x, y0 + CELL_M, x + DOCK_W_M, y0 + CELL_M + DOCK_APRON_M]; // one grid cell off the wall
    if (!plan.isFree(apron)) continue;
    out.docks.push({ door: [x, y0, x + DOCK_W_M, y0 + WALL_T], apron });
    plan.use(apron);
  }
  // Glass office in the north-east corner (or any free corner).
  for (const r of [
    [x1 - CELL_M - OFFICE_W_M, y1 - CELL_M - OFFICE_D_M, x1 - CELL_M, y1 - CELL_M],
    [x0 + CELL_M, y1 - CELL_M - OFFICE_D_M, x0 + CELL_M + OFFICE_W_M, y1 - CELL_M],
    [x1 - CELL_M - OFFICE_W_M, y0 + CELL_M, x1 - CELL_M, y0 + CELL_M + OFFICE_D_M],
  ] as Rect[]) {
    if (plan.isFree(r)) {
      out.office = r;
      plan.use(r);
      break;
    }
  }
  // Pedestrian walkway around the hall, inside the walls.
  const wi = WALL_T + WALKWAY_INSET_M;
  walkwayStrip(plan, [x0 + wi, y0 + wi, x1 - wi, y0 + wi + WALKWAY_W_M], true, out);
  walkwayStrip(plan, [x0 + wi, y1 - wi - WALKWAY_W_M, x1 - wi, y1 - wi], true, out);
  walkwayStrip(plan, [x0 + wi, y0 + wi + WALKWAY_W_M, x0 + wi + WALKWAY_W_M, y1 - wi - WALKWAY_W_M], false, out);
  walkwayStrip(plan, [x1 - wi - WALKWAY_W_M, y0 + wi + WALKWAY_W_M, x1 - wi, y1 - wi - WALKWAY_W_M], false, out);

  // Structural column grid.
  for (let cx = x0 + COLUMN_DX_M; cx < x1 - 1; cx += COLUMN_DX_M)
    for (let cy = y0 + COLUMN_DY_M; cy < y1 - 1; cy += COLUMN_DY_M) {
      const r: Rect = [cx - 0.4, cy - 0.4, cx + 0.4, cy + 0.4];
      if (plan.isFree(r)) {
        out.columns.push([cx, cy]);
        plan.use(r);
      }
    }

  // Production inside the AGV loop (graph bounding box), storage outside.
  const gx = nodes.length ? [Math.min(...nodes.map((n) => n.x)), Math.max(...nodes.map((n) => n.x))] : [x0 + 8, x1 - 8];
  const gy = nodes.length ? [Math.min(...nodes.map((n) => n.y)), Math.max(...nodes.map((n) => n.y))] : [y0 + 6, y1 - 6];
  const inside = (r: Rect) => (r[0] + r[2]) / 2 > (gx[0] ?? 0) + 1 && (r[0] + r[2]) / 2 < (gx[1] ?? 0) - 1 && (r[1] + r[3]) / 2 > (gy[0] ?? 0) + 1 && (r[1] + r[3]) / 2 < (gy[1] ?? 0) - 1;
  const production: MachineKind[] = ["cnc", "assembly", "robot", "cnc", "assembly"];
  let pi = 0;
  let si = 0;
  const place = (r: Rect, small: boolean) => {
    if (inside(r)) {
      // a conveyor line where two modules fit side by side
      const twin: Rect = [r[0], r[1], r[2] + (r[2] - r[0]) + (small ? SMALL_MODULE.gap : MODULE.gap), r[3]];
      if (!small && pi % 4 === 3 && plan.isFree(twin, 0.4)) {
        out.machines.push({ rect: [twin[0], twin[1] + 1.4, twin[2], twin[3] - 1.4], kind: "conveyor" });
        out.zones.push({ rect: twin, kind: "production" });
        plan.use(twin);
      } else {
        out.machines.push({ rect: r, kind: production[pi % production.length] ?? "cnc" });
        out.zones.push({ rect: r, kind: "production" });
        plan.use(r);
      }
      pi++;
    } else {
      out.zones.push({ rect: r, kind: "storage" });
      plan.use(r);
      const [rx0, ry0, rx1, ry1] = r;
      if (si % 3 === 2 || small) {
        // floor pallet bay: a grid of pallet stacks
        for (let x = rx0 + 0.3; x + 1.2 <= rx1 - 0.2; x += 1.5) for (let y = ry0 + 0.3; y + 1.0 <= ry1 - 0.2; y += 1.35) out.pallets.push([x, y, x + 1.2, y + 1.0]);
      } else {
        // two back-to-back racking rows along the long side
        const long = rx1 - rx0 >= ry1 - ry0;
        if (long) {
          const cy = (ry0 + ry1) / 2;
          out.racks.push([rx0 + 0.2, cy - RACK_DEPTH_M, rx1 - 0.2, cy], [rx0 + 0.2, cy, rx1 - 0.2, cy + RACK_DEPTH_M]);
        } else {
          const cx = (rx0 + rx1) / 2;
          out.racks.push([cx - RACK_DEPTH_M, ry0 + 0.2, cx, ry1 - 0.2], [cx, ry0 + 0.2, cx + RACK_DEPTH_M, ry1 - 0.2]);
        }
      }
      si++;
    }
  };
  // Racking runs along the walls, just inside the walkway, wherever the wall band is free (warehouse perimeter).
  const band = wi + WALKWAY_W_M + 0.4;
  const RUN_M = 5.4;
  for (let x = x0 + band; x + RUN_M < x1 - band; x += RUN_M + 0.3) {
    for (const r of [
      [x, y0 + band, x + RUN_M, y0 + band + RACK_DEPTH_M],
      [x, y1 - band - RACK_DEPTH_M, x + RUN_M, y1 - band],
    ] as Rect[]) {
      if (plan.isFree(r, 0.3)) {
        out.racks.push(r);
        plan.use(r);
      }
    }
  }
  for (let y = y0 + band + RACK_DEPTH_M + 1.2; y + RUN_M < y1 - band - RACK_DEPTH_M - 1.2; y += RUN_M + 0.3) {
    for (const r of [
      [x0 + band, y, x0 + band + RACK_DEPTH_M, y + RUN_M],
      [x1 - band - RACK_DEPTH_M, y, x1 - band, y + RUN_M],
    ] as Rect[]) {
      if (plan.isFree(r, 0.3)) {
        out.racks.push(r);
        plan.use(r);
      }
    }
  }
  for (const [mod, small] of [
    [MODULE, false],
    [SMALL_MODULE, true],
  ] as const) {
    for (let y = y0 + wi + WALKWAY_W_M + 0.8; y + mod.h < y1 - wi - WALKWAY_W_M - 0.6; y += mod.h + mod.gap)
      for (let x = x0 + wi + WALKWAY_W_M + 0.8; x + mod.w < x1 - wi - WALKWAY_W_M - 0.6; x += mod.w + mod.gap) {
        const r: Rect = [x, y, x + mod.w, y + mod.h];
        if (plan.isFree(r, 0.4)) place(r, small);
      }
  }
  return out;
}

const EMPTY = { walkways: [], crossings: [], docks: [], office: null, machines: [], zones: [], pallets: [] };

/** Layout from the real map when there is one, else synthetic. */
export function factoryLayout(mapRects: Rect[] | null, mapExtent: Rect | null, graph: RouteGraph | null, points: [number, number][]): FactoryLayout {
  if (!mapRects || !mapExtent) return syntheticLayout(graph, points);
  const { walls, racks } = classifyRects(mapRects, mapExtent);
  const [x0, y0, x1, y1] = mapExtent;
  const columns: [number, number][] = [];
  for (let x = x0 + COLUMN_DX_M / 2; x < x1; x += COLUMN_DX_M) columns.push([x, y0 + 0.9], [x, y1 - 0.9]);
  return { extent: mapExtent, walls, racks, columns, ...EMPTY, synthetic: false };
}
