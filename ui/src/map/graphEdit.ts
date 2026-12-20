// Route-graph editing as pure functions (Map Studio route editor). Every edit returns a new graph; the server stays
// the authority for validation (it also checks nodes against the map), `localIssues` gives instant feedback.
import type { RouteGraph, RouteLane, RouteNode } from "../generated/fleet_api";
import { LIMITS } from "../lib/config";

export type NodeType = NonNullable<RouteNode["type"]>;
export type Selection = { kind: "node"; id: string } | { kind: "lane"; id: string } | null;

export const ID_RE = /^[A-Za-z0-9_-]{1,32}$/;
export const LANE_WIDTH_MIN_M = 0.6;
export const LANE_WIDTH_MAX_M = 10;
export const LANE_SPEED_MIN_M_S = 0.05;
export const DEFAULT_LANE: Pick<RouteLane, "width_m" | "direction" | "passing_allowed" | "speed_limit"> = {
  width_m: 1.2,
  direction: "two_way",
  passing_allowed: false,
  speed_limit: 0.5,
};
/** Node positions are kept on a 5 cm grid (the map resolution). */
export const SNAP_M = 0.05;

export function snap(v: number, step = SNAP_M): number {
  return Math.round(v / step) * step;
}

const round = (v: number) => Math.round(v * 1000) / 1000;

export function emptyGraph(graphId: string, mapId: string): RouteGraph {
  return { format: "fcs.route_graph", format_version: 1, graph_id: graphId, version: 0, map_id: mapId, nodes: [], lanes: [] };
}

function nextId(prefix: string, taken: Iterable<string>): string {
  const used = new Set(taken);
  for (let i = 1; ; i++) if (!used.has(`${prefix}${i}`)) return `${prefix}${i}`;
}

const nodesOf = (g: RouteGraph) => g.nodes ?? [];
const lanesOf = (g: RouteGraph) => g.lanes ?? [];

export function addNode(g: RouteGraph, x: number, y: number, type: NodeType = "waypoint"): [RouteGraph, string] {
  const prefix = type === "station" ? "S" : type === "charger" ? "C" : type === "dock" ? "D" : "N";
  const id = nextId(prefix, nodesOf(g).map((n) => n.id));
  const node: RouteNode = { id, x: round(snap(x)), y: round(snap(y)), type };
  return [{ ...g, nodes: [...nodesOf(g), node] }, id];
}

export function moveNode(g: RouteGraph, id: string, x: number, y: number): RouteGraph {
  return { ...g, nodes: nodesOf(g).map((n) => (n.id === id ? { ...n, x: round(snap(x)), y: round(snap(y)) } : n)) };
}

/** Updates node fields; a new id is applied to the lanes that use the node. Throws on an invalid or taken id. */
export function updateNode(g: RouteGraph, id: string, patch: Partial<RouteNode>): RouteGraph {
  const newId = patch.id ?? id;
  if (newId !== id) {
    if (!ID_RE.test(newId)) throw new Error("ids use letters, digits, _ or - (at most 32)");
    if (nodesOf(g).some((n) => n.id === newId)) throw new Error(`node ${newId} already exists`);
  }
  return {
    ...g,
    nodes: nodesOf(g).map((n) => (n.id === id ? { ...n, ...patch, id: newId } : n)),
    lanes: lanesOf(g).map((l) => ({ ...l, from: l.from === id ? newId : l.from, to: l.to === id ? newId : l.to })),
  };
}

/** Deletes a node and every lane that touches it. */
export function deleteNode(g: RouteGraph, id: string): RouteGraph {
  return {
    ...g,
    nodes: nodesOf(g).filter((n) => n.id !== id),
    lanes: lanesOf(g).filter((l) => l.from !== id && l.to !== id),
  };
}

/** Adds a lane between two nodes (refused for a self-loop or when the pair is already connected). */
export function addLane(g: RouteGraph, from: string, to: string): [RouteGraph, string | null] {
  if (from === to) return [g, null];
  if (lanesOf(g).some((l) => (l.from === from && l.to === to) || (l.from === to && l.to === from))) return [g, null];
  const id = nextId("L", lanesOf(g).map((l) => l.id));
  return [{ ...g, lanes: [...lanesOf(g), { id, from, to, ...DEFAULT_LANE }] }, id];
}

export function updateLane(g: RouteGraph, id: string, patch: Partial<RouteLane>): RouteGraph {
  const newId = patch.id ?? id;
  if (newId !== id) {
    if (!ID_RE.test(newId)) throw new Error("ids use letters, digits, _ or - (at most 32)");
    if (lanesOf(g).some((l) => l.id === newId)) throw new Error(`lane ${newId} already exists`);
  }
  return { ...g, lanes: lanesOf(g).map((l) => (l.id === id ? { ...l, ...patch, id: newId } : l)) };
}

/** Swaps from/to (the direction of a one-way lane). */
export function reverseLane(g: RouteGraph, id: string): RouteGraph {
  return { ...g, lanes: lanesOf(g).map((l) => (l.id === id ? { ...l, from: l.to, to: l.from } : l)) };
}

export function deleteLane(g: RouteGraph, id: string): RouteGraph {
  return { ...g, lanes: lanesOf(g).filter((l) => l.id !== id) };
}

export function deleteSelection(g: RouteGraph, sel: Selection): RouteGraph {
  if (!sel) return g;
  return sel.kind === "node" ? deleteNode(g, sel.id) : deleteLane(g, sel.id);
}

export function laneLength(g: RouteGraph, lane: RouteLane): number {
  const a = nodesOf(g).find((n) => n.id === lane.from);
  const b = nodesOf(g).find((n) => n.id === lane.to);
  return a && b ? Math.hypot(b.x - a.x, b.y - a.y) : NaN;
}

/** Instant checks while editing (subset of the server's rules; the server decides on save and publish). */
export function localIssues(g: RouteGraph): string[] {
  const issues: string[] = [];
  const ids = new Set(nodesOf(g).map((n) => n.id));
  for (const l of lanesOf(g)) {
    if (!ids.has(l.from) || !ids.has(l.to)) issues.push(`lane ${l.id} refers to a missing node`);
    if (!(l.width_m >= LANE_WIDTH_MIN_M && l.width_m <= LANE_WIDTH_MAX_M))
      issues.push(`lane ${l.id}: width must be ${LANE_WIDTH_MIN_M}-${LANE_WIDTH_MAX_M} m`);
    if (!(l.speed_limit >= LANE_SPEED_MIN_M_S && l.speed_limit <= LIMITS.maxSpeedMs))
      issues.push(`lane ${l.id}: speed limit must be ${LANE_SPEED_MIN_M_S}-${LIMITS.maxSpeedMs} m/s`);
    if (l.lock_zone_id && !ID_RE.test(l.lock_zone_id)) issues.push(`lane ${l.id}: invalid lock zone id`);
  }
  const connected = new Set(lanesOf(g).flatMap((l) => [l.from, l.to]));
  for (const n of nodesOf(g)) if (nodesOf(g).length > 1 && !connected.has(n.id)) issues.push(`node ${n.id} has no lane`);
  return issues;
}

/** Distance from point p to segment ab (any consistent unit). */
export function segmentDistance(px: number, py: number, ax: number, ay: number, bx: number, by: number): number {
  const dx = bx - ax;
  const dy = by - ay;
  const len2 = dx * dx + dy * dy;
  const t = len2 > 0 ? Math.max(0, Math.min(1, ((px - ax) * dx + (py - ay) * dy) / len2)) : 0;
  return Math.hypot(px - (ax + t * dx), py - (ay + t * dy));
}

/** The lane closest to (x, y) within `maxDist` (world metres), if any. */
export function laneAt(g: RouteGraph, x: number, y: number, maxDist: number): RouteLane | null {
  const nodes = new Map(nodesOf(g).map((n) => [n.id, n]));
  let best: RouteLane | null = null;
  let bestD = maxDist;
  for (const l of lanesOf(g)) {
    const a = nodes.get(l.from);
    const b = nodes.get(l.to);
    if (!a || !b) continue;
    const d = segmentDistance(x, y, a.x, a.y, b.x, b.y);
    if (d <= bestD) {
      best = l;
      bestD = d;
    }
  }
  return best;
}

/** Undo / redo over whole graph snapshots (graphs are small). */
export interface History {
  past: RouteGraph[];
  present: RouteGraph;
  future: RouteGraph[];
}
export const MAX_UNDO = 100;

export function history(g: RouteGraph): History {
  return { past: [], present: g, future: [] };
}

export function commit(h: History, next: RouteGraph): History {
  if (next === h.present) return h;
  return { past: [...h.past, h.present].slice(-MAX_UNDO), present: next, future: [] };
}

export function undo(h: History): History {
  const prev = h.past[h.past.length - 1];
  return prev ? { past: h.past.slice(0, -1), present: prev, future: [h.present, ...h.future] } : h;
}

export function redo(h: History): History {
  const next = h.future[0];
  return next ? { past: [...h.past, h.present], present: next, future: h.future.slice(1) } : h;
}

/** Warnings that differ only in the lane or intersection they name, as one line each: "... (and 12 more like this)". */
export function groupWarnings(warnings: string[]): string[] {
  const groups = new Map<string, { first: string; more: number }>();
  for (const w of warnings) {
    const kind = w.replace(/\b(lane|intersection) \S+/g, "$1").replace(/\d+(\.\d+)?/g, "#");
    const g = groups.get(kind);
    if (g) g.more++;
    else groups.set(kind, { first: w, more: 0 });
  }
  return [...groups.values()].map((g) => (g.more ? `${g.first} (and ${g.more} more like this)` : g.first));
}
