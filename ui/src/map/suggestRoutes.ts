// Suggests a route graph for a map: the centre lines of the free floor, where the distance to obstacles is largest.
// distance transform -> floor with enough clearance -> thinning to centre lines -> straight lanes between waypoints.
// Pure. Unexplored space counts as an obstacle. The result is only a proposal: the user edits, saves and publishes it.
import type { RouteLane, RouteNode } from "../generated/fleet_api";
import { DEFAULT_LANE, LANE_WIDTH_MIN_M, snap, SNAP_M } from "./graphEdit";
import type { MapInfo } from "./mapData";

/** Free space kept beside the vehicle. */
export const SIDE_GAP_M = 0.1;
/** Unexplored or occupied? Holes in the scan up to this area are treated as floor when free floor surrounds them. */
const FILL_HOLE_M2 = 0.02;
/** Dead ends shorter than this are noise of the wall outline, not routes. */
const MIN_BRANCH_M = 0.7;
/** Junctions closer than this become one. */
const MERGE_M = 0.4;
/** How far a straight lane may leave the centre line. */
const STRAIGHT_TOL_M = 0.3;
/** Shortest lane worth suggesting in a room too small for centre lines. */
const MIN_LANE_M = 0.5;
const SEED_RADIUS_M = 0.5;
/** Larger maps are computed on a coarser grid (time and memory). */
const MAX_SIDE = 700;
const RAYS = 36;

export interface SuggestInput {
  rgba: Uint8ClampedArray;
  width: number;
  height: number;
  meta: MapInfo;
  /** Widest part of the vehicle across its driving direction. */
  vehicleWidthM: number;
  /** Where the vehicle is or was (tried in order): routes are made in the area around the first usable point. */
  seeds: [number, number][];
}

export type Suggestion = { ok: true; nodes: RouteNode[]; lanes: RouteLane[]; clearanceM: number } | { ok: false; reason: string };

type Pt = [number, number];

/** Distance kept between a lane's centre line and any obstacle. At least half the narrowest allowed lane. */
export function clearanceFor(vehicleWidthM: number): number {
  return Math.max(LANE_WIDTH_MIN_M / 2, vehicleWidthM / 2 + SIDE_GAP_M);
}

interface Floor {
  w: number;
  h: number;
  cell: number;
  x0: number;
  top: number;
  /** Distance (m) from the cell to the nearest obstacle, unexplored cell or map edge. */
  dist: Float32Array;
}

/** Calls `visit` for every connected area of cells where `inside` is true (4-neighbourhood). */
function components(w: number, h: number, inside: (i: number) => boolean, visit: (cells: number[]) => void): void {
  const seen = new Uint8Array(w * h);
  for (let s = 0; s < w * h; s++) {
    if (seen[s] || !inside(s)) continue;
    const cells = [s];
    seen[s] = 1;
    for (let k = 0; k < cells.length; k++) {
      const c = cells[k] ?? 0;
      const x = c % w;
      const next = [x > 0 ? c - 1 : -1, x < w - 1 ? c + 1 : -1, c - w, c + w];
      for (const n of next) {
        if (n < 0 || n >= w * h || seen[n] || !inside(n)) continue;
        seen[n] = 1;
        cells.push(n);
      }
    }
    visit(cells);
  }
}

/** Squared distance transform in one dimension (Felzenszwalb & Huttenlocher). */
function edt1d(f: Float64Array, n: number, d: Float64Array, v: Int32Array, z: Float64Array): void {
  let k = 0;
  v[0] = 0;
  z[0] = -Infinity;
  z[1] = Infinity;
  const at = (a: Float64Array | Int32Array, i: number) => a[i] ?? 0;
  for (let q = 1; q < n; q++) {
    let s: number;
    for (;;) {
      const p = at(v, k);
      s = (at(f, q) + q * q - (at(f, p) + p * p)) / (2 * q - 2 * p);
      if (s > at(z, k) || k === 0) break;
      k--;
    }
    if (s > at(z, k)) k++;
    v[k] = q;
    z[k] = k === 0 ? -Infinity : s;
    z[k + 1] = Infinity;
  }
  k = 0;
  for (let q = 0; q < n; q++) {
    while (at(z, k + 1) < q) k++;
    const p = at(v, k);
    d[q] = (q - p) * (q - p) + at(f, p);
  }
}

function buildFloor({ rgba, width, height, meta }: SuggestInput): Floor {
  const occThr = meta.occupied_thresh ?? 0.65;
  const freeThr = meta.free_thresh ?? 0.196;
  const free = new Uint8Array(width * height);
  const occupied = new Uint8Array(width * height);
  for (let i = 0; i < width * height; i++) {
    const p = (255 - (rgba[i * 4] ?? 0)) / 255;
    if (p >= occThr) occupied[i] = 1;
    else if (p < freeThr) free[i] = 1;
  }
  // Single cells the LiDAR missed are no obstacles. Occupied ones are kept: they may be table legs.
  const maxHole = Math.round(FILL_HOLE_M2 / (meta.resolution_m * meta.resolution_m));
  components(width, height, (i) => !free[i], (cells) => {
    if (cells.length > maxHole) return;
    const edge = cells.some((c) => c % width === 0 || c % width === width - 1 || c < width || c >= width * (height - 1));
    if (!edge && cells.every((c) => !occupied[c])) for (const c of cells) free[c] = 1;
  });
  const step = Math.max(1, Math.ceil(Math.max(width, height) / MAX_SIDE));
  const w = Math.ceil(width / step) + 2; // one blocked cell around the map: its edge is a limit too
  const h = Math.ceil(height / step) + 2;
  const FAR = 1e12;
  const g = new Float64Array(w * h).fill(0);
  for (let y = 0; y < h - 2; y++) {
    for (let x = 0; x < w - 2; x++) {
      let all = true;
      for (let yy = y * step; all && yy < (y + 1) * step; yy++)
        for (let xx = x * step; all && xx < (x + 1) * step; xx++) all = yy < height && xx < width && free[yy * width + xx] === 1;
      if (all) g[(y + 1) * w + x + 1] = FAR;
    }
  }
  const n = Math.max(w, h);
  const f = new Float64Array(n);
  const d = new Float64Array(n);
  const v = new Int32Array(n);
  const z = new Float64Array(n + 1);
  for (let x = 0; x < w; x++) {
    for (let y = 0; y < h; y++) f[y] = g[y * w + x] ?? 0;
    edt1d(f, h, d, v, z);
    for (let y = 0; y < h; y++) g[y * w + x] = d[y] ?? 0;
  }
  const cell = meta.resolution_m * step;
  const dist = new Float32Array(w * h);
  for (let y = 0; y < h; y++) {
    for (let x = 0; x < w; x++) f[x] = g[y * w + x] ?? 0;
    edt1d(f, w, d, v, z);
    for (let x = 0; x < w; x++) dist[y * w + x] = Math.max(0, (Math.sqrt(d[x] ?? 0) - 0.5) * cell);
  }
  return { w, h, cell, x0: meta.origin.x - cell, top: meta.origin.y + height * meta.resolution_m + cell, dist };
}

const toWorld = (f: Floor, i: number): Pt => [f.x0 + ((i % f.w) + 0.5) * f.cell, f.top - (Math.floor(i / f.w) + 0.5) * f.cell];
function toCell(f: Floor, x: number, y: number): number {
  const c = Math.floor((x - f.x0) / f.cell);
  const r = Math.floor((f.top - y) / f.cell);
  return c < 0 || r < 0 || c >= f.w || r >= f.h ? -1 : r * f.w + c;
}

/** True when every point of the straight line keeps `clearance` from obstacles. */
function lineClear(f: Floor, a: Pt, b: Pt, clearance: number): boolean {
  const n = Math.max(1, Math.ceil(Math.hypot(b[0] - a[0], b[1] - a[1]) / (f.cell / 2)));
  for (let k = 0; k <= n; k++) {
    const i = toCell(f, a[0] + ((b[0] - a[0]) * k) / n, a[1] + ((b[1] - a[1]) * k) / n);
    if (i < 0 || (f.dist[i] ?? 0) < clearance) return false;
  }
  return true;
}

const ring = (w: number) => [-w, -w + 1, 1, w + 1, w, w - 1, -1, -w - 1]; // N, NE, E, SE, S, SW, W, NW

/** Zhang-Suen thinning: reduces the area to one-cell-wide centre lines without breaking its connections. */
function thin(m: Uint8Array, w: number, h: number): void {
  const R = ring(w);
  let cells: number[] = [];
  for (let y = 1; y < h - 1; y++) for (let x = 1; x < w - 1; x++) if (m[y * w + x]) cells.push(y * w + x);
  for (let changed = true; changed; ) {
    changed = false;
    for (const pass of [0, 1]) {
      const drop: number[] = [];
      for (const c of cells) {
        const p = R.map((o) => m[c + o] ?? 0);
        const count = p.reduce((s, v) => s + v, 0);
        if (count < 2 || count > 6) continue;
        let turns = 0;
        for (let k = 0; k < 8; k++) if (!p[k] && p[(k + 1) % 8]) turns++;
        if (turns !== 1) continue;
        const [n = 0, , e = 0, , s = 0, , ww = 0] = p;
        if (pass === 0 ? n * e * s === 0 && e * s * ww === 0 : n * e * ww === 0 && n * s * ww === 0) drop.push(c);
      }
      for (const c of drop) m[c] = 0;
      if (drop.length) {
        changed = true;
        cells = cells.filter((c) => m[c]);
      }
    }
  }
}

interface Edge {
  a: number;
  b: number;
  pts: Pt[];
}

const length = (p: Pt[]) => p.reduce((s, q, i) => (i ? s + Math.hypot(q[0] - (p[i - 1]?.[0] ?? 0), q[1] - (p[i - 1]?.[1] ?? 0)) : 0), 0);

/** Follows the centre lines from junction to junction. */
function trace(m: Uint8Array, f: Floor): { pos: Pt[]; edges: Edge[] } {
  const R = ring(f.w);
  const around = (c: number) => R.map((o) => c + o).filter((n) => m[n]);
  const cells: number[] = [];
  m.forEach((v, i) => {
    if (v) cells.push(i);
  });
  const owner = new Map<number, number>();
  const pos: Pt[] = [];
  const addJunction = (seed: number, isEnd: (c: number) => boolean) => {
    const group = [seed];
    owner.set(seed, pos.length);
    for (let k = 0; k < group.length; k++)
      for (const n of around(group[k] ?? 0))
        if (!owner.has(n) && isEnd(n)) {
          owner.set(n, pos.length);
          group.push(n);
        }
    const best = group.reduce((a, b) => ((f.dist[b] ?? 0) > (f.dist[a] ?? 0) ? b : a));
    pos.push(toWorld(f, best));
    return group;
  };
  const special = (c: number) => around(c).length !== 2;
  const groups: number[][] = [];
  for (const c of cells) if (!owner.has(c) && special(c)) groups.push(addJunction(c, special));
  const used = new Set<number>();
  const edges: Edge[] = [];
  const follow = (group: number[], id: number) => {
    for (const g of group) {
      for (const start of around(g)) {
        if (owner.has(start) || used.has(start)) continue;
        const pts: Pt[] = [pos[id] ?? toWorld(f, g)];
        let prev = g;
        let cur = start;
        for (;;) {
          used.add(cur);
          pts.push(toWorld(f, cur));
          const steps = around(cur).filter((n) => n !== prev && !used.has(n));
          const end = steps.find((n) => owner.has(n) && (owner.get(n) !== id || pts.length > 3));
          const next = end ?? steps.find((n) => !owner.has(n));
          if (next === undefined) break;
          if (end !== undefined) {
            const b = owner.get(end) ?? id;
            pts.push(pos[b] ?? toWorld(f, end));
            edges.push({ a: id, b, pts });
            break;
          }
          prev = cur;
          cur = next;
        }
      }
    }
  };
  groups.forEach(follow);
  // Closed rings without a junction (one obstacle in the middle of a room).
  for (const c of cells) {
    if (owner.has(c) || used.has(c)) continue;
    const id = pos.length;
    follow(addJunction(c, () => false), id);
  }
  return { pos, edges };
}

/** Removes short dead ends (shortest first) and joins the lines that met there. */
function prune(edges: Edge[]): Edge[] {
  let list = [...edges];
  const degree = (n: number) => list.reduce((s, e) => s + (e.a === n ? 1 : 0) + (e.b === n ? 1 : 0), 0);
  for (;;) {
    const leaf = list.filter((e) => e.a !== e.b && (degree(e.a) === 1) !== (degree(e.b) === 1) && length(e.pts) < MIN_BRANCH_M).sort((p, q) => length(p.pts) - length(q.pts))[0];
    if (!leaf) return list;
    list = list.filter((e) => e !== leaf);
    const at = degree(leaf.a) ? leaf.a : leaf.b;
    const touching = list.filter((e) => e.a === at || e.b === at);
    const [p, q] = touching;
    if (p && q && touching.length === 2 && p.a !== p.b && q.a !== q.b) {
      const head = p.b === at ? p : { a: p.b, b: p.a, pts: [...p.pts].reverse() };
      const tail = q.a === at ? q : { a: q.b, b: q.a, pts: [...q.pts].reverse() };
      list = [...list.filter((e) => e !== p && e !== q), { a: head.a, b: tail.b, pts: [...head.pts, ...tail.pts.slice(1)] }];
    }
  }
}

/** Fewest straight pieces that stay clear and close to the line (Douglas-Peucker with a clearance check). */
function straighten(f: Floor, pts: Pt[], clearance: number): Pt[] {
  const keep = new Set([0, pts.length - 1]);
  const todo: Pt[] = [[0, pts.length - 1]];
  for (let job = todo.pop(); job; job = todo.pop()) {
    const [i, j] = job;
    if (j - i < 2) continue;
    const a = pts[i] ?? [0, 0];
    const b = pts[j] ?? [0, 0];
    const len = Math.hypot(b[0] - a[0], b[1] - a[1]);
    let far = Math.floor((i + j) / 2);
    let dev = 0;
    for (let k = i + 1; k < j; k++) {
      const p = pts[k] ?? a;
      const d = len > 1e-9 ? Math.abs((b[0] - a[0]) * (a[1] - p[1]) - (a[0] - p[0]) * (b[1] - a[1])) / len : Math.hypot(p[0] - a[0], p[1] - a[1]);
      if (d > dev) {
        dev = d;
        far = k;
      }
    }
    if (dev <= STRAIGHT_TOL_M && lineClear(f, a, b, clearance)) continue;
    keep.add(far);
    todo.push([i, far], [far, j]);
  }
  return [...keep].sort((p, q) => p - q).map((k) => pts[k] ?? [0, 0]);
}

/** The area the routes are made in: the one a seed lies in (or next to), else the largest. */
function pickArea(f: Floor, need: number, seeds: Pt[]): Uint8Array | null {
  const label = new Int32Array(f.w * f.h).fill(-1);
  const areas: number[][] = [];
  components(f.w, f.h, (i) => (f.dist[i] ?? 0) >= need, (cells) => {
    for (const c of cells) label[c] = areas.length;
    areas.push(cells);
  });
  let pick = -1;
  const r = Math.ceil(SEED_RADIUS_M / f.cell);
  for (const [x, y] of seeds) {
    const s = toCell(f, x, y);
    if (s < 0) continue;
    let best = Infinity;
    for (let dy = -r; dy <= r; dy++)
      for (let dx = -r; dx <= r; dx++) {
        const cx = (s % f.w) + dx;
        const cy = Math.floor(s / f.w) + dy;
        if (cx < 0 || cy < 0 || cx >= f.w || cy >= f.h) continue;
        const l = label[cy * f.w + cx] ?? -1;
        if (l >= 0 && dx * dx + dy * dy < best && dx * dx + dy * dy <= r * r) {
          best = dx * dx + dy * dy;
          pick = l;
        }
      }
    if (pick >= 0) break;
  }
  if (pick < 0) areas.forEach((a, i) => (a.length > (areas[pick]?.length ?? 0) ? (pick = i) : undefined));
  const area = areas[pick];
  if (!area) return null;
  const m = new Uint8Array(f.w * f.h);
  for (const c of area) m[c] = 1;
  return m;
}

/** The longest clear straight line through the widest point: for rooms too compact to have centre lines. */
function singleLine(f: Floor, m: Uint8Array, clearance: number): Pt[] | null {
  let c = -1;
  m.forEach((v, i) => {
    if (v && (c < 0 || (f.dist[i] ?? 0) > (f.dist[c] ?? 0))) c = i;
  });
  if (c < 0) return null;
  const p = snapPt(toWorld(f, c));
  let best: Pt[] = [p, p];
  for (let k = 0; k < RAYS; k++) {
    const t = (Math.PI * k) / RAYS;
    const reach = (sign: number): Pt => {
      let q = p;
      for (let d = SNAP_M; ; d += SNAP_M) {
        const n = snapPt([p[0] + Math.cos(t) * d * sign, p[1] + Math.sin(t) * d * sign]);
        if (!lineClear(f, p, n, clearance)) return q;
        q = n;
      }
    };
    const line = [reach(-1), reach(1)];
    if (length(line) > length(best) + 1e-6 && lineClear(f, line[0] ?? p, line[1] ?? p, clearance)) best = line;
  }
  return length(best) >= MIN_LANE_M ? best : null;
}

const r3 = (v: number) => Math.round(v * 1000) / 1000 + 0;
const snapPt = ([x, y]: Pt): Pt => [r3(snap(x)), r3(snap(y))];

export function suggestRoutes(input: SuggestInput): Suggestion {
  const clearance = clearanceFor(input.vehicleWidthM);
  const f = buildFloor(input);
  // Waypoints move to the 5 cm grid afterwards: that margin is kept free from the start.
  const m = pickArea(f, clearance + SNAP_M * Math.SQRT1_2 + f.cell, input.seeds);
  if (!m) return { ok: false, reason: `No free floor is wide enough: a lane needs ${(clearance * 2).toFixed(2)} m between obstacles.` };
  const area = m.slice();
  thin(m, f.w, f.h);
  const { edges } = trace(m, f);
  let lines = prune(edges).map((e) => straighten(f, e.pts.map(snapPt), clearance));
  if (lines.reduce((s, l) => s + length(l), 0) < MIN_LANE_M) {
    const one = singleLine(f, area, clearance);
    lines = one ? [one] : [];
  }

  const nodes = new Map<string, Pt>();
  const links = new Map<string, [string, string]>();
  const id = (p: Pt) => p.join(",");
  const link = (a: string, b: string) => {
    if (a !== b) links.set([a, b].sort().join("|"), [a, b]);
  };
  for (const l of lines) {
    l.forEach((p, i) => {
      nodes.set(id(p), p);
      const q = l[i - 1];
      if (q) link(id(q), id(p));
    });
  }
  // Junctions almost on top of each other become one, as long as every lane stays clear.
  for (let again = true; again; ) {
    again = false;
    for (const [key, [a, b]] of links) {
      const pa = nodes.get(a);
      const pb = nodes.get(b);
      if (!pa || !pb || length([pa, pb]) >= MERGE_M) continue;
      const tryMerge = (gone: string, stay: string, to: Pt) => {
        const moved = [...links.values()].filter((l) => l.includes(gone) && !l.includes(stay)).map((l) => (l[0] === gone ? l[1] : l[0]));
        if (!moved.every((n) => lineClear(f, nodes.get(n) ?? to, to, clearance))) return false;
        for (const [k, l] of links) if (l.includes(gone)) links.delete(k);
        for (const n of moved) link(n, stay);
        nodes.delete(gone);
        return true;
      };
      if (links.size > 1 && links.has(key) && (tryMerge(b, a, pa) || tryMerge(a, b, pb))) {
        again = true;
        break;
      }
    }
  }
  if (!links.size) return { ok: false, reason: "The free floor is too small for a route." };

  const names = new Map<string, string>();
  const used = new Set([...links.values()].flat());
  const outNodes: RouteNode[] = [];
  for (const [k, [x, y]] of nodes) {
    if (!used.has(k)) continue;
    names.set(k, `N${names.size + 1}`);
    outNodes.push({ id: names.get(k) ?? k, x, y, type: "waypoint" });
  }
  const width_m = Math.max(LANE_WIDTH_MIN_M, r3(Math.floor((clearance * 2) / SNAP_M + 1e-6) * SNAP_M));
  const lanes = [...links.values()].map(([a, b], i): RouteLane => ({ id: `L${i + 1}`, from: names.get(a) ?? a, to: names.get(b) ?? b, ...DEFAULT_LANE, width_m }));
  return { ok: true, nodes: outNodes, lanes, clearanceM: clearance };
}
